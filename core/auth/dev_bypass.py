"""
NEXUS Authentication: Controlled Local Development Authentication Bypass.
Permits local dashboard access without the SECURITY GATE during local development only.
Strictly fails closed in production, non-loopback bindings, or remote client requests.
"""

import os
import secrets
from typing import Optional, Dict, Any, Tuple
from flask import Request

_PROCESS_DEV_CSRF_TOKEN: Optional[str] = None


def get_dev_csrf_token() -> str:
    """
    Returns a cryptographically secure, unpredictable runtime CSRF token.
    Generated once at startup, held in process memory, and stable across the server process lifecycle.
    """
    global _PROCESS_DEV_CSRF_TOKEN
    if _PROCESS_DEV_CSRF_TOKEN is None:
        _PROCESS_DEV_CSRF_TOKEN = secrets.token_urlsafe(32)
    return _PROCESS_DEV_CSRF_TOKEN


def reset_dev_csrf_token() -> str:
    """Regenerates the runtime CSRF token (used for process restart simulation or test isolation)."""
    global _PROCESS_DEV_CSRF_TOKEN
    _PROCESS_DEV_CSRF_TOKEN = secrets.token_urlsafe(32)
    return _PROCESS_DEV_CSRF_TOKEN


def get_dev_principal() -> Dict[str, Any]:
    """Generates an ephemeral, non-admin principal dictionary with the active runtime CSRF token."""
    return {
        "session_id": "dev-ephemeral-session-bypass",
        "user_id": "dev-local-user",
        "username": "Local Developer",
        "role": "DEVELOPER",  # Strictly NOT "ADMIN"
        "auth_method": "local_dev_bypass",
        "csrf_token": get_dev_csrf_token(),
        "created_at": None,
        "is_dev_bypass": True,
        "access_mode": "LOCAL DEVELOPMENT ACCESS",
    }


# Backwards compatibility export
DEV_PRINCIPAL = get_dev_principal()

LOOPBACK_IPS = {"127.0.0.1", "::1", "localhost", "testclient"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
PRODUCTION_VALUES = {"production", "prod"}


def is_local_dev_auth_bypass_configured() -> bool:
    """Returns True only if NEXUS_LOCAL_DEV_AUTH_BYPASS is explicitly set to true/1/yes."""
    val = os.environ.get("NEXUS_LOCAL_DEV_AUTH_BYPASS", "").strip().lower()
    return val in ("1", "true", "yes")


def is_production_environment() -> bool:
    """Checks whether any environment variable flags the current environment as production."""
    for var in ("NEXUS_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV"):
        if os.environ.get(var, "").strip().lower() in PRODUCTION_VALUES:
            return True
    return False


def is_loopback_ip(ip: Optional[str]) -> bool:
    """Checks whether the client IP address is strictly a loopback address."""
    if not ip:
        return False
    ip_clean = ip.strip().lower()
    if ip_clean in LOOPBACK_IPS:
        return True
    if ip_clean.startswith("127."):
        return True
    return False


def is_loopback_host(host_header: Optional[str]) -> bool:
    """Checks whether the Host header resolves to a loopback address."""
    if not host_header:
        return False
    host_clean = host_header.strip().lower()
    if host_clean.startswith("[") and "]" in host_clean:
        ipv6 = host_clean[1:host_clean.index("]")]
        return ipv6 == "::1"
    hostname = host_clean.split(":")[0] if ":" in host_clean and host_clean.count(":") == 1 else host_clean
    return hostname in LOOPBACK_HOSTS or hostname.startswith("127.") or hostname == "::1"


def is_loopback_bind(server_host: Optional[str]) -> bool:
    """Checks whether the server bind address is strictly loopback."""
    if not server_host:
        server_host = os.environ.get("NEXUS_HOST", "127.0.0.1")
    host_clean = server_host.strip().lower()
    return host_clean in LOOPBACK_HOSTS or host_clean.startswith("127.")


def evaluate_dev_bypass(
    req: Optional[Request] = None,
    server_host: Optional[str] = None,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Evaluates whether local development authentication bypass is authorized for the given request.
    Returns (is_authorized, reason_code, dev_principal).
    Fails closed if any condition is not met or ambiguous.
    """
    # 1. Must be explicitly enabled
    if not is_local_dev_auth_bypass_configured():
        return False, "DEV_BYPASS_NOT_CONFIGURED", None

    # 2. Must never be active in production
    if is_production_environment():
        return False, "DEV_BYPASS_PROD_REJECTED", None

    # 2b. Must fail closed in test mode
    if os.environ.get("NEXUS_TEST_MODE", "").strip() == "1":
        return False, "DEV_BYPASS_TEST_MODE_REJECTED", None

    # 3. Server host must be bound to loopback
    if not is_loopback_bind(server_host):
        return False, "DEV_BYPASS_NON_LOOPBACK_BIND_REJECTED", None

    # If no request object provided (e.g. server startup check), return based on environment
    if req is None:
        return True, "DEV_BYPASS_AUTHORIZED", get_dev_principal()

    # 4. Client remote IP must be loopback
    client_ip = getattr(req, "remote_addr", None)
    if not is_loopback_ip(client_ip):
        return False, "DEV_BYPASS_REMOTE_IP_REJECTED", None

    # 5. Host header must be loopback
    host_header = getattr(req, "host", None)
    if not is_loopback_host(host_header):
        return False, "DEV_BYPASS_REMOTE_HOST_REJECTED", None

    # 6. Reverse proxy headers must not indicate external client or non-loopback forwarding
    headers = getattr(req, "headers", None)
    if headers:
        # Check X-Forwarded-For
        xff = headers.get("X-Forwarded-For")
        if xff:
            for ip_part in xff.split(","):
                if not is_loopback_ip(ip_part.strip()):
                    return False, "DEV_BYPASS_REVERSE_PROXY_REJECTED", None

        # Check X-Real-IP
        x_real_ip = headers.get("X-Real-IP")
        if x_real_ip and not is_loopback_ip(x_real_ip.strip()):
            return False, "DEV_BYPASS_REVERSE_PROXY_REJECTED", None

        # Check X-Forwarded-Host
        xfh = headers.get("X-Forwarded-Host")
        if xfh and not is_loopback_host(xfh.strip()):
            return False, "DEV_BYPASS_REVERSE_PROXY_REJECTED", None

    return True, "DEV_BYPASS_AUTHORIZED", get_dev_principal()
