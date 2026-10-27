import time
import threading
from typing import Dict, Any, Optional, Tuple


class RequestCanceledException(Exception):
    """Raised when an in-flight AI request has been explicitly canceled by the user or operator."""
    pass


class CancellationRegistry:
    """
    Thread-safe, bounded, timestamped registry for tracking in-flight AI chat requests
    and their cancellation status with session isolation.
    """

    def __init__(self, max_entries: int = 5000, default_ttl_sec: float = 300.0):
        self._lock = threading.RLock()
        self._requests: Dict[str, Dict[str, Any]] = {}
        self.max_entries = max_entries
        self.default_ttl_sec = default_ttl_sec

    def register_request(self, request_id: str, session_id: Optional[str] = None) -> bool:
        """
        Registers an active request ID associated with a session ID.
        """
        if not request_id:
            return False

        with self._lock:
            self._cleanup_expired_locked()
            self._requests[request_id] = {
                "session_id": str(session_id or "default_session"),
                "created_at": time.time(),
                "canceled": False,
                "canceled_at": None
            }
            return True

    def cancel_request(
        self,
        request_id: str,
        session_id: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        Marks a request as canceled. If session_id is provided, enforces that the session
        matches the session that originated the request (preventing cross-session cancellation).
        Returns (success: bool, status_code: str).
        """
        if not request_id:
            return False, "missing_request_id"

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                # Pre-register as canceled in case cancel arrived before process_chat registered it
                self._requests[request_id] = {
                    "session_id": str(session_id or "default_session"),
                    "created_at": time.time(),
                    "canceled": True,
                    "canceled_at": time.time()
                }
                return True, "canceled"

            if session_id and req.get("session_id") and req["session_id"] != str(session_id):
                return False, "cross_session_rejected"

            req["canceled"] = True
            req["canceled_at"] = time.time()
            return True, "canceled"

    def is_canceled(self, request_id: Optional[str]) -> bool:
        """
        Fast, thread-safe query checking if a request has been marked canceled.
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if req and req.get("canceled", False):
                return True
            return False

    def unregister_request(self, request_id: Optional[str]):
        """
        Cleans up a completed or discarded request.
        """
        if not request_id:
            return

        with self._lock:
            self._requests.pop(request_id, None)

    def cleanup_expired(self, ttl_seconds: Optional[float] = None):
        """
        Purges entries older than ttl_seconds without clearing active cancellations.
        """
        with self._lock:
            self._cleanup_expired_locked(ttl_seconds)

    def _cleanup_expired_locked(self, ttl_seconds: Optional[float] = None):
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_sec
        now = time.time()
        expired_keys = [
            k for k, v in self._requests.items()
            if (now - v.get("created_at", now)) > ttl
        ]
        for k in expired_keys:
            self._requests.pop(k, None)

        # If still over max entries after TTL cleanup, remove oldest
        if len(self._requests) > self.max_entries:
            sorted_keys = sorted(
                self._requests.keys(),
                key=lambda k: self._requests[k].get("created_at", 0)
            )
            for k in sorted_keys[: len(self._requests) - self.max_entries]:
                self._requests.pop(k, None)

    def count(self) -> int:
        with self._lock:
            return len(self._requests)

    def clear(self):
        """Used for isolated test resets."""
        with self._lock:
            self._requests.clear()


class SessionLockManager:
    """
    Provides per-session mutex locking so that concurrent turns within the same
    user session are strictly serialized, preventing race conditions.
    """

    def __init__(self):
        self._global_lock = threading.Lock()
        self._locks: Dict[str, threading.Lock] = {}

    def get_lock(self, session_id: str) -> threading.Lock:
        s_id = str(session_id or "default_session")
        with self._global_lock:
            if s_id not in self._locks:
                self._locks[s_id] = threading.Lock()
            return self._locks[s_id]

    def clear(self):
        with self._global_lock:
            self._locks.clear()


# Global singleton instances
cancellation_registry = CancellationRegistry()
session_lock_manager = SessionLockManager()
