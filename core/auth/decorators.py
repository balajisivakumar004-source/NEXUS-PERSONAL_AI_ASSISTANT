"""
NEXUS Authentication: Flask Decorators & Security Middleware.
Enforces authentication, authorization, CSRF protection, Host header validation,
and session cookie management across Flask endpoints.
"""

import os
from pathlib import Path
from functools import wraps
from typing import Optional, Tuple, Dict, Any
from flask import request, jsonify, make_response

from .credential_store import CredentialStore
from .session_manager import SessionManager
from .csrf_validator import validate_csrf_token, validate_origin, validate_host_header
from .rate_limiter import RateLimiter
from .auth_audit import AuthAuditLogger
from .dev_bypass import evaluate_dev_bypass, is_local_dev_auth_bypass_configured
from .companion_token import validate_token as validate_companion_token


# Global singleton instances
credential_store = CredentialStore()
session_manager = SessionManager()
rate_limiter = RateLimiter()
auth_audit = AuthAuditLogger()


def reset_auth_singletons(auth_dir: Optional[Path] = None):
    """Reconfigures module singletons in-place to point to an alternate or test directory."""
    credential_store.reconfigure(auth_dir)
    session_manager.reconfigure(Path(auth_dir) / "sessions.db" if auth_dir else None)
    auth_audit.reconfigure(Path(auth_dir) / "auth_audit.log" if auth_dir else None)
    rate_limiter.reset()


def set_session_cookie(response, raw_session_id: str):
    """Sets a hardened HttpOnly session cookie on the Flask response."""
    is_secure = os.environ.get("NEXUS_SECURE_COOKIE", "0").lower() in ("1", "true", "yes")
    response.set_cookie(
        "nexus_session",
        raw_session_id,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        path="/"
    )


def clear_session_cookie(response):
    """Clears the session cookie on logout."""
    response.delete_cookie("nexus_session", path="/")


def get_request_session() -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Extracts and validates session from request cookie or Authorization header.
    Returns (session_dict, auth_method) or (None, None).
    """
    raw_token = None
    auth_method = None

    # Check Authorization: Bearer <token>
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        raw_token = auth_header.split("Bearer ", 1)[1].strip()
        auth_method = "bearer"

    # Fall back to HttpOnly cookie
    if not raw_token:
        raw_token = request.cookies.get("nexus_session")
        if raw_token:
            auth_method = "cookie"

    if not raw_token:
        return None, None

    session = session_manager.validate_session(raw_token)
    if session:
        return session, auth_method

    # If raw_token is not a web session, check if it is a valid companion bearer token
    if auth_method == "bearer":
        is_comp, comp_owner, comp_meta = validate_companion_token(raw_token)
        if is_comp:
            companion_session = {
                "session_id": f"comp_{raw_token[:8]}",
                "user_id": comp_owner,
                "username": comp_owner,
                "role": "USER",
                "is_companion": True,
                "token_metadata": comp_meta,
            }
            return companion_session, "companion_bearer"

    return None, None


def require_auth(permission: str = "USER"):
    """
    Decorator requiring valid authentication for endpoint access.
    Enforces CSRF token check for cookie-authenticated mutating requests.
    Supports controlled local development authentication bypass when authorized.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            # 1. Validate Host header (prevent DNS rebinding)
            if not validate_host_header(request.host):
                auth_audit.log_event("DNS_REBIND_ATTEMPT", "unknown", request.remote_addr or "127.0.0.1", False, {"host": request.host})
                return jsonify({
                    "success": False,
                    "error": "Bad Request: Invalid Host header",
                    "code": 400
                }), 400

            # 2. Extract and validate session
            session, auth_method = get_request_session()
            if not session:
                is_bypass, reason, dev_principal = evaluate_dev_bypass(request)
                if is_bypass:
                    session = dev_principal
                    auth_method = "local_dev_bypass"
                    auth_audit.log_event(
                        "LOCAL_DEV_AUTH_BYPASS_ACCESS",
                        session["username"],
                        request.remote_addr or "127.0.0.1",
                        True,
                        {"path": request.path, "method": request.method, "mode": "LOCAL DEVELOPMENT ACCESS"}
                    )
                else:
                    if reason and is_local_dev_auth_bypass_configured():
                        auth_audit.log_event(
                            "LOCAL_DEV_AUTH_BYPASS_REJECTED",
                            "anonymous",
                            request.remote_addr or "127.0.0.1",
                            False,
                            {"reason": reason, "path": request.path, "method": request.method}
                        )
                    auth_audit.log_event("UNAUTHORIZED_ACCESS", "anonymous", request.remote_addr or "127.0.0.1", False, {"path": request.path})
                    return jsonify({
                        "success": False,
                        "error": "Authentication required. Please log in.",
                        "code": 401
                    }), 401

            # 3. Check permission level if required
            if permission == "ADMIN" and session.get("role") != "ADMIN":
                auth_audit.log_event(
                    "PERMISSION_DENIED",
                    session.get("username", "unknown"),
                    request.remote_addr or "127.0.0.1",
                    False,
                    {"path": request.path, "mode": "LOCAL DEVELOPMENT ACCESS" if session.get("is_dev_bypass") else "NORMAL"}
                )
                return jsonify({
                    "success": False,
                    "error": "Forbidden: Administrative privileges required.",
                    "code": 403
                }), 403

            # 4. Enforce CSRF protection for cookie-authenticated and dev-bypass mutating requests
            if request.method in ["POST", "PUT", "DELETE", "PATCH"] and auth_method in ("cookie", "local_dev_bypass"):
                # Origin / Referer validation
                origin = request.headers.get("Origin")
                referer = request.headers.get("Referer")
                if (origin or referer) and not validate_origin(origin, referer):
                    auth_audit.log_event("CSRF_ORIGIN_REJECTED", session.get("username", "unknown"), request.remote_addr or "127.0.0.1", False, {"origin": origin, "referer": referer})
                    return jsonify({
                        "success": False,
                        "error": "Forbidden: Cross-origin request rejected.",
                        "code": 403
                    }), 403

                # CSRF token check
                csrf_token = request.headers.get("X-CSRF-Token")
                expected_csrf = session.get("csrf_token")
                if not validate_csrf_token(csrf_token, expected_csrf):
                    auth_audit.log_event(
                        "CSRF_VIOLATION",
                        session.get("username", "unknown"),
                        request.remote_addr or "127.0.0.1",
                        False,
                        {"path": request.path, "mode": "LOCAL DEVELOPMENT ACCESS" if auth_method == "local_dev_bypass" else "NORMAL"}
                    )
                    return jsonify({
                        "success": False,
                        "error": "Forbidden: CSRF token missing or invalid.",
                        "code": 403
                    }), 403

            # Attach session info to request context for downstream handlers
            request.current_session = session
            request.current_user = session.get("username")
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def require_admin(fn):
    """Convenience decorator for ADMIN-only endpoints."""
    return require_auth(permission="ADMIN")(fn)


def require_authenticated_principal(fn):
    """
    Decorator requiring a valid session/token bound to a verified tenant owner.
    Rejects anonymous access, unauthenticated callers, and unowned legacy tokens.
    """
    @require_auth(permission="USER")
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not getattr(request, "current_user", None):
            return jsonify({
                "success": False,
                "error": "Forbidden: Requesting entity has no bound tenant owner.",
                "code": 403
            }), 403
        return fn(*args, **kwargs)
    return wrapper


require_principal = require_authenticated_principal
