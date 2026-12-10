"""
NEXUS Companion Token Management Subsystem
Handles token generation, persistent storage, ownership mapping, and validation
for the mobile companion integration. Fully supports backward-compatible
read/migration of legacy unowned token lists while enforcing fail-closed
tenant boundaries.
"""

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("nexus.companion_token")

_TOKEN_LOCK = threading.Lock()

DEFAULT_TRUSTED_DEVICES_PATH = (
    Path(__file__).resolve().parent.parent.parent / "data" / "trusted_phones.json"
)


DEFAULT_COMPANION_TOKEN_TTL_SECONDS = 30 * 86400  # 30 days


def get_companion_token_ttl_seconds() -> int:
    """Resolve companion token TTL from environment, failing back to 30 days."""
    raw = os.environ.get("NEXUS_COMPANION_TOKEN_TTL_SECONDS", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_COMPANION_TOKEN_TTL_SECONDS


def _resolve_test_mode_trusted_devices_file(override: Optional[str]) -> Path:
    """
    Resolve and strictly contain the trusted devices file under NEXUS_TEST_MODE=1.

    Fails closed (RuntimeError) if NEXUS_TEST_DATA_DIR is missing/invalid,
    contains '..' traversal, uses symlinks/junctions/reparse points, escapes
    the test root, or resolves into canonical production directories.
    """
    from core.config.test_isolation import resolve_test_contained_path

    if override is not None and override.strip():
        return resolve_test_contained_path(
            "trusted_phones.json",
            explicit_path=override.strip(),
            auxiliary_suffixes=(".lock", ".tmp"),
        )
    return resolve_test_contained_path(
        "trusted_phones.json",
        override_env_var="NEXUS_TRUSTED_DEVICES_FILE",
        auxiliary_suffixes=(".lock", ".tmp"),
    )


def get_trusted_devices_file() -> Path:
    """Resolve trusted devices file path, failing closed in test mode if unconfigured or escaping."""
    override = os.environ.get("NEXUS_TRUSTED_DEVICES_FILE")
    if os.environ.get("NEXUS_TEST_MODE") == "1":
        return _resolve_test_mode_trusted_devices_file(override)
    if override:
        return Path(override)
    return DEFAULT_TRUSTED_DEVICES_PATH


def _read_tokens_unlocked(file_path: Path) -> Dict[str, Dict[str, Any]]:
    """Internal reader supporting both legacy list and structured dict formats."""
    if not file_path.exists():
        return {}
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except Exception as e:
        logger.error(f"Error reading trusted tokens from {file_path}: {e}")
        return {}

    # Legacy format: list of string tokens
    if isinstance(raw_data, list):
        tokens_dict = {}
        for token_item in raw_data:
            if isinstance(token_item, str):
                tokens_dict[token_item] = {
                    "owner": None,
                    "device_name": "Legacy Companion",
                    "created_at": 0,
                    "legacy": True,
                }
            elif isinstance(token_item, dict) and "token" in token_item:
                tok = token_item["token"]
                tokens_dict[tok] = {
                    "owner": token_item.get("owner"),
                    "device_name": token_item.get("device_name", "Companion"),
                    "created_at": token_item.get("created_at", int(time.time())),
                    "legacy": False,
                }
        return tokens_dict

    # Structured format: dict of token -> metadata
    if isinstance(raw_data, dict):
        return raw_data

    return {}


def _write_tokens_unlocked(file_path: Path, tokens: Dict[str, Dict[str, Any]]) -> None:
    """Atomic write to disk using temp file replacement."""
    parent_dir = file_path.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    temp_fd, temp_path = tempfile.mkstemp(dir=str(parent_dir), prefix="trusted_tokens_", suffix=".tmp")
    try:
        with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
            json.dump(tokens, f, indent=4)
        os.replace(temp_path, str(file_path))
    except Exception as e:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise IOError(f"Failed to atomically persist trusted tokens to {file_path}: {e}") from e


def load_tokens() -> Dict[str, Dict[str, Any]]:
    """Load all trusted tokens with their metadata."""
    file_path = get_trusted_devices_file()
    with _TOKEN_LOCK:
        return _read_tokens_unlocked(file_path)


def register_token(
    token: str,
    owner: Optional[str] = None,
    device_name: str = "Companion Device",
    ttl_seconds: Optional[int] = None,
) -> bool:
    """Register a new token with its bound owner principal and explicit expiration."""
    if not token or not isinstance(token, str):
        return False

    now = int(time.time())
    ttl = max(1, int(ttl_seconds)) if ttl_seconds is not None else get_companion_token_ttl_seconds()
    expires_at = now + ttl

    file_path = get_trusted_devices_file()
    with _TOKEN_LOCK:
        tokens = _read_tokens_unlocked(file_path)
        tokens[token] = {
            "owner": owner,
            "device_name": device_name,
            "created_at": now,
            "last_used": now,
            "expires_at": expires_at,
            "legacy": False,
        }
        _write_tokens_unlocked(file_path, tokens)
        logger.info(f"Registered companion token (owner={owner}, device={device_name})")
        return True


def validate_token(token: str) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]]]:
    """
    Validate a companion bearer token with fail-closed expiration enforcement.
    Returns (is_valid, owner_username, token_metadata).
    Tokens lacking valid expires_at or past expiration are rejected and removed.
    """
    if not token or not isinstance(token, str):
        return False, None, None

    file_path = get_trusted_devices_file()
    with _TOKEN_LOCK:
        tokens = _read_tokens_unlocked(file_path)
        if token not in tokens:
            return False, None, None

        metadata = dict(tokens[token])
        raw_exp = metadata.get("expires_at")
        now_f = time.time()
        valid_exp = False
        if isinstance(raw_exp, (int, float)) and not isinstance(raw_exp, bool):
            valid_exp = now_f < float(raw_exp)

        if not valid_exp:
            # Fail closed: remove legacy/malformed/expired token
            try:
                del tokens[token]
                _write_tokens_unlocked(file_path, tokens)
            except Exception as exc:
                try:
                    logger.warning(
                        "companion_token.validate_token: failed to persist expired-token cleanup (%s)",
                        type(exc).__name__,
                    )
                except Exception:
                    pass
            return False, None, None

        # Update last_used opportunistically
        try:
            tokens[token]["last_used"] = int(now_f)
            _write_tokens_unlocked(file_path, tokens)
        except Exception as exc:
            try:
                logger.warning(
                    "companion_token.validate_token: failed to persist last_used update (%s)",
                    type(exc).__name__,
                )
            except Exception:
                pass
        return True, metadata.get("owner"), metadata


def is_token_valid(token: str) -> bool:
    """Convenience boolean check for token validity."""
    valid, _, _ = validate_token(token)
    return valid


def revoke_token(token: str, caller_principal: Optional[str] = None) -> bool:
    """
    Revoke a companion token.
    If caller_principal is specified, ensures caller owns the token
    (or is 'nexus_admin') before removing it.
    """
    if not token:
        return False

    file_path = get_trusted_devices_file()
    with _TOKEN_LOCK:
        tokens = _read_tokens_unlocked(file_path)
        if token not in tokens:
            return False

        meta = tokens[token]
        token_owner = meta.get("owner")

        # Ownership authorization check
        if caller_principal is not None:
            if caller_principal != "nexus_admin" and token_owner != caller_principal:
                logger.warning(
                    f"Revocation denied: caller '{caller_principal}' does not own token owned by '{token_owner}'"
                )
                return False

        del tokens[token]
        _write_tokens_unlocked(file_path, tokens)
        logger.info(f"Revoked companion token (owner={token_owner})")
        return True
