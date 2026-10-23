"""
NEXUS Shield — System Protection Service (Phase 1: Read-Only)
Central orchestrator for defensive telemetry collection, concurrent queries,
TTL caching, and deterministic health assessment.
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
    ThreatRecord,
    _format_iso_utc,
)
from .defender_monitor import DefenderMonitor
from .firewall_monitor import FirewallMonitor
from .threat_history import ThreatHistoryMonitor
from .security_health import SecurityHealthEvaluator

logger = logging.getLogger("nexus.shield.service")

DEFAULT_SHIELD_CACHE_TTL_SEC = 10.0


class SystemProtectionService:
    """Orchestrates read-only security telemetry collection and deterministic evaluation."""

    def __init__(
        self,
        defender_monitor: Optional[DefenderMonitor] = None,
        firewall_monitor: Optional[FirewallMonitor] = None,
        threat_history: Optional[ThreatHistoryMonitor] = None,
        cache_ttl_sec: float = DEFAULT_SHIELD_CACHE_TTL_SEC
    ):
        self.defender_monitor = defender_monitor or DefenderMonitor()
        self.firewall_monitor = firewall_monitor or FirewallMonitor()
        self.threat_history = threat_history or ThreatHistoryMonitor()
        self.cache_ttl_sec = cache_ttl_sec

        self._lock = threading.Lock()
        self._cached_snapshot: Optional[SecuritySnapshot] = None
        self._cached_at_ts: float = 0.0
        self._last_good_snapshot: Optional[SecuritySnapshot] = None

    def get_snapshot(self, force_refresh: bool = False) -> SecuritySnapshot:
        """Alias for get_security_snapshot for cross-phase compatibility."""
        return self.get_security_snapshot(force_refresh=force_refresh)

    def get_security_snapshot(self, force_refresh: bool = False) -> SecuritySnapshot:
        """
        Retrieves full security snapshot.
        Utilizes short TTL cache (10s) unless force_refresh is requested.
        """
        now_ts = time.time()

        with self._lock:
            if not force_refresh and self._cached_snapshot is not None:
                if (now_ts - self._cached_at_ts) < self.cache_ttl_sec:
                    # Return clone with cache_hit=True
                    cached = self._cached_snapshot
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
                        timings_ms={**cached.timings_ms, "cached_age_ms": round((now_ts - self._cached_at_ts) * 1000, 1)},
                        error=cached.error
                    )

        # Cache miss or forced refresh: execute concurrent collection
        t_start = time.perf_counter()
        timings: Dict[str, float] = {}

        defender_res: Optional[DefenderStatus] = None
        firewall_res: Optional[FirewallStatus] = None
        threats_res: List[ThreatRecord] = []

        # Concurrent collection using bounded worker pool (Section 21)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="ShieldCollector") as executor:
            fut_def = executor.submit(self.defender_monitor.collect)
            fut_fw = executor.submit(self.firewall_monitor.collect)
            fut_th = executor.submit(self.threat_history.collect)

            # Gather Defender
            try:
                defender_res = fut_def.result(timeout=self.defender_monitor.timeout_sec + 2.0)
                timings["defender_ms"] = defender_res.duration_ms
            except Exception as e:
                logger.error(f"Defender collector thread exception: {e}")
                defender_res = DefenderStatus(available=False, status="COLLECTION_ERROR", error=str(e))
                timings["defender_ms"] = 0.0

            # Gather Firewall
            try:
                firewall_res = fut_fw.result(timeout=self.firewall_monitor.timeout_sec + 2.0)
                timings["firewall_ms"] = firewall_res.duration_ms
            except Exception as e:
                logger.error(f"Firewall collector thread exception: {e}")
                firewall_res = FirewallStatus(available=False, status="COLLECTION_ERROR", error=str(e))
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
            if last_good and (time.time() - self._cached_at_ts) < 120.0:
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

        # Status normalization (Partial success support, Section 23)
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

        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""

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
            error=err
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
