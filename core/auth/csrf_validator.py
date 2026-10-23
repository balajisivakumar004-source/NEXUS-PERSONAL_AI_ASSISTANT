"""
core/auth/csrf_validator.py
NEXUS Authentication: CSRF, Origin & Host Header Validator.
Defends against Cross-Site Request Forgery (CSRF), DNS Rebinding,
and Cross-Origin Information Leakage for local services.
"""

from urllib.parse import urlparse
from typing import Optional, List
from .crypto_utils import constant_time_compare


ALLOWED_HOSTS = {
    "localhost:3000",
    "127.0.0.1:3000",
    "localhost:5173",
    "127.0.0.1:5173",
    "localhost:8080",
    "127.0.0.1:8080",
    "localhost",
    "127.0.0.1",
    "::1",
    "[::1]"
}

ALLOWED_ORIGIN_PREFIXES = [
    "http://localhost",
    "http://127.0.0.1",
    "https://localhost",
    "https://127.0.0.1"
]


def validate_host_header(host_header: Optional[str]) -> bool:
    """
    Validates Host header to defend against DNS rebinding attacks.
    Ensures the host is localhost, 127.0.0.1, or ::1 on any valid TCP port.
    """
    if not host_header:
        return False
    clean_host = host_header.strip().lower()
    if clean_host in ALLOWED_HOSTS:
        return True

    # Split host and optional port
    if ":" in clean_host:
        parts = clean_host.rsplit(":", 1)
        host_part = parts[0]
        port_part = parts[1]
        if host_part in ("localhost", "127.0.0.1", "::1", "[::1]"):
            try:
                p = int(port_part)
                return 1 <= p <= 65535
            except ValueError:
                return False
    else:
        if clean_host in ("localhost", "127.0.0.1", "::1", "[::1]"):
            return True

    return False


def validate_origin(origin_header: Optional[str], referer_header: Optional[str]) -> bool:
    """
    Validates Origin or Referer header against trusted origins.
    If headers are present (browser requests), they must match trusted origins.
    If absent (e.g. CLI tools, automated test scripts using Bearer tokens), passes.
    """
    target = origin_header or referer_header
    if not target:
        return True  # Non-browser client
    
    clean_target = target.strip()
    if any(clean_target.startswith(prefix) for prefix in ALLOWED_ORIGIN_PREFIXES):
        return True

    try:
        parsed = urlparse(clean_target)
        if parsed.scheme in ("http", "https") and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
            return True
    except Exception:
        pass

    return False


def validate_csrf_token(provided_token: Optional[str], expected_token: Optional[str]) -> bool:
    """
    Constant-time comparison between client-provided CSRF token and session's CSRF token.
    """
    if not provided_token or not expected_token:
        return False
    return constant_time_compare(provided_token.strip(), expected_token.strip())
