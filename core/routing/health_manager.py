import time
import re
import uuid
import threading
from typing import Dict, Any, Optional, List, Tuple
from core.providers.failure_classifier import FailureClassifier


class ProviderHealthManager:
    """
    Tracks operational health, circuit-breaker states, latency, error classification,
    and recovery cooldowns for all AI providers and individual models.
    Synchronized with a single threading.RLock, circuit generation counters,
    and single-probe HALF_OPEN lease tokens.
    """

    CIRCUIT_FAILURE_THRESHOLD = 3  # Trip circuit breaker on 3 consecutive transient failures
    DEFAULT_COOLDOWN_SEC = 30     # 30-second cooldown period when circuit is OPEN
    PROBE_LEASE_TIMEOUT_SEC = 15.0 # 15-second lease timeout for HALF_OPEN canary probes

    DEFAULT_COOLDOWNS = {
        429: 45,       # Rate limit / quota exhausted: 45 seconds cooldown
        408: 15,       # Timeout: 15 seconds
        404: 60,       # Endpoint / model not found: 60 seconds
        401: 60,       # Unauthorized: 60 seconds
        403: 60,       # Forbidden: 60 seconds
        500: 20,       # Server error: 20 seconds
        502: 20,       # Bad gateway
        503: 30,       # Service unavailable: 30 seconds
        "timeout": 15,
        "quota": 45,
        "network": 20
    }

    def __init__(self):
        self._lock = threading.RLock()
        self._provider_health: Dict[str, Dict[str, Any]] = {
            "nvidia": self._init_health_record("nvidia"),
            "gemini": self._init_health_record("gemini"),
            "tavily": self._init_health_record("tavily"),
            "groq": self._init_health_record("groq"),
            "openrouter": self._init_health_record("openrouter"),
            "ollama": self._init_health_record("ollama")
        }

    def _init_health_record(self, provider: str, generation: int = 0) -> Dict[str, Any]:
        return {
            "provider": provider,
            "status": "HEALTHY",
            "circuit_state": "CLOSED",  # "CLOSED" (normal), "OPEN" (tripped), "HALF_OPEN" (probing)
            "circuit_generation": generation, # Monotonically incremented on CLOSED -> OPEN or reset transition
            "active_probe_token": None, # Non-null when circuit is HALF_OPEN and probe lease is active
            "probe_lease_deadline": 0.0,# Timestamp after which active probe lease expires
            "latency_ms": 500,
            "success_count": 0,
            "failure_count": 0,
            "consecutive_failures": 0,
            "rate_limited": False,
            "last_success": 0,
            "last_failure": 0,
            "cooldown_until": 0,
            "last_error": None,
            "last_error_record": None
        }

    def reset_all(self):
        """Resets all provider health records to default clean online state while advancing generation to invalidate outstanding requests."""
        with self._lock:
            for p in list(self._provider_health.keys()):
                old_gen = self._provider_health[p].get("circuit_generation", 0)
                self._provider_health[p] = self._init_health_record(p, generation=old_gen + 1)

    def check_and_claim_dispatch(self, provider: str) -> Tuple[bool, Optional[str], int]:
        """
        Atomically inspects dispatch eligibility and claims a HALF_OPEN canary probe lease if due.
        Returns: (is_available, probe_token, current_generation)
        - is_available: True if caller may proceed with dispatch; False if in cooldown or probe in flight.
        - probe_token: Unique token if caller won the probe lease; None if normal CLOSED dispatch.
        - current_generation: The circuit generation captured for dispatch matching.
        """
        p = provider.lower()
        with self._lock:
            if p not in self._provider_health:
                self._provider_health[p] = self._init_health_record(p)
            rec = self._provider_health[p]
            now = time.time()
            current_gen = rec.get("circuit_generation", 0)

            # 1. Circuit is actively in cooldown
            if rec["cooldown_until"] > now:
                return False, None, current_gen

            # 2. Cooldown expired on OPEN circuit -> transition to HALF_OPEN and issue canary lease
            if rec.get("circuit_state") == "OPEN" and rec["cooldown_until"] <= now:
                rec["circuit_state"] = "HALF_OPEN"
                rec["status"] = "DEGRADED"
                token = f"probe_{p}_{current_gen}_{uuid.uuid4().hex[:8]}"
                rec["active_probe_token"] = token
                rec["probe_lease_deadline"] = now + self.PROBE_LEASE_TIMEOUT_SEC
                return True, token, current_gen

            # 3. Circuit is already in HALF_OPEN state
            if rec.get("circuit_state") == "HALF_OPEN":
                # Check if existing probe lease expired
                if now > rec.get("probe_lease_deadline", 0.0):
                    # Lease expired/abandoned: issue replacement probe lease
                    token = f"probe_{p}_{current_gen}_{uuid.uuid4().hex[:8]}"
                    rec["active_probe_token"] = token
                    rec["probe_lease_deadline"] = now + self.PROBE_LEASE_TIMEOUT_SEC
                    return True, token, current_gen
                else:
                    # Active probe in flight: deny competing requests so they fall back
                    return False, None, current_gen

            # 4. Normal CLOSED circuit state
            if rec.get("circuit_state") == "CLOSED":
                if rec.get("rate_limited") and rec["cooldown_until"] <= now:
                    rec["rate_limited"] = False
                    rec["status"] = "HEALTHY"
                return True, None, current_gen

            return True, None, current_gen

    def release_probe_lease(self, provider: str, probe_token: Optional[str] = None) -> None:
        """
        Releases an active probe lease on operator cancellation or non-execution.
        Only the matching token may release the lease.
        """
        if not probe_token:
            return
        p = provider.lower()
        with self._lock:
            rec = self._provider_health.get(p)
            if not rec:
                return
            if rec.get("circuit_state") == "HALF_OPEN":
                if rec.get("active_probe_token") == probe_token:
                    rec["active_probe_token"] = None
                    rec["probe_lease_deadline"] = 0.0

    def is_healthy(self, provider: str) -> bool:
        """
        Backward-compatible health check. Atomically delegates to check_and_claim_dispatch.
        """
        avail, _, _ = self.check_and_claim_dispatch(provider)
        return avail

    def record_success(
        self,
        provider: str,
        latency_ms: int,
        model: Optional[str] = None,
        probe_token: Optional[str] = None,
        generation: Optional[int] = None
    ):
        p = provider.lower()
        with self._lock:
            if p not in self._provider_health:
                self._provider_health[p] = self._init_health_record(p)
            rec = self._provider_health[p]
            current_gen = rec.get("circuit_generation", 0)

            # Strict generation ownership validation (Corrections A & B):
            # A completion must have a non-null integer generation matching current_gen exactly.
            # Stale (generation < current_gen), future (generation > current_gen),
            # unowned/legacy (generation is None), Booleans (type is bool), or invalid non-int generations
            # are strictly rejected before any latency, counter, timestamp, or circuit-state mutation occurs.
            if type(generation) is not int or generation != current_gen:
                return

            # Check HALF_OPEN probe ownership
            if rec.get("circuit_state") == "HALF_OPEN":
                active_token = rec.get("active_probe_token")
                # Strict probe ownership: only the authoritative active probe token in the exact current generation may recover the circuit
                if (
                    probe_token is not None
                    and active_token is not None
                    and probe_token == active_token
                    and generation is not None
                    and generation == current_gen
                ):
                    rec["status"] = "HEALTHY"
                    rec["circuit_state"] = "CLOSED"
                    rec["consecutive_failures"] = 0
                    rec["rate_limited"] = False
                    rec["cooldown_until"] = 0
                    rec["active_probe_token"] = None
                    rec["probe_lease_deadline"] = 0.0
                    # Update latency EWMA (exponential moving average) on successful recovery
                    if rec["latency_ms"] > 0:
                        rec["latency_ms"] = int((rec["latency_ms"] * 0.7) + (latency_ms * 0.3))
                    else:
                        rec["latency_ms"] = latency_ms
                    rec["success_count"] += 1
                    rec["last_success"] = time.time()
                return

            # If circuit is OPEN, a success without valid probe/transition cannot close it or clear cooldown
            if rec.get("circuit_state") == "OPEN":
                return

            # Normal CLOSED circuit state: update metrics and retain healthy state
            if rec["latency_ms"] > 0:
                rec["latency_ms"] = int((rec["latency_ms"] * 0.7) + (latency_ms * 0.3))
            else:
                rec["latency_ms"] = latency_ms

            rec["success_count"] += 1
            rec["last_success"] = time.time()
            rec["status"] = "HEALTHY"
            rec["circuit_state"] = "CLOSED"
            rec["consecutive_failures"] = 0
            rec["rate_limited"] = False
            rec["cooldown_until"] = 0

    def record_failure(
        self,
        provider: str,
        error_msg: str,
        status_code: Optional[int] = None,
        model: Optional[str] = None,
        latency_ms: float = 0.0,
        cooldown_override: Optional[float] = None,
        probe_token: Optional[str] = None,
        generation: Optional[int] = None
    ) -> Dict[str, Any]:
        p = provider.lower()

        # Build structured error record (pure stateless computation outside lock)
        fail_rec = FailureClassifier.build_failure_record(
            provider=p,
            model=model,
            error=error_msg,
            status_code=status_code,
            attempt=1,
            latency_ms=latency_ms
        )
        err_type = fail_rec.get("error_type")

        # Zero penalty for operator cancellation
        if err_type == "USER_CANCELLATION":
            self.release_probe_lease(p, probe_token)
            return fail_rec

        with self._lock:
            if p not in self._provider_health:
                self._provider_health[p] = self._init_health_record(p)
            rec = self._provider_health[p]
            current_gen = rec.get("circuit_generation", 0)

            # Strict generation ownership validation (Corrections A & B):
            # A failure must have a non-null integer generation matching current_gen exactly.
            # Stale (generation < current_gen), future (generation > current_gen),
            # unowned/legacy (generation is None), Booleans (type is bool), or invalid non-int generations
            # are strictly rejected before any failure counter, status, cooldown, circuit state, or probe mutation occurs.
            if type(generation) is not int or generation != current_gen:
                return fail_rec

            # Client request payload errors (HTTP 400, invalid argument, context overflow)
            # do NOT degrade provider infrastructure health
            if err_type == "CLIENT_ERROR" or status_code == 400:
                rec["last_error_record"] = fail_rec
                rec["last_error"] = fail_rec.get("error_message", error_msg[:120])
                if (
                    rec.get("circuit_state") == "HALF_OPEN"
                    and probe_token is not None
                    and probe_token == rec.get("active_probe_token")
                ):
                    # Probe failed due to client payload error; release probe lease
                    rec["active_probe_token"] = None
                    rec["probe_lease_deadline"] = 0.0
                return fail_rec

            # Determine cooldown duration based on error classification or explicit Retry-After
            if cooldown_override is not None:
                cooldown_sec = float(cooldown_override)
            elif status_code:
                cooldown_sec = self.DEFAULT_COOLDOWNS.get(status_code, self.DEFAULT_COOLDOWN_SEC)
                if status_code == 429:
                    rec["rate_limited"] = True
            elif err_type == "TRANSIENT":
                cooldown_sec = self.DEFAULT_COOLDOWNS.get("quota" if "quota" in error_msg.lower() else "timeout", 20)
            else:
                cooldown_sec = 10

            # If circuit was HALF_OPEN and the active probe failed:
            if rec.get("circuit_state") == "HALF_OPEN":
                active_token = rec.get("active_probe_token")
                if (
                    probe_token is not None
                    and active_token is not None
                    and probe_token == active_token
                ):
                    rec["failure_count"] += 1
                    rec["consecutive_failures"] += 1
                    rec["last_failure"] = time.time()
                    fail_rec["attempt"] = rec["consecutive_failures"]
                    rec["last_error_record"] = fail_rec
                    rec["last_error"] = fail_rec.get("error_message", error_msg[:120])
                    rec["circuit_state"] = "OPEN"
                    rec["circuit_generation"] += 1
                    rec["status"] = "CIRCUIT_OPEN"
                    rec["active_probe_token"] = None
                    rec["probe_lease_deadline"] = 0.0
                    rec["cooldown_until"] = time.time() + max(cooldown_sec, self.DEFAULT_COOLDOWN_SEC)
                return fail_rec

            # If circuit is OPEN: already tripped, do not mutate failure counters
            if rec.get("circuit_state") == "OPEN":
                return fail_rec

            # Normal failure in CLOSED state
            rec["failure_count"] += 1
            rec["consecutive_failures"] += 1
            rec["last_failure"] = time.time()
            fail_rec["attempt"] = rec["consecutive_failures"]
            rec["last_error_record"] = fail_rec
            rec["last_error"] = fail_rec.get("error_message", error_msg[:120])

            # Check Circuit Breaker Condition
            if status_code in (401, 403, 404, 429):
                rec["circuit_state"] = "OPEN"
                rec["circuit_generation"] += 1
                rec["status"] = "CIRCUIT_OPEN"
                rec["active_probe_token"] = None
                rec["probe_lease_deadline"] = 0.0
                rec["cooldown_until"] = time.time() + max(cooldown_sec, self.DEFAULT_COOLDOWN_SEC)
            elif rec["consecutive_failures"] >= self.CIRCUIT_FAILURE_THRESHOLD:
                rec["circuit_state"] = "OPEN"
                rec["circuit_generation"] += 1
                rec["status"] = "CIRCUIT_OPEN"
                rec["active_probe_token"] = None
                rec["probe_lease_deadline"] = 0.0
                rec["cooldown_until"] = time.time() + max(cooldown_sec, self.DEFAULT_COOLDOWN_SEC)
            else:
                rec["status"] = "DEGRADED"
                rec["cooldown_until"] = time.time() + cooldown_sec

            return fail_rec

    def get_latency(self, provider: str) -> int:
        with self._lock:
            return self._provider_health.get(provider.lower(), {}).get("latency_ms", 500)

    def get_status(self, provider: str) -> str:
        with self._lock:
            rec = self._provider_health.get(provider.lower())
            if not rec:
                return "UNKNOWN"
            now = time.time()
            if rec["cooldown_until"] > now:
                return "CIRCUIT_OPEN" if rec.get("circuit_state") == "OPEN" else "DEGRADED"
            return rec.get("status", "HEALTHY")

    def get_all_health(self) -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            snapshot = {}
            for p, rec in self._provider_health.items():
                in_cooldown = rec["cooldown_until"] > now
                snapshot[p] = {
                    "status": "CIRCUIT_OPEN" if (in_cooldown and rec.get("circuit_state") == "OPEN") else (
                        "COOLDOWN" if in_cooldown else rec["status"]
                    ),
                    "circuit_state": rec.get("circuit_state", "CLOSED"),
                    "circuit_generation": rec.get("circuit_generation", 0),
                    "probe_in_flight": rec.get("active_probe_token") is not None,
                    "latency_ms": rec["latency_ms"],
                    "success_count": rec["success_count"],
                    "failure_count": rec["failure_count"],
                    "consecutive_failures": rec["consecutive_failures"],
                    "rate_limited": rec["rate_limited"],
                    "cooldown_remaining_sec": max(0, int(rec["cooldown_until"] - now)) if in_cooldown else 0,
                    "last_error": rec["last_error"],
                    "last_error_record": rec.get("last_error_record")
                }
            return snapshot

    def reset_cooldown(self, provider: str):
        p = provider.lower()
        with self._lock:
            if p in self._provider_health:
                rec = self._provider_health[p]
                rec["cooldown_until"] = 0
                rec["rate_limited"] = False
                rec["consecutive_failures"] = 0
                rec["circuit_state"] = "CLOSED"
                rec["circuit_generation"] += 1
                rec["active_probe_token"] = None
                rec["probe_lease_deadline"] = 0.0
                rec["status"] = "HEALTHY"
