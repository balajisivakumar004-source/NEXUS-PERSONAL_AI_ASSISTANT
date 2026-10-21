"""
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
}

ALLOWED_ORIGIN_PREFIXES = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]


def validate_host_header(host_header: Optional[str]) -> bool:
    """
    Validates Host header to defend against DNS rebinding attacks.
    """
    if not host_header:
        return False
    clean_host = host_header.strip().lower()
    return clean_host in ALLOWED_HOSTS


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
    return any(clean_target.startswith(prefix) for prefix in ALLOWED_ORIGIN_PREFIXES)


def validate_csrf_token(provided_token: Optional[str], expected_token: Optional[str]) -> bool:
    """
    Constant-time comparison between client-provided CSRF token and session's CSRF token.
    """
    if not provided_token or not expected_token:
        return False
    return constant_time_compare(provided_token.strip(), expected_token.strip())
