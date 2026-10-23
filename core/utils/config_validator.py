"""
core/utils/config_validator.py
Enterprise Environment Configuration Validator for NEXUS.
Enforces type validation, numeric range checks, secure network binding defaults,
and complete secret redaction for all diagnostics and logging.
"""

import os
import re
from typing import Dict, Any, Tuple, List

# Sensitive key patterns that must ALWAYS be redacted
SENSITIVE_PATTERNS = [
    r"api[-_]?key",
    r"secret",
    r"password",
    r"token",
    r"auth",
    r"credential",
    r"cookie"
]


def redact_secret(value: str) -> str:
    """Safely redact secrets for diagnostics, preserving minimal structure without revealing content."""
    if not value or not isinstance(value, str):
        return "[UNCONFIGURED]"
    val = value.strip()
    if val in ("your_gemini_api_key_here", "your_groq_api_key_here", "your_nvidia_api_key_here",
               "your_openrouter_api_key_here", "your_serper_api_key_here", "your_tavily_api_key_here",
               "your_exa_api_key_here", "your_jina_api_key_here", "your_brave_api_key_here",
               "your_google_maps_api_key_here", "your_google_places_api_key_here",
               "your_db_password_here", "your_bridge_secret_here"):
        return "[PLACEHOLDER_UNCONFIGURED]"
    if len(val) <= 8:
        return "[CONFIGURED (REDACTED)]"
    # Show prefix and mask body
    prefix = val[:4]
    suffix = val[-4:]
    return f"{prefix}****{suffix} ({len(val)} chars)"


def is_sensitive_key(key: str) -> bool:
    """Check if an environment variable key is considered sensitive."""
    k_lower = key.lower()
    return any(re.search(pat, k_lower) for pat in SENSITIVE_PATTERNS)


def validate_port(port_val: Any) -> Tuple[int, List[str]]:
    """Validate TCP port, returning (port, warnings)."""
    warnings = []
    default_port = 3000
    if port_val is None:
        return default_port, warnings

    try:
        port = int(port_val)
        if port < 1024 or port > 65535:
            warnings.append(f"Port {port} is outside recommended unprivileged range [1024-65535]. Defaulting to {default_port}.")
            return default_port, warnings
        return port, warnings
    except (ValueError, TypeError):
        warnings.append(f"Malformed port '{port_val}'. Must be an integer. Defaulting to {default_port}.")
        return default_port, warnings


def validate_host(host_val: Any) -> Tuple[str, List[str]]:
    """Validate server host interface binding, defaulting securely to localhost."""
    warnings = []
    default_host = "127.0.0.1"
    if not host_val:
        return default_host, warnings

    host = str(host_val).strip()
    if host in ("127.0.0.1", "localhost", "::1"):
        return host, warnings
    elif host == "0.0.0.0":
        warnings.append("Binding to 0.0.0.0 exposes NEXUS to the local network. Localhost (127.0.0.1) is recommended.")
        return host, warnings
    else:
        # Check basic IP format
        ip_match = re.match(r"^(\d{1,3}\.){3}\d{1,3}$", host)
        if not ip_match:
            warnings.append(f"Invalid host interface '{host}'. Defaulting to {default_host}.")
            return default_host, warnings
        return host, warnings


def validate_environment_config() -> Dict[str, Any]:
    """
    Validate active configuration and return a sanitized configuration report.
    Never exposes raw secrets or passwords.
    """
    raw_port = os.environ.get("PORT", "3000")
    port, port_warnings = validate_port(raw_port)

    raw_host = os.environ.get("NEXUS_HOST", "127.0.0.1")
    host, host_warnings = validate_host(raw_host)

    # Provider configurations
    llm_provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
    gemini_key = os.environ.get("GEMINI_API_KEY", "")
    groq_key = os.environ.get("GROQ_API_KEY", "")
    nvidia_key = os.environ.get("NVIDIA_API_KEY", "")
    tavily_key = os.environ.get("TAVILY_API_KEY", "")
    serper_key = os.environ.get("SERPER_API_KEY", "")

    # PostgreSQL configuration
    db_host = os.environ.get("DATABASE_HOST", "localhost")
    db_port_val = os.environ.get("DATABASE_PORT", "5432")
    try:
        db_port = int(db_port_val)
    except (ValueError, TypeError):
        db_port = 5432
    db_name = os.environ.get("DATABASE_NAME", "nexus_db")
    db_user = os.environ.get("DATABASE_USER", "postgres")
    db_pass = os.environ.get("DATABASE_PASSWORD", "")

    # Shield configuration
    shield_mode = os.environ.get("SHIELD_ACTION_MODE", "dry_run").lower()
    if shield_mode not in ("dry_run", "live"):
        shield_mode = "dry_run"

    all_warnings = port_warnings + host_warnings

    return {
        "status": "VALID" if not all_warnings else "VALID_WITH_WARNINGS",
        "warnings": all_warnings,
        "server": {
            "host": host,
            "port": port,
            "debug": False,  # Debug mode strictly enforced off for security
            "secure_cookie": os.environ.get("NEXUS_SECURE_COOKIE", "false").lower() == "true"
        },
        "ai_providers": {
            "configured_primary": llm_provider,
            "gemini": {
                "status": "CONFIGURED" if redact_secret(gemini_key) not in ("[UNCONFIGURED]", "[PLACEHOLDER_UNCONFIGURED]") else "UNCONFIGURED",
                "key_preview": redact_secret(gemini_key),
                "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            },
            "groq": {
                "status": "CONFIGURED" if redact_secret(groq_key) not in ("[UNCONFIGURED]", "[PLACEHOLDER_UNCONFIGURED]") else "UNCONFIGURED",
                "key_preview": redact_secret(groq_key),
                "model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
            },
            "nvidia": {
                "status": "CONFIGURED" if redact_secret(nvidia_key) not in ("[UNCONFIGURED]", "[PLACEHOLDER_UNCONFIGURED]") else "UNCONFIGURED",
                "key_preview": redact_secret(nvidia_key),
                "model": os.environ.get("NVIDIA_MODEL", "nvidia/nemotron-3-super-120b-a12b")
            },
            "tavily": {
                "status": "CONFIGURED" if redact_secret(tavily_key) not in ("[UNCONFIGURED]", "[PLACEHOLDER_UNCONFIGURED]") else "UNCONFIGURED",
                "key_preview": redact_secret(tavily_key)
            },
            "serper": {
                "status": "CONFIGURED" if redact_secret(serper_key) not in ("[UNCONFIGURED]", "[PLACEHOLDER_UNCONFIGURED]") else "UNCONFIGURED",
                "key_preview": redact_secret(serper_key)
            }
        },
        "database": {
            "type": "postgresql",
            "host": db_host,
            "port": db_port,
            "name": db_name,
            "user": db_user,
            "password_configured": bool(db_pass and db_pass != "your_db_password_here")
        },
        "nexus_shield": {
            "action_mode": shield_mode,
            "event_store_path": "data/nexus_shield.db"
        }
    }


def print_sanitized_config_summary():
    """Print human-readable sanitized configuration diagnostic at server startup."""
    cfg = validate_environment_config()
    print("=" * 60)
    print(" NEXUS CONFIGURATION VALIDATION")
    print("=" * 60)
    print(f" Ingress Host:    {cfg['server']['host']}:{cfg['server']['port']}")
    print(f" Primary LLM:     {cfg['ai_providers']['configured_primary']}")
    print(f" Gemini:          {cfg['ai_providers']['gemini']['status']} ({cfg['ai_providers']['gemini']['key_preview']})")
    print(f" Groq:            {cfg['ai_providers']['groq']['status']} ({cfg['ai_providers']['groq']['key_preview']})")
    print(f" NVIDIA NIM:      {cfg['ai_providers']['nvidia']['status']} ({cfg['ai_providers']['nvidia']['key_preview']})")
    print(f" Tavily Search:   {cfg['ai_providers']['tavily']['status']} ({cfg['ai_providers']['tavily']['key_preview']})")
    print(f" PostgreSQL:      {cfg['database']['host']}:{cfg['database']['port']}/{cfg['database']['name']}")
    print(f" Shield Mode:     {cfg['nexus_shield']['action_mode'].upper()}")
    if cfg["warnings"]:
        for w in cfg["warnings"]:
            print(f" [CONFIG WARNING] {w}")
    print("=" * 60)
