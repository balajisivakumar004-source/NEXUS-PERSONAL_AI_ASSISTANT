import time
import re
from typing import Dict, Any, Optional, List
from core.providers.failure_classifier import FailureClassifier


class ProviderHealthManager:
    """
    Tracks operational health, circuit-breaker states, latency, error classification,
    and recovery cooldowns for all AI providers and individual models.
    """

    CIRCUIT_FAILURE_THRESHOLD = 3  # Trip circuit breaker on 3 consecutive transient failures
    DEFAULT_COOLDOWN_SEC = 30     # 30-second cooldown period when circuit is OPEN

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
        self._provider_health: Dict[str, Dict[str, Any]] = {
            "nvidia": self._init_health_record("nvidia"),
            "gemini": self._init_health_record("gemini"),
            "tavily": self._init_health_record("tavily"),
            "groq": self._init_health_record("groq"),
            "openrouter": self._init_health_record("openrouter"),
            "ollama": self._init_health_record("ollama")
        }

    def _init_health_record(self, provider: str) -> Dict[str, Any]:
        return {
            "provider": provider,
            "status": "HEALTHY",
            "circuit_state": "CLOSED",  # "CLOSED" (normal), "OPEN" (tripped), "HALF_OPEN" (probing)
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
        """Resets all provider health records to default clean online state."""
        for p in list(self._provider_health.keys()):
            self._provider_health[p] = self._init_health_record(p)

    def record_success(self, provider: str, latency_ms: int, model: Optional[str] = None):
        p = provider.lower()
        if p not in self._provider_health:
            self._provider_health[p] = self._init_health_record(p)
        
        rec = self._provider_health[p]
        rec["status"] = "HEALTHY"
        rec["circuit_state"] = "CLOSED"
        rec["success_count"] += 1
        rec["consecutive_failures"] = 0
        rec["rate_limited"] = False
        rec["last_success"] = time.time()
        rec["cooldown_until"] = 0
        # Exponential moving average for latency
        if rec["latency_ms"] > 0:
            rec["latency_ms"] = int((rec["latency_ms"] * 0.7) + (latency_ms * 0.3))
        else:
            rec["latency_ms"] = latency_ms

    def record_failure(
        self,
        provider: str,
        error_msg: str,
        status_code: Optional[int] = None,
        model: Optional[str] = None,
        latency_ms: float = 0.0,
        cooldown_override: Optional[float] = None
    ) -> Dict[str, Any]:
        p = provider.lower()
        if p not in self._provider_health:
            self._provider_health[p] = self._init_health_record(p)

        rec = self._provider_health[p]

        # Build structured error record
        fail_rec = FailureClassifier.build_failure_record(
            provider=p,
            model=model,
            error=error_msg,
            status_code=status_code,
            attempt=rec["consecutive_failures"] + 1,
            latency_ms=latency_ms
        )
        err_type = fail_rec.get("error_type")

        # Zero penalty for operator cancellation
        if err_type == "USER_CANCELLATION":
            return fail_rec

        # Client request payload errors (HTTP 400, invalid argument) do NOT degrade provider infrastructure health
        if err_type == "CLIENT_ERROR" or status_code == 400:
            rec["last_error_record"] = fail_rec
            rec["last_error"] = fail_rec.get("error_message", error_msg[:120])
            return fail_rec

        rec["failure_count"] += 1
        rec["consecutive_failures"] += 1
        rec["last_failure"] = time.time()
        rec["last_error_record"] = fail_rec
        rec["last_error"] = fail_rec.get("error_message", error_msg[:120])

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
            cooldown_sec = 10  # Non-retryable error short cooldown

        # Check Circuit Breaker Condition
        if status_code in (401, 403, 404, 429):
            # Hard endpoint, entitlement, or quota exhaustion error: open circuit immediately to prioritize fallback
            rec["circuit_state"] = "OPEN"
            rec["status"] = "CIRCUIT_OPEN"
            rec["cooldown_until"] = time.time() + max(cooldown_sec, self.DEFAULT_COOLDOWN_SEC)
        elif rec["consecutive_failures"] >= self.CIRCUIT_FAILURE_THRESHOLD:
            rec["circuit_state"] = "OPEN"
            rec["status"] = "CIRCUIT_OPEN"
            rec["cooldown_until"] = time.time() + max(cooldown_sec, self.DEFAULT_COOLDOWN_SEC)
        else:
            rec["status"] = "DEGRADED"
            rec["cooldown_until"] = time.time() + cooldown_sec

        return fail_rec

    def is_healthy(self, provider: str) -> bool:
        p = provider.lower()
        rec = self._provider_health.get(p)
        if not rec:
            return True

        now = time.time()
        # Circuit Breaker / Cooldown Logic
        if rec["cooldown_until"] > now:
            # Circuit is actively OPEN during cooldown
            return False

        # If cooldown has just expired from an OPEN circuit, allow 1 HALF_OPEN probe
        if rec.get("circuit_state") == "OPEN" and rec["cooldown_until"] <= now:
            rec["circuit_state"] = "HALF_OPEN"
            rec["status"] = "DEGRADED"
            return True

        if rec["rate_limited"] and rec["cooldown_until"] <= now:
            rec["rate_limited"] = False
            rec["status"] = "HEALTHY"

        return True

    def get_latency(self, provider: str) -> int:
        return self._provider_health.get(provider.lower(), {}).get("latency_ms", 500)

    def get_status(self, provider: str) -> str:
        rec = self._provider_health.get(provider.lower())
        if not rec:
            return "UNKNOWN"
        now = time.time()
        if rec["cooldown_until"] > now:
            return "CIRCUIT_OPEN" if rec.get("circuit_state") == "OPEN" else "DEGRADED"
        return rec.get("status", "HEALTHY")

    def get_all_health(self) -> Dict[str, Any]:
        now = time.time()
        snapshot = {}
        for p, rec in self._provider_health.items():
            in_cooldown = rec["cooldown_until"] > now
            snapshot[p] = {
                "status": "CIRCUIT_OPEN" if (in_cooldown and rec.get("circuit_state") == "OPEN") else (
                    "COOLDOWN" if in_cooldown else rec["status"]
                ),
                "circuit_state": rec.get("circuit_state", "CLOSED"),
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
        if p in self._provider_health:
            self._provider_health[p]["cooldown_until"] = 0
            self._provider_health[p]["rate_limited"] = False
            self._provider_health[p]["consecutive_failures"] = 0
            self._provider_health[p]["circuit_state"] = "CLOSED"
            self._provider_health[p]["status"] = "HEALTHY"
