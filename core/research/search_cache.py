import time
import threading
from typing import Dict, Any, Optional


class SearchCache:
    """
    Thread-safe in-memory cache for fast search queries with short TTL.
    Bypasses for ultra-fresh / breaking queries.
    """

    def __init__(self, default_ttl_seconds: int = 60):
        self.default_ttl = default_ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _normalize_key(self, query: str) -> str:
        return " ".join(query.lower().strip().split())

    def get(self, query: str) -> Optional[Dict[str, Any]]:
        key = self._normalize_key(query)
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            if time.time() > entry["expires_at"]:
                del self._cache[key]
                return None
            return entry["data"]

    def set(self, query: str, data: Dict[str, Any], ttl_seconds: Optional[int] = None):
        key = self._normalize_key(query)
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        with self._lock:
            self._cache[key] = {
                "data": data,
                "expires_at": time.time() + ttl,
                "cached_at": time.time()
            }

    def clear(self):
        with self._lock:
            self._cache.clear()
