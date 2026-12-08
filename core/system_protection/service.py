"""
NEXUS Shield — System Protection Service (Phase 2.2 Hardened)
Central orchestrator for defensive telemetry collection, concurrent queries,
TTL caching, single-flight stampede protection, rate limiting, and deterministic health assessment.
"""

from __future__ import annotations
import concurrent.futures
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .models import (
    DefenderStatus,
    FirewallStatus,
    SecuritySnapshot,
    ShieldHealthEvaluation,
    TelemetryEvidenceLevel,
    ThreatRecord,
    _format_iso_utc,
)
from .defender_monitor import DefenderMonitor
from .firewall_monitor import FirewallMonitor
from .threat_history import ThreatHistoryMonitor
from .security_health import SecurityHealthEvaluator

logger = logging.getLogger("nexus.shield.service")

DEFAULT_SHIELD_CACHE_TTL_SEC = 15.0
MIN_FORCE_REFRESH_INTERVAL_SEC = 0.0
MAX_STALE_FALLBACK_SEC = 120.0


class SystemProtectionService:
    """Orchestrates read-only security telemetry collection and deterministic evaluation."""

    def __init__(
        self,
        defender_monitor: Optional[DefenderMonitor] = None,
        firewall_monitor: Optional[FirewallMonitor] = None,
        threat_history: Optional[ThreatHistoryMonitor] = None,
        cache_ttl_sec: float = DEFAULT_SHIELD_CACHE_TTL_SEC,
        min_refresh_interval_sec: float = MIN_FORCE_REFRESH_INTERVAL_SEC,
        max_stale_sec: float = MAX_STALE_FALLBACK_SEC,
        prefer_registry: bool = False
    ):
        self.defender_monitor = defender_monitor or DefenderMonitor(fallback_to_registry=True, prefer_registry=prefer_registry)
        self.firewall_monitor = firewall_monitor or FirewallMonitor(fallback_to_registry=True, prefer_registry=prefer_registry)
        self.threat_history = threat_history or ThreatHistoryMonitor()
        self.cache_ttl_sec = cache_ttl_sec
        self.min_refresh_interval_sec = min_refresh_interval_sec
        self.max_stale_sec = max_stale_sec

        self._lock = threading.Lock()
        self._cached_snapshot: Optional[SecuritySnapshot] = None
        self._cached_at_ts: float = 0.0
        self._last_good_snapshot: Optional[SecuritySnapshot] = None

        # Single-flight stampede coordination
        self._collection_lock = threading.Lock()
        self._in_flight_event: Optional[threading.Event] = None

    def get_snapshot(self, force_refresh: bool = False, force_live: bool = False) -> SecuritySnapshot:
        """Alias for get_security_snapshot for cross-phase compatibility."""
        return self.get_security_snapshot(force_refresh=force_refresh, force_live=force_live)

    def get_security_snapshot(self, force_refresh: bool = False, force_live: bool = False) -> SecuritySnapshot:
        """
        Retrieves full security snapshot.
        Utilizes TTL cache unless force_refresh is requested.
        Applies single-flight de-duplication and rate-limiting for concurrent callers.
        """
        now_ts = time.time()

        # 1. Fast path: unforced cache hit
        with self._lock:
            if not force_refresh and self._cached_snapshot is not None:
                cache_age = now_ts - self._cached_at_ts
                if cache_age < self.cache_ttl_sec:
                    return self._clone_as_cached(self._cached_snapshot, cache_age)

            # 2. Rate limiting check: if force_refresh is requested too rapidly, return existing snapshot
            if force_refresh and self._cached_snapshot is not None:
                cache_age = now_ts - self._cached_at_ts
                if cache_age < self.min_refresh_interval_sec:
                    logger.debug("Forced refresh rate limited; returning recent cached snapshot.")
                    return self._clone_as_cached(self._cached_snapshot, cache_age, rate_limited=True)

        # 3. Single-flight coordination: ensure only one collection runs at a time
        wait_event = None
        is_leader = False

        with self._collection_lock:
            if self._in_flight_event is not None:
                # Another collection is already in progress; wait on it
                wait_event = self._in_flight_event
            else:
                # This thread is the leader; create in-flight event
                self._in_flight_event = threading.Event()
                wait_event = self._in_flight_event
                is_leader = True

        if not is_leader:
            # Wait for active collection to finish (bounded timeout)
            max_wait = max(
                getattr(self.defender_monitor, "timeout_sec", 5.0),
                getattr(self.firewall_monitor, "timeout_sec", 5.0),
                getattr(self.threat_history, "timeout_sec", 5.0),
            ) + 5.0
            wait_event.wait(timeout=max_wait)
            with self._lock:
                if self._cached_snapshot is not None:
                    cache_age = time.time() - self._cached_at_ts
                    return self._clone_as_cached(self._cached_snapshot, cache_age)

        try:
            return self._execute_collection(force_live=force_live)
        finally:
            if is_leader:
                with self._collection_lock:
                    if self._in_flight_event is not None:
                        self._in_flight_event.set()
                        self._in_flight_event = None

    def _clone_as_cached(
        self,
        cached: SecuritySnapshot,
        cache_age_sec: float,
        rate_limited: bool = False
    ) -> SecuritySnapshot:
        """Clones snapshot marking it as cache_hit with exact age metadata."""
        timings = {
            **cached.timings_ms,
            "cached_age_ms": round(cache_age_sec * 1000.0, 1),
            "cached_age_sec": round(cache_age_sec, 2),
        }
        if rate_limited:
            timings["rate_limited"] = True

        ev_level = (
            TelemetryEvidenceLevel.CACHED_AUTHORITATIVE.value
            if cached.evidence_level == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
            else cached.evidence_level
        )
        conf_score = max(0.1, round(cached.evidence_confidence * 0.9, 2))

        return SecuritySnapshot(
            status=cached.status,
            shield_state=cached.shield_state,
            shield_score=cached.shield_score,
            health_evaluation=cached.health_evaluation,
            defender=cached.defender,
            firewall=cached.firewall,
            recent_threats=cached.recent_threats,
            warnings=cached.warnings,
            checked_at=cached.checked_at,
            cache_hit=True,
            stale=cached.stale,
            timings_ms=timings,
            error=cached.error,
            evidence_level=ev_level,
            evidence_confidence=conf_score,
        )

    def _execute_collection(self, force_live: bool = False) -> SecuritySnapshot:
        """Performs actual concurrent collection from underlying monitors."""
        t_start = time.perf_counter()
        timings: Dict[str, float] = {}

        defender_res: Optional[DefenderStatus] = None
        firewall_res: Optional[FirewallStatus] = None
        threats_res: List[ThreatRecord] = []

        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc) or ""

        def _safe_collect(monitor):
            try:
                return monitor.collect(force_live=force_live)
            except TypeError:
                return monitor.collect()

        # Concurrent collection using bounded worker pool
        with concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="ShieldCollector") as executor:
            fut_def = executor.submit(_safe_collect, self.defender_monitor)
            fut_fw = executor.submit(_safe_collect, self.firewall_monitor)
            fut_th = executor.submit(_safe_collect, self.threat_history)

            # Gather Defender
            try:
                defender_res = fut_def.result(timeout=self.defender_monitor.timeout_sec + 2.0)
                timings["defender_ms"] = defender_res.duration_ms
            except Exception as e:
                logger.error(f"Defender collector thread exception: {e}")
                defender_res = DefenderStatus(
                    available=False,
                    status="COLLECTION_ERROR",
                    error=str(e),
                    collected_at=now_iso
                )
                timings["defender_ms"] = 0.0

            # Gather Firewall
            try:
                firewall_res = fut_fw.result(timeout=self.firewall_monitor.timeout_sec + 2.0)
                timings["firewall_ms"] = firewall_res.duration_ms
            except Exception as e:
                logger.error(f"Firewall collector thread exception: {e}")
                firewall_res = FirewallStatus(
                    available=False,
                    status="COLLECTION_ERROR",
                    error=str(e),
                    collected_at=now_iso
                )
                timings["firewall_ms"] = 0.0

            # Gather Threats
            try:
                threats_res = fut_th.result(timeout=self.threat_history.timeout_sec + 2.0)
                timings["threats_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
            except Exception as e:
                logger.error(f"Threat collector thread exception: {e}")
                threats_res = []
                timings["threats_ms"] = 0.0

        # Check for transient timeout fallback to last known good telemetry
        is_stale_fallback = False
        with self._lock:
            last_good = self._last_good_snapshot
            last_good_age = (time.time() - self._cached_at_ts) if self._cached_at_ts > 0 else 999999.0
            if last_good and last_good_age < self.max_stale_sec:
                if (defender_res is None or not defender_res.available) and last_good.defender and last_good.defender.available:
                    logger.info("Using recent cached Defender telemetry due to transient collection error.")
                    defender_res = last_good.defender
                    is_stale_fallback = True
                if (firewall_res is None or not firewall_res.available) and last_good.firewall and last_good.firewall.available:
                    logger.info("Using recent cached Firewall telemetry due to transient collection error.")
                    firewall_res = last_good.firewall
                    is_stale_fallback = True

        # Health Assessment
        t_eval0 = time.perf_counter()
        health_eval = SecurityHealthEvaluator.evaluate(
            defender=defender_res,
            firewall=firewall_res,
            threats=threats_res
        )
        timings["health_eval_ms"] = round((time.perf_counter() - t_eval0) * 1000, 2)
        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000, 2)

        # Status normalization
        def_ok = defender_res is not None and defender_res.available
        fw_ok = firewall_res is not None and firewall_res.available

        if def_ok and fw_ok:
            status = "success"
            err = None
        elif def_ok or fw_ok:
            status = "partial"
            err = f"Partial telemetry: Defender={'OK' if def_ok else 'Unavailable'}, Firewall={'OK' if fw_ok else 'Unavailable'}"
        else:
            status = "error"
            err = "Unable to query Windows security telemetry."

        # Determine overall evidence level and confidence
        def_ev = getattr(defender_res, 'evidence_level', TelemetryEvidenceLevel.UNAVAILABLE.value)
        fw_ev = getattr(firewall_res, 'evidence_level', TelemetryEvidenceLevel.UNAVAILABLE.value)
        def_conf = getattr(defender_res, 'confidence_score', 0.0)
        fw_conf = getattr(firewall_res, 'confidence_score', 0.0)

        if def_ev == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value and fw_ev == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value:
            overall_ev = TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
            overall_conf = 1.0
        elif def_ev == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value or fw_ev == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
            overall_ev = TelemetryEvidenceLevel.CONFIGURATION_ONLY.value
            overall_conf = round((def_conf + fw_conf) / 2.0, 2)
        elif def_ev == TelemetryEvidenceLevel.COLLECTION_ERROR.value and fw_ev == TelemetryEvidenceLevel.COLLECTION_ERROR.value:
            overall_ev = TelemetryEvidenceLevel.COLLECTION_ERROR.value
            overall_conf = 0.0
        else:
            overall_ev = TelemetryEvidenceLevel.UNAVAILABLE.value
            overall_conf = round((def_conf + fw_conf) / 2.0, 2)

        snapshot = SecuritySnapshot(
            status=status,
            shield_state=health_eval.state,
            shield_score=health_eval.score,
            health_evaluation=health_eval,
            defender=defender_res,
            firewall=firewall_res,
            recent_threats=threats_res,
            warnings=health_eval.warnings,
            checked_at=now_iso,
            cache_hit=False,
            stale=is_stale_fallback,
            timings_ms=timings,
            error=err,
            evidence_level=overall_ev,
            evidence_confidence=overall_conf,
        )

        with self._lock:
            self._cached_snapshot = snapshot
            self._cached_at_ts = time.time()
            if status == "success" and not is_stale_fallback:
                self._last_good_snapshot = snapshot

        return snapshot

    def get_defender_status(self, force_refresh: bool = False) -> DefenderStatus:
        snap = self.get_security_snapshot(force_refresh=force_refresh)
        return snap.defender or DefenderStatus(available=False, status="UNKNOWN", error="Defender status not available.")

    def get_firewall_status(self, force_refresh: bool = False) -> FirewallStatus:
        snap = self.get_security_snapshot(force_refresh=force_refresh)
        return snap.firewall or FirewallStatus(available=False, status="UNKNOWN", error="Firewall status not available.")

    def get_recent_threats(self, force_refresh: bool = False) -> List[ThreatRecord]:
        snap = self.get_security_snapshot(force_refresh=force_refresh)
        return snap.recent_threats

    def get_security_health(self, force_refresh: bool = False) -> ShieldHealthEvaluation:
        snap = self.get_security_snapshot(force_refresh=force_refresh)
        return snap.health_evaluation or SecurityHealthEvaluation()

    def refresh_cache(self) -> SecuritySnapshot:
        return self.get_security_snapshot(force_refresh=True)


# Singleton instance
system_protection_service = SystemProtectionService()
