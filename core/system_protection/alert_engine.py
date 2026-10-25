"""
NEXUS Shield Phase 3: Security Alert Engine.

Evaluates ThreatAssessments against alerting thresholds:
- MEDIUM: In-app security event recorded
- HIGH: Prominent in-app alert + native Windows Toast notification
- CRITICAL: Urgent in-app alert + native Windows Toast notification

Features:
- Stable alert key deduplication
- Severity escalation tracking (LOW -> MEDIUM -> HIGH -> CRITICAL)
- Rate-limiting: max 1 alert per 5 minutes per subject unless severity escalates
- Alert hysteresis (raises immediately, never flickers)
- Non-blocking Windows Toast dispatch via existing shell-safe delivery
- STRICTLY NON-REMEDIATING: Zero system changes, zero automated blocking
"""

from datetime import datetime, timezone
import logging
import threading
from typing import Any, Dict, List, Optional

from .threat_models import (
    ThreatAssessment,
    SecurityAlert,
    ThreatLevel,
    AlertCategory,
    SignalType,
)
from .threat_store import ThreatStore

logger = logging.getLogger("nexus.shield.alerts")


class AlertEngine:
    """Manages threshold evaluation, deduplication, rate-limiting, and notification dispatch."""

    RATE_LIMIT_WINDOW_SEC = 300.0  # 5 minutes

    def __init__(self, threat_store: ThreatStore, enable_toast: bool = True):
        self.threat_store = threat_store
        self.enable_toast = enable_toast
        self._lock = threading.Lock()
        # subject_id -> (last_alert_time_ts, last_alert_level)
        self._rate_limit_tracker: Dict[str, Tuple[float, str]] = {}

    def process_assessment(self, assessment: ThreatAssessment) -> Optional[SecurityAlert]:
        """
        Evaluates a ThreatAssessment. If risk crosses threshold (MEDIUM, HIGH, CRITICAL)
        and passes rate-limiting/escalation checks, creates and persists a SecurityAlert.
        """
        level = assessment.level
        sig_types = {s.signal_type for s in assessment.signals}
        is_policy_warning = SignalType.REVOKED_USB_CONNECTED in sig_types
        is_health_warning = SignalType.COLLECTOR_HEALTH_WARNING in sig_types

        if level in (ThreatLevel.INFO, ThreatLevel.LOW) and not (is_policy_warning or is_health_warning):
            # No alert generated for routine informational/low-risk observations
            return None

        subject_key = assessment.subject_id or assessment.id
        now = datetime.now(timezone.utc)
        now_ts = now.timestamp()

        with self._lock:
            # 1. Rate-limiting & Escalation Check (Section 18, 43)
            last_info = self._rate_limit_tracker.get(subject_key)
            if last_info:
                last_ts, last_level = last_info
                time_diff = now_ts - last_ts
                is_escalation = self._is_escalation(last_level, level)

                if time_diff < self.RATE_LIMIT_WINDOW_SEC and not is_escalation:
                    # Suppress duplicate alert within 5-minute window if severity hasn't escalated
                    logger.debug(f"Alert rate-limited for subject '{subject_key}' ({level})")
                    return None

            # Update tracker
            self._rate_limit_tracker[subject_key] = (now_ts, level)

        # 2. Build stable alert key
        # Use 10-minute epoch window to prevent duplicate persistence
        window_epoch = int(now_ts // 600)
        alert_key = f"{subject_key}:{level}:{window_epoch}"

        # 3. Determine Category & Construct Alert Title and Message
        sig_types = {s.signal_type for s in assessment.signals}
        if SignalType.COLLECTOR_HEALTH_WARNING in sig_types:
            category = AlertCategory.MONITOR_HEALTH_WARNING
            title = f"MONITOR HEALTH WARNING: {assessment.subject_label}"
        elif SignalType.REVOKED_USB_CONNECTED in sig_types:
            category = AlertCategory.POLICY_WARNING
            title = f"POLICY WARNING: Revoked Device Connected ({assessment.subject_label})"
        elif level == ThreatLevel.CRITICAL:
            category = AlertCategory.SECURITY_THREAT_ALERT
            title = f"CRITICAL SECURITY ALERT: {assessment.subject_label}"
        elif level == ThreatLevel.HIGH:
            category = AlertCategory.SECURITY_THREAT_ALERT
            title = f"HIGH RISK ACTIVITY DETECTED: {assessment.subject_label}"
        else:
            category = AlertCategory.SECURITY_THREAT_ALERT
            title = f"Security Observation: {assessment.subject_label}"

        # Build informative explanation
        top_reasons = "\n• ".join(assessment.reasons[:3]) if assessment.reasons else "Multiple signals observed"
        msg = (
            f"Risk Score: {assessment.score} / 100 ({level})\n"
            f"Category: {category}\n"
            f"Confidence: {assessment.confidence}\n"
            f"Signals:\n• {top_reasons}\n\n"
            "NEXUS Action: None. Monitoring and alerting only."
        )

        should_dispatch_toast = self.enable_toast and (level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL))

        alert = SecurityAlert.create(
            assessment_id=assessment.id,
            alert_key=alert_key,
            level=level,
            title=title,
            message=msg,
            dispatched_notification=should_dispatch_toast,
            category=category,
            evidence_summary={
                "score": assessment.score,
                "confidence": assessment.confidence,
                "category": category,
                "evidence_semantic": getattr(assessment, "evidence_semantic", "SUSPICIOUS_INDICATOR"),
                "signals_count": len(assessment.signals),
                "reasons": assessment.reasons,
                "evidence_events": assessment.evidence_event_ids,
            },
            created_at_utc=now
        )

        # 4. Persist Alert
        is_new = self.threat_store.save_alert(alert)

        # 5. Dispatch Windows Toast Notification (in background thread)
        if is_new and should_dispatch_toast:
            self._dispatch_toast_async(title, f"Score: {assessment.score}/100 | {assessment.summary}")

        return alert

    def _is_escalation(self, old_level: str, new_level: str) -> bool:
        """Determines if new_level represents an increased severity compared to old_level."""
        rank = {
            ThreatLevel.INFO: 0,
            ThreatLevel.LOW: 1,
            ThreatLevel.MEDIUM: 2,
            ThreatLevel.HIGH: 3,
            ThreatLevel.CRITICAL: 4
        }
        return rank.get(new_level, 0) > rank.get(old_level, 0)

    def _dispatch_toast_async(self, title: str, message: str) -> None:
        """Dispatches Windows notification in a non-blocking background daemon thread."""
        def run_notify():
            try:
                # Reuse shell-safe notification from scheduler if present
                from ..schedule.scheduler import send_windows_notification_sync
                send_windows_notification_sync(title, message)
            except Exception as e:
                logger.debug(f"Native toast dispatch error (ignored in non-critical context): {e}")

        t = threading.Thread(target=run_notify, name="ShieldToastThread", daemon=True)
        t.start()
