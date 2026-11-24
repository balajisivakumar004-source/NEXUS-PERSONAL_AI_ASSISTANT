"""
NEXUS Authentication Routes Blueprint
Phase 2, Step 2.4 Controlled Architectural Extraction
"""
import os
from flask import Blueprint, request, jsonify, make_response
from core.auth import (
    credential_store,
    session_manager,
    rate_limiter,
    auth_audit,
    get_request_session,
    set_session_cookie,
    clear_session_cookie,
    evaluate_dev_bypass,
    is_local_dev_auth_bypass_configured,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _get_nexus_host() -> str:
    """Safely retrieves the configured host without circular dependencies."""
    try:
        from core.utils.config_validator import validate_host
        host, _ = validate_host(os.environ.get("NEXUS_HOST", "127.0.0.1"))
        return host
    except Exception:
        return os.environ.get("NEXUS_HOST", "127.0.0.1")


@auth_bp.route('/status', methods=['GET'])
def auth_status():
    """Returns current authentication configuration and session state."""
    configured = credential_store.is_configured()
    session, auth_method = get_request_session()
    if session:
        return jsonify({
            "success": True,
            "configured": configured,
            "authenticated": True,
            "dev_bypass": False,
            "user": {
                "username": session.get("username"),
                "role": session.get("role")
            },
            "csrf_token": session.get("csrf_token")
        }), 200

    # Check for controlled local development authentication bypass
    is_bypass, reason, dev_principal = evaluate_dev_bypass(request, _get_nexus_host())
    if is_bypass:
        auth_audit.log_event(
            "LOCAL_DEV_AUTH_BYPASS_STATUS",
            dev_principal["username"],
            request.remote_addr or "127.0.0.1",
            True,
            {"mode": "LOCAL DEVELOPMENT ACCESS", "path": request.path}
        )
        return jsonify({
            "success": True,
            "configured": configured,
            "authenticated": True,
            "dev_bypass": True,
            "user": {
                "username": dev_principal["username"],
                "role": dev_principal["role"]
            },
            "csrf_token": dev_principal["csrf_token"]
        }), 200
    elif reason and is_local_dev_auth_bypass_configured():
        auth_audit.log_event(
            "LOCAL_DEV_AUTH_BYPASS_REJECTED",
            "anonymous",
            request.remote_addr or "127.0.0.1",
            False,
            {"reason": reason, "path": request.path}
        )

    return jsonify({
        "success": True,
        "configured": configured,
        "authenticated": False,
        "bootstrap_pending": not configured,
        "dev_bypass": False,
        "user": None,
        "csrf_token": None
    }), 200


@auth_bp.route('/setup', methods=['POST'])
def auth_setup():
    """Initializes the first-time owner account using the one-time bootstrap token."""
    client_ip = request.remote_addr or "127.0.0.1"
    if rate_limiter.is_rate_limited(client_ip):
        auth_audit.log_event("AUTH_RATE_LIMITED", "setup", client_ip, False)
        return jsonify({"success": False, "error": "Too many failed attempts. Please wait.", "code": 429}), 429

    data = request.get_json(silent=True) or {}
    bootstrap_token = data.get("bootstrap_token", "")
    username = data.get("username", "nexus_admin")
    password = data.get("password", "")

    result = credential_store.complete_setup(bootstrap_token, username, password)
    if not result.get("success"):
        rate_limiter.record_failure(client_ip)
        auth_audit.log_event("AUTH_SETUP_FAILURE", username, client_ip, False, {"error": result.get("error")})
        return jsonify(result), result.get("code", 400)

    rate_limiter.record_success(client_ip)
    auth_audit.log_event("AUTH_SETUP_SUCCESS", username, client_ip, True)

    session_id, csrf_token = session_manager.create_session(username, role="ADMIN")
    resp = make_response(jsonify({
        "success": True,
        "message": "First-time setup completed successfully.",
        "user": {"username": username, "role": "ADMIN"},
        "csrf_token": csrf_token
    }), 200)
    set_session_cookie(resp, session_id)
    return resp


@auth_bp.route('/login', methods=['POST'])
def auth_login():
    """Authenticates the owner and issues a session cookie and CSRF token."""
    client_ip = request.remote_addr or "127.0.0.1"
    if rate_limiter.is_rate_limited(client_ip):
        auth_audit.log_event("AUTH_RATE_LIMITED", "login", client_ip, False)
        return jsonify({"success": False, "error": "Too many failed attempts. Please wait 5 minutes.", "code": 429}), 429

    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")

    user = credential_store.authenticate(username, password)
    if not user:
        rate_limiter.record_failure(client_ip)
        auth_audit.log_event("AUTH_LOGIN_FAILURE", username, client_ip, False)
        return jsonify({"success": False, "error": "Invalid username or password.", "code": 401}), 401

    rate_limiter.record_success(client_ip)
    session_id, csrf_token = session_manager.create_session(user["username"], role=user.get("role", "ADMIN"))
    auth_audit.log_event("AUTH_LOGIN_SUCCESS", user["username"], client_ip, True)

    resp = make_response(jsonify({
        "success": True,
        "message": "Login successful.",
        "user": user,
        "csrf_token": csrf_token
    }), 200)
    set_session_cookie(resp, session_id)
    return resp


@auth_bp.route('/logout', methods=['POST'])
def auth_logout():
    """Revokes the current session and clears the session cookie."""
    raw_token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        raw_token = auth_header.split("Bearer ", 1)[1].strip()
    if not raw_token:
        raw_token = request.cookies.get("nexus_session")

    if raw_token:
        session_manager.revoke_session(raw_token)
        auth_audit.log_event("AUTH_LOGOUT", getattr(request, "current_user", "unknown"), request.remote_addr or "127.0.0.1", True)

    resp = make_response(jsonify({
        "success": True,
        "message": "Logged out successfully."
    }), 200)
    clear_session_cookie(resp)
    return resp


@auth_bp.route('/revoke-all', methods=['POST'])
def auth_revoke_all():
    """Revokes all active sessions for the user."""
    username = getattr(request, "current_user", None)
    count = session_manager.revoke_all_user_sessions(username)
    auth_audit.log_event("AUTH_REVOKED_ALL", username or "unknown", request.remote_addr or "127.0.0.1", True, {"count": count})
    resp = make_response(jsonify({
        "success": True,
        "message": f"All {count} active sessions revoked.",
        "revoked_count": count
    }), 200)
    clear_session_cookie(resp)
    return resp
