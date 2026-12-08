"""
NEXUS Authentication: SQLite-Backed Session Manager.
Implements secure, stateful server-side sessions with cryptographic identifiers,
SHA-256 session token hashing, sliding inactivity expiration,
absolute lifetime bounds, CSRF token binding, and immediate revocation.
Persisted in data/auth/sessions.db for cross-process synchronization and restart durability.
"""

import contextlib
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

from .crypto_utils import generate_secure_token, hash_token, constant_time_compare


DEFAULT_MAX_LIFETIME = 86400  # 24 hours
DEFAULT_INACTIVITY_TIMEOUT = 7200  # 2 hours


class SessionManager:
    def __init__(
        self,
        db_path: Optional[Path] = None,
        max_lifetime: int = DEFAULT_MAX_LIFETIME,
        inactivity_timeout: int = DEFAULT_INACTIVITY_TIMEOUT,
    ):
        self.max_lifetime = max_lifetime
        self.inactivity_timeout = inactivity_timeout
        self._lock = threading.Lock()
        self.reconfigure(db_path)

    def reconfigure(self, db_path: Optional[Path] = None):
        """Reconfigures the database storage path in-place."""
        with self._lock:
            if db_path is None:
                from core.config.test_isolation import resolve_path_for_mode
                default_auth_dir = Path(__file__).resolve().parent.parent.parent / "data" / "auth"
                auth_dir = resolve_path_for_mode(
                    default_auth_dir,
                    "auth",
                    "NEXUS_AUTH_DIR",
                    is_dir=True,
                )
                self.db_path = auth_dir / "sessions.db"
            else:
                self.db_path = Path(db_path)

            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db_unlocked()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db_unlocked(self):
        with contextlib.closing(self._get_connection()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_hash TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    csrf_token TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    last_activity REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                )
            """)
            conn.commit()

    def _init_db(self):
        with self._lock:
            self._init_db_unlocked()

    def create_session(self, username: str, role: str = "ADMIN") -> Tuple[str, str]:
        """
        Creates a new session for an authenticated user.
        Returns:
            Tuple of (raw_session_id, csrf_token).
            Only the SHA-256 hash of raw_session_id is stored server-side.
        """
        raw_session_id = generate_secure_token(32)
        csrf_token = generate_secure_token(32)
        session_hash = hash_token(raw_session_id)
        now = time.time()
        expires_at = now + self.max_lifetime

        with self._lock:
            self._prune_unlocked()
            with contextlib.closing(self._get_connection()) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO sessions (session_hash, username, role, csrf_token, created_at, last_activity, expires_at, revoked)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (session_hash, username, role, csrf_token, now, now, expires_at)
                )
                conn.commit()

        return raw_session_id, csrf_token

    def validate_session(self, raw_session_id: str) -> Optional[Dict[str, Any]]:
        """
        Validates a session by its raw session token.
        Applies sliding inactivity timeout and absolute expiration.
        Updates last_activity on valid access.
        """
        if not raw_session_id or not isinstance(raw_session_id, str):
            return None

        session_hash = hash_token(raw_session_id)
        now = time.time()

        with self._lock:
            with contextlib.closing(self._get_connection()) as conn, conn:
                cursor = conn.execute(
                    "SELECT * FROM sessions WHERE session_hash = ?",
                    (session_hash,)
                )
                row = cursor.fetchone()
                if not row:
                    return None

                session = dict(row)
                if session.get("revoked", 0) != 0:
                    conn.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))
                    conn.commit()
                    return None

                # Check absolute expiration
                if now > session.get("expires_at", 0):
                    conn.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))
                    conn.commit()
                    return None

                # Check inactivity timeout
                if now - session.get("last_activity", 0) > self.inactivity_timeout:
                    conn.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))
                    conn.commit()
                    return None

                # Sliding expiration update
                conn.execute(
                    "UPDATE sessions SET last_activity = ? WHERE session_hash = ?",
                    (now, session_hash)
                )
                conn.commit()
                session["last_activity"] = now
                return session

    def revoke_session(self, raw_session_id: str) -> bool:
        """Revokes a single session immediately."""
        if not raw_session_id or not isinstance(raw_session_id, str):
            return False

        session_hash = hash_token(raw_session_id)
        with self._lock:
            with contextlib.closing(self._get_connection()) as conn, conn:
                cursor = conn.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))
                conn.commit()
                return cursor.rowcount > 0

    def revoke_all_user_sessions(self, username: Optional[str] = None) -> int:
        """Revokes all active sessions for a specific user, or all sessions if username is None."""
        with self._lock:
            with contextlib.closing(self._get_connection()) as conn, conn:
                if username is None:
                    cursor = conn.execute("DELETE FROM sessions")
                else:
                    cursor = conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
                conn.commit()
                return cursor.rowcount

    def _prune_unlocked(self):
        now = time.time()
        inactivity_cutoff = now - self.inactivity_timeout
        try:
            with contextlib.closing(self._get_connection()) as conn, conn:
                conn.execute(
                    """
                    DELETE FROM sessions
                    WHERE revoked != 0 OR expires_at < ? OR last_activity < ?
                    """,
                    (now, inactivity_cutoff)
                )
                conn.commit()
        except Exception:
            pass

    def get_active_session_count(self) -> int:
        with self._lock:
            self._prune_unlocked()
            with contextlib.closing(self._get_connection()) as conn, conn:
                cursor = conn.execute("SELECT COUNT(*) FROM sessions")
                return cursor.fetchone()[0]
