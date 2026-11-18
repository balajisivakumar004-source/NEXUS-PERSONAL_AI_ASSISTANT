"""
NEXUS Authentication & Session Management Package.
"""

from .crypto_utils import (
    hash_password,
    verify_password,
    generate_secure_token,
    constant_time_compare,
)
from .credential_store import CredentialStore
from .session_manager import SessionManager
from .csrf_validator import (
    validate_csrf_token,
    validate_origin,
    validate_host_header,
)
from .rate_limiter import RateLimiter
from .auth_audit import AuthAuditLogger
from .dev_bypass import (
    is_local_dev_auth_bypass_configured,
    evaluate_dev_bypass,
    DEV_PRINCIPAL,
    get_dev_csrf_token,
    reset_dev_csrf_token,
    get_dev_principal,
)
from .decorators import (
    require_auth,
    require_admin,
    get_request_session,
    set_session_cookie,
    clear_session_cookie,
    credential_store,
    session_manager,
    rate_limiter,
    auth_audit,
    reset_auth_singletons,
)

__all__ = [
    "CredentialStore",
    "SessionManager",
    "RateLimiter",
    "AuthAuditLogger",
    "require_auth",
    "require_admin",
    "get_request_session",
    "set_session_cookie",
    "clear_session_cookie",
    "credential_store",
    "session_manager",
    "rate_limiter",
    "auth_audit",
    "reset_auth_singletons",
    "hash_password",
    "verify_password",
    "generate_secure_token",
    "constant_time_compare",
    "validate_csrf_token",
    "validate_origin",
    "validate_host_header",
    "is_local_dev_auth_bypass_configured",
    "evaluate_dev_bypass",
    "DEV_PRINCIPAL",
    "get_dev_csrf_token",
    "reset_dev_csrf_token",
    "get_dev_principal",
]
