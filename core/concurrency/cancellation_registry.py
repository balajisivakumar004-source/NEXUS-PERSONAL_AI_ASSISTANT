import time
import uuid
import threading
from typing import Dict, Any, Optional, Tuple


class RequestCanceledException(Exception):
    """Raised when an in-flight AI request has been explicitly canceled by the user or operator."""
    pass


class RequestState:
    IN_FLIGHT = "IN_FLIGHT"
    COMMITTING = "COMMITTING"
    COMMITTED = "COMMITTED"
    COMPLETED = "COMPLETED"
    CANCELED = "CANCELED"
    FAILED = "FAILED"
    TERMINAL_STATES = {COMMITTED, COMPLETED, CANCELED, FAILED}


class CancellationRegistry:
    """
    Thread-safe, bounded, timestamped registry for tracking in-flight AI chat and research requests,
    their cancellation status, explicit lifecycle state transitions, and duplicate-request coordination.
    """

    def __init__(self, max_entries: int = 5000, default_ttl_sec: float = 300.0, max_active_ttl_sec: float = 900.0):
        self._lock = threading.RLock()
        self._requests: Dict[str, Dict[str, Any]] = {}
        self.max_entries = max_entries
        self.default_ttl_sec = default_ttl_sec
        self.max_active_ttl_sec = max_active_ttl_sec

    def register_or_join(
        self,
        request_id: str,
        session_id: Optional[str] = None,
        principal: Optional[str] = None
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Atomic register-or-join mechanism (Safeguard 1):
        - Exactly one caller becomes the inference owner ('owner').
        - Concurrent duplicates join the in-flight request ('joined').
        - Cross-tenant or cross-session request collisions return an explicit rejection.
        - Already committed or canceled requests return their terminal outcome.
        """
        if not request_id:
            return "invalid_request_id", {}

        with self._lock:
            self._cleanup_expired_locked()
            req = self._requests.get(request_id)
            if req is not None:
                # 1. Cross-tenant and cross-session identity validation
                if principal and req.get("owner") and req["owner"] != principal:
                    return "cross_tenant_rejected", req

                if session_id and req.get("session_id") and req["session_id"] != str(session_id):
                    return "cross_session_rejected", req

                # 2. Check if already terminal
                state = req.get("state", RequestState.IN_FLIGHT)
                if state == RequestState.COMMITTED:
                    return "committed", req
                if state == RequestState.COMPLETED:
                    return "completed", req
                if state == RequestState.CANCELED:
                    return "canceled", req
                if state == RequestState.FAILED:
                    # Allow fresh re-registration if prior attempt failed and was terminal
                    pass
                elif state in (RequestState.IN_FLIGHT, RequestState.COMMITTING):
                    return "joined", req

            # 3. Enforce explicit capacity limit (never evict active requests)
            if len(self._requests) >= self.max_entries:
                return "capacity_exhausted", {}

            # 4. New registration as inference owner
            event = threading.Event()
            entry = {
                "request_id": request_id,
                "session_id": str(session_id or "default_session"),
                "owner": principal,
                "created_at": time.time(),
                "terminal_at": None,
                "waiters": 0,
                "active_workers": 0,
                "worker_tokens": set(),
                "state": RequestState.IN_FLIGHT,
                "canceled": False,
                "canceled_at": None,
                "event": event,
                "response": None,
                "error": None
            }
            self._requests[request_id] = entry
            return "owner", entry

    def register_request(
        self,
        request_id: str,
        session_id: Optional[str] = None,
        principal: Optional[str] = None
    ) -> bool:
        """
        Registers an active request ID associated with a session ID.
        Preserves backward compatibility while utilizing register_or_join internally.
        """
        if not request_id:
            return False

        action, _ = self.register_or_join(request_id, session_id, principal)
        return action in ("owner", "joined", "committed")

    def claim_for_commit(self, request_id: str) -> bool:
        """
        Safeguard 2: Atomically transitions an active IN_FLIGHT request to COMMITTING.
        Guarantees that cancellation cannot win after commit has been claimed.
        Returns True if commit point claimed; False if already canceled, committing, or missing.
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False

            if req.get("state") == RequestState.IN_FLIGHT and not req.get("canceled", False):
                req["state"] = RequestState.COMMITTING
                return True

            return False

    def mark_committed(self, request_id: str, response_payload: Optional[Any] = None) -> bool:
        """
        Atomically transitions a request to COMMITTED terminal state, records its response,
        and unblocks all duplicate-request waiters. Reserved for durable persistence.
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False

            if req.get("state") in (RequestState.COMPLETED, RequestState.CANCELED):
                return False

            req["state"] = RequestState.COMMITTED
            req["terminal_at"] = time.time()
            if response_payload is not None:
                req["response"] = response_payload

            event: Optional[threading.Event] = req.get("event")
            if event and not event.is_set():
                event.set()

            return True

    def mark_completed(self, request_id: str, response_payload: Optional[Any] = None) -> bool:
        """
        Atomically transitions an IN_FLIGHT request to COMPLETED terminal state for ephemeral
        research operations, stores response before signaling, and unblocks any waiters.
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False

            if req.get("state") != RequestState.IN_FLIGHT or req.get("canceled", False):
                return False

            req["state"] = RequestState.COMPLETED
            req["terminal_at"] = time.time()
            if response_payload is not None:
                req["response"] = response_payload

            event: Optional[threading.Event] = req.get("event")
            if event and not event.is_set():
                event.set()

            return True

    def mark_failed(self, request_id: str, error_message: Optional[str] = None) -> bool:
        """
        Atomically transitions a request to FAILED terminal state and unblocks all waiters.
        Never overwrites an already terminal state (COMMITTED, COMPLETED, CANCELED, FAILED).
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False

            if req.get("state") not in RequestState.TERMINAL_STATES:
                req["state"] = RequestState.FAILED
                req["terminal_at"] = time.time()
                req["error"] = error_message or "Request execution failed"

            event: Optional[threading.Event] = req.get("event")
            if event and not event.is_set():
                event.set()

            return True

    def cancel_request(
        self,
        request_id: str,
        session_id: Optional[str] = None,
        principal: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        Marks a request as canceled. If session_id or principal is provided, enforces that the caller
        matches the originator (preventing cross-session or cross-tenant cancellation).
        Commit linearization: Rejects cancellation if request is already in COMMITTING or COMMITTED state.
        Returns (success: bool, status_code: str).
        """
        if not request_id:
            return False, "missing_request_id"

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                # Pre-register as canceled in case cancel arrived before orchestrator registered it
                self._cleanup_expired_locked()
                if len(self._requests) >= self.max_entries:
                    return False, "capacity_exhausted"
                now_ts = time.time()
                event = threading.Event()
                event.set()
                self._requests[request_id] = {
                    "request_id": request_id,
                    "session_id": str(session_id or "default_session"),
                    "owner": principal,
                    "created_at": now_ts,
                    "terminal_at": now_ts,
                    "waiters": 0,
                    "active_workers": 0,
                    "worker_tokens": set(),
                    "state": RequestState.CANCELED,
                    "canceled": True,
                    "canceled_at": now_ts,
                    "event": event,
                    "response": None,
                    "error": "Pre-canceled by user or operator"
                }
                return True, "canceled"

            if principal and req.get("owner") and req["owner"] != principal:
                return False, "cross_tenant_rejected"

            if session_id and req.get("session_id") and req["session_id"] != str(session_id):
                return False, "cross_session_rejected"

            state = req.get("state", RequestState.IN_FLIGHT)
            if state in (RequestState.COMMITTING, RequestState.COMMITTED):
                return False, "cannot_cancel_committing"
            if state == RequestState.COMPLETED:
                return False, "cannot_cancel_completed"

            if state == RequestState.CANCELED or req.get("canceled", False):
                return True, "already_canceled"

            now_ts = time.time()
            req["state"] = RequestState.CANCELED
            req["canceled"] = True
            req["canceled_at"] = now_ts
            req["terminal_at"] = now_ts

            event: Optional[threading.Event] = req.get("event")
            if event and not event.is_set():
                event.set()

            return True, "canceled"

    def acquire_worker_token(self, request_id: Optional[str]) -> Optional[str]:
        """
        Atomically acquires a unique per-task worker ownership token before task submission.
        Returns None if request_id is missing or not in the registry.
        """
        if not request_id:
            return None
        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return None
            tokens = req.setdefault("worker_tokens", set())
            token = uuid.uuid4().hex
            tokens.add(token)
            req["active_workers"] = len(tokens) + req.get("_legacy_workers", 0)
            return token

    def release_worker_token(self, request_id: Optional[str], token: Optional[str]) -> bool:
        """
        Idempotently releases a unique worker ownership token exactly once.
        Returns True if the token was present and released, False otherwise.
        """
        if not request_id or not token:
            return False
        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False
            tokens = req.get("worker_tokens")
            if tokens and token in tokens:
                tokens.discard(token)
                req["active_workers"] = len(tokens) + req.get("_legacy_workers", 0)
                return True
            return False

    def acquire_worker_ref(self, request_id: Optional[str]) -> bool:
        """Records an active worker reference so the entry cannot be pruned while running."""
        if not request_id:
            return False
        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False
            req["_legacy_workers"] = req.get("_legacy_workers", 0) + 1
            tokens = req.get("worker_tokens") or set()
            req["active_workers"] = len(tokens) + req["_legacy_workers"]
            return True

    def release_worker_ref(self, request_id: Optional[str]) -> None:
        """Releases an active worker reference."""
        if not request_id:
            return
        with self._lock:
            req = self._requests.get(request_id)
            if req:
                req["_legacy_workers"] = max(0, req.get("_legacy_workers", 1) - 1)
                tokens = req.get("worker_tokens") or set()
                req["active_workers"] = len(tokens) + req["_legacy_workers"]

    def is_canceled(self, request_id: Optional[str]) -> bool:
        """
        Fast, thread-safe query checking if a request has been marked canceled.
        """
        if not request_id:
            return False

        with self._lock:
            req = self._requests.get(request_id)
            if req and (req.get("canceled", False) or req.get("state") == RequestState.CANCELED):
                return True
            return False

    def is_active_and_uncanceled(self, request_id: Optional[str]) -> bool:
        """
        Fail-closed check: returns True ONLY if request_id is present in the registry,
        still in IN_FLIGHT state, and not canceled. Missing entries return False.
        """
        if not request_id:
            return False
        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False
            return req.get("state") == RequestState.IN_FLIGHT and not req.get("canceled", False)

    def ensure_signalled(self, request_id: Optional[str], default_error: Optional[str] = None):
        """
        Safeguard 2: Guarantees that ordinary early-return or exception paths never leave waiters blocked.
        NEVER overwrites an already COMMITTED or CANCELED terminal state.
        Transitions active IN_FLIGHT or interrupted COMMITTING requests to FAILED and sets event.
        """
        if not request_id:
            return

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return

            state = req.get("state")
            if state not in RequestState.TERMINAL_STATES:
                req["state"] = RequestState.FAILED
                req["terminal_at"] = time.time()
                req["error"] = default_error or "Inference pipeline terminated before completion"

            event: Optional[threading.Event] = req.get("event")
            if event and not event.is_set():
                event.set()

    def get_request(self, request_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """Returns a snapshot of the request state."""
        if not request_id:
            return None
        with self._lock:
            req = self._requests.get(request_id)
            if req:
                return dict(req)
            return None

    def wait_for_request(self, request_id: str, timeout: float = 30.0) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """
        Waits for a request's completion event outside the lock.
        Returns (signalled: bool, request_snapshot: Optional[Dict[str, Any]]).
        """
        if not request_id:
            return False, None

        with self._lock:
            req = self._requests.get(request_id)
            if not req:
                return False, None
            event: Optional[threading.Event] = req.get("event")
            if not event:
                return False, None
            req["waiters"] = req.get("waiters", 0) + 1

        try:
            signalled = event.wait(timeout=timeout)
        finally:
            with self._lock:
                req = self._requests.get(request_id)
                if req:
                    req["waiters"] = max(0, req.get("waiters", 1) - 1)
                    snapshot = dict(req)
                else:
                    snapshot = None
        return signalled, snapshot

    def unregister_request(self, request_id: Optional[str]):
        """
        Cleans up a completed or discarded request only when no waiters or active workers remain.
        """
        if not request_id:
            return

        with self._lock:
            req = self._requests.get(request_id)
            if req and req.get("waiters", 0) == 0 and req.get("active_workers", 0) == 0:
                self._requests.pop(request_id, None)

    def cleanup_expired(self, ttl_seconds: Optional[float] = None):
        """
        Purges expired terminal entries only when no waiters or active workers remain.
        Active (IN_FLIGHT / COMMITTING) entries are never evicted.
        """
        with self._lock:
            self._cleanup_expired_locked(ttl_seconds)

    def _cleanup_expired_locked(self, ttl_seconds: Optional[float] = None):
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_sec
        now = time.time()
        expired_keys = []
        for k, v in self._requests.items():
            if v.get("waiters", 0) > 0 or v.get("active_workers", 0) > 0:
                continue
            state = v.get("state", RequestState.IN_FLIGHT)
            if state in RequestState.TERMINAL_STATES:
                ref_ts = v.get("terminal_at") or v.get("created_at", now)
                if (now - ref_ts) > ttl:
                    expired_keys.append(k)

        for k in expired_keys:
            self._requests.pop(k, None)

        if len(self._requests) >= self.max_entries:
            # Evict oldest terminal entries with zero waiters and zero active workers;
            # never evict active requests.
            terminal_candidates = [
                k for k, v in self._requests.items()
                if (
                    v.get("waiters", 0) == 0
                    and v.get("active_workers", 0) == 0
                    and v.get("state") in RequestState.TERMINAL_STATES
                )
            ]
            terminal_candidates.sort(
                key=lambda k: self._requests[k].get("terminal_at") or self._requests[k].get("created_at", 0)
            )
            excess = (len(self._requests) - self.max_entries) + 1
            for k in terminal_candidates[:excess]:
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
