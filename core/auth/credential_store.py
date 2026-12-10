"""
NEXUS Authentication: Credential Store & First-Run Setup Manager.
Handles local user enrollment, password verification, one-time bootstrap token lifecycle,
and credentials persistence under data/auth/.
"""

import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional, Dict, Any

logger = logging.getLogger("nexus.credential_store")


def _safe_warn(operation: str, exc: Exception) -> None:
    try:
        logger.warning("credential_store.%s: %s", operation, type(exc).__name__)
    except Exception:
        pass

from .crypto_utils import (
    hash_password,
    verify_password,
    generate_secure_token,
    constant_time_compare,
)


class CredentialStore:
    def __init__(self, data_dir: Optional[Path] = None):
        self._lock = threading.Lock()
        self.reconfigure(data_dir)

    def reconfigure(self, data_dir: Optional[Path] = None):
        """Reconfigures the credential store storage directory in-place."""
        with self._lock:
            if data_dir is None:
                from core.config.test_isolation import resolve_path_for_mode
                default_auth_dir = Path(__file__).resolve().parent.parent.parent / "data" / "auth"
                self.data_dir = resolve_path_for_mode(
                    default_auth_dir,
                    "auth",
                    "NEXUS_AUTH_DIR",
                    is_dir=True,
                )
            else:
                self.data_dir = Path(data_dir)
            
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.credentials_file = self.data_dir / "user_credentials.json"
            self.bootstrap_file = self.data_dir / "bootstrap_token"
            
            # Initialize bootstrap token if not configured
            if not self._is_configured_unlocked():
                self._ensure_bootstrap_token_unlocked()

    def _is_configured_unlocked(self) -> bool:
        if not self.credentials_file.exists():
            return False
        try:
            data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
            return bool(data.get("username") and data.get("password_record"))
        except Exception as exc:
            _safe_warn("_is_configured_unlocked: failed to read/parse credentials store", exc)
            return False

    def is_configured(self) -> bool:
        """Returns True if the owner account has been enrolled and configured."""
        with self._lock:
            return self._is_configured_unlocked()

    def _ensure_bootstrap_token_unlocked(self) -> str:
        """Generate or read the one-time bootstrap token for first-run setup."""
        if self.bootstrap_file.exists():
            try:
                token = self.bootstrap_file.read_text(encoding="utf-8").strip()
                if token:
                    return token
            except Exception as exc:
                _safe_warn("_ensure_bootstrap_token_unlocked: failed to read existing bootstrap token", exc)
        
        token = generate_secure_token(32)
        try:
            self.bootstrap_file.write_text(token, encoding="utf-8")
        except Exception as e:
            print(f"[AUTH ERROR] Failed to write bootstrap token: {e}")
        return token

    def get_bootstrap_token(self) -> Optional[str]:
        """
        Retrieve the bootstrap token if the system is NOT configured.
        Returns None once setup is complete.
        """
        with self._lock:
            if self._is_configured_unlocked():
                return None
            return self._ensure_bootstrap_token_unlocked()

    def complete_setup(self, bootstrap_token: str, username: str, password: str) -> Dict[str, Any]:
        """
        Enrolls the owner account using the one-time bootstrap token.
        Fails closed if already configured or token is invalid.
        """
        with self._lock:
            if self._is_configured_unlocked():
                return {
                    "success": False,
                    "error": "Setup is already completed. New enrollments are forbidden.",
                    "code": 403
                }
            
            stored_token = self._ensure_bootstrap_token_unlocked()
            if not constant_time_compare(bootstrap_token.strip(), stored_token.strip()):
                return {
                    "success": False,
                    "error": "Invalid or expired bootstrap token.",
                    "code": 401
                }
            
            clean_username = username.strip() if username else ""
            if not clean_username or len(clean_username) < 3:
                return {
                    "success": False,
                    "error": "Username must be at least 3 characters long.",
                    "code": 400
                }
            
            if not password or len(password) < 8:
                return {
                    "success": False,
                    "error": "Password must be at least 8 characters long.",
                    "code": 400
                }
            
            # Hash password with 600,000 iterations PBKDF2-HMAC-SHA256
            password_record = hash_password(password)
            
            record = {
                "username": clean_username,
                "role": "ADMIN",
                "password_record": password_record,
            }
            
            try:
                self.credentials_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
                # Immediately destroy the bootstrap token file
                if self.bootstrap_file.exists():
                    self.bootstrap_file.unlink(missing_ok=True)
            except Exception as e:
                return {
                    "success": False,
                    "error": f"Failed to persist credentials: {e}",
                    "code": 500
                }
            
            return {
                "success": True,
                "message": "First-time owner setup successfully completed.",
                "username": clean_username,
                "role": "ADMIN"
            }

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """
        Verify credentials for login.
        Returns user info dictionary if valid, None otherwise.
        """
        with self._lock:
            if not self._is_configured_unlocked():
                return None
            
            try:
                data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
            except Exception as exc:
                _safe_warn("verify_login: failed to read/parse credentials store", exc)
                return None
            
            stored_username = data.get("username", "")
            if not constant_time_compare(username.strip().lower(), stored_username.strip().lower()):
                return None
            
            password_record = data.get("password_record", {})
            if verify_password(password, password_record):
                return {
                    "username": data.get("username"),
                    "role": data.get("role", "ADMIN"),
                }
            return None

    def get_owner_username(self) -> Optional[str]:
        with self._lock:
            if not self._is_configured_unlocked():
                return None
            try:
                data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
                return data.get("username")
            except Exception as exc:
                _safe_warn("get_owner_username: failed to read/parse credentials store", exc)
                return None

    def get_setup_state(self) -> Dict[str, Any]:
        """Returns non-sensitive metadata about configuration state without exposing secrets."""
        with self._lock:
            configured = self._is_configured_unlocked()
            owner = None
            if configured:
                try:
                    data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
                    owner = data.get("username")
                except Exception as exc:
                    _safe_warn("get_setup_state: failed to read/parse owner metadata", exc)
            return {
                "configured": configured,
                "owner_username": owner,
                "bootstrap_pending": not configured and self.bootstrap_file.exists(),
            }
