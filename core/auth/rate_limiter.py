"""
NEXUS Authentication: In-Memory Sliding-Window Rate Limiter.
Protects login and setup endpoints against brute-force attacks.
"""

import threading
import time
from typing import Dict, List


MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_SECONDS = 300  # 5 minutes


class RateLimiter:
    def __init__(self, max_attempts: int = MAX_FAILED_ATTEMPTS, window_seconds: int = LOCKOUT_WINDOW_SECONDS):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def is_rate_limited(self, identifier: str) -> bool:
        """Returns True if the identifier has exceeded the failure limit within the window."""
        now = time.time()
        with self._lock:
            attempts = self._failures.get(identifier, [])
            valid_attempts = [t for t in attempts if now - t < self.window_seconds]
            self._failures[identifier] = valid_attempts
            return len(valid_attempts) >= self.max_attempts

    def record_failure(self, identifier: str):
        """Records a failed attempt timestamp for the identifier."""
        now = time.time()
        with self._lock:
            if identifier not in self._failures:
                self._failures[identifier] = []
            self._failures[identifier].append(now)

    def record_success(self, identifier: str):
        """Clears failure history upon successful authentication."""
        with self._lock:
            if identifier in self._failures:
                del self._failures[identifier]

    def reset(self):
        """Resets all rate limiting state (used in testing)."""
        with self._lock:
            self._failures.clear()
