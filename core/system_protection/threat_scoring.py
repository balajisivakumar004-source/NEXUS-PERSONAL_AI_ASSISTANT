"""
NEXUS Shield Phase 3: Deterministic Threat Scoring & Assessment Engine.

Calculates:
- Normalized risk score (0–100)
- Explicit, transparent score breakdown (no black-box math)
- Correlation bonuses for dangerous signal combinations
- Evidence-based confidence classification (LOW / MEDIUM / HIGH)
- Human-readable neutral summaries

Zero LLM calls. Pure deterministic evaluation.
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from .threat_models import (
    SecuritySignal,
    ThreatAssessment,
    ThreatConfidence,
    ThreatLevel,
    ThreatStatus,
    SignalType,
)
from .correlation_engine import SignalCluster

logger = logging.getLogger("nexus.shield.scoring")


class ThreatScoringEngine:
    """Evaluates SignalClusters into scored and classified ThreatAssessments."""

    # Explicit human-readable reason templates
    SIGNAL_REASON_MAP = {
        SignalType.UNSIGNED_PROCESS: "Unsigned executable without verified digital signature",
        SignalType.UNKNOWN_PUBLISHER: "Unknown or absent binary publisher metadata",
        SignalType.TEMP_PATH_EXECUTION: "Execution from temporary or user-writable directory (Temp)",
        SignalType.DOWNLOADS_EXECUTION: "Execution from Downloads folder",
        SignalType.UNUSUAL_PARENT_PROCESS: "Unusual parent-child process relationship",
        SignalType.HASH_CHANGED: "Executable cryptographic hash changed from known baseline",
        SignalType.NEW_STARTUP_ENTRY: "New persistence entry registered in startup configuration",
        SignalType.STARTUP_TARGET_CHANGED: "Existing startup command target path modified",
        SignalType.UNKNOWN_USB_INSERTED: "Unverified external USB peripheral connected",
        SignalType.REMOVABLE_MEDIA_EXECUTION: "Execution launched from external removable media",
        "USB_LINKED_EXECUTION": "Execution occurred within 10 minutes of connecting external USB device",
        SignalType.REPEATED_LOGIN_FAILURES: "Sequence of rapid repeated failed logons detected",
        SignalType.SUSPICIOUS_SESSION_UNLOCK: "Session unlocked following failed login attempts",
        SignalType.DEFENDER_RTP_DISABLED: "Windows Defender Real-time Protection is inactive",
        SignalType.DEFENDER_AV_DISABLED: "Windows Defender Antivirus engine is reported disabled",
        SignalType.DEFENDER_SEVERE_THREAT: "Unresolved severe threat detection active in Windows Defender",
        SignalType.FIREWALL_DEGRADED: "Windows Firewall protection profiles are inactive",
        SignalType.SECURITY_POSTURE_DEGRADED: "Overall host defense posture is classified as AT_RISK",
    }

    def __init__(self):
        pass

    def evaluate_cluster(
        self,
        cluster: SignalCluster,
        existing_assessment: Optional[ThreatAssessment] = None
    ) -> ThreatAssessment:
        """
        Calculates the complete deterministic threat assessment for a SignalCluster.
        Preserves original creation timestamp if updating an existing assessment.
        """
        reasons: List[str] = []
        base_score = 0
        seen_signal_types: Set[str] = set()

        # 1. Base Additive Scoring (Deduplicated by signal_type within the cluster)
        for sig in cluster.signals:
            stype = sig.signal_type
            if stype in seen_signal_types:
                # Do not stack identical signal types indefinitely on the same subject
                continue

            seen_signal_types.add(stype)
            pts = int(sig.weight)
            base_score += pts
            reason_label = self.SIGNAL_REASON_MAP.get(stype, sig.description)
            reasons.append(f"+{pts} pts: {reason_label}")

        # 2. Correlation Bonuses (Section 8)
        bonus_score = 0

        # Correlation 1: Temp execution + unsigned process + startup persistence (+20 pts)
        has_temp = SignalType.TEMP_PATH_EXECUTION in seen_signal_types
        has_unsigned = SignalType.UNSIGNED_PROCESS in seen_signal_types
        has_startup = SignalType.NEW_STARTUP_ENTRY in seen_signal_types or SignalType.STARTUP_TARGET_CHANGED in seen_signal_types

        if has_temp and has_unsigned and has_startup:
            bonus_score += 20
            reasons.append("+20 pts: Correlation bonus: Temp execution + unsigned binary + startup persistence")

        # Correlation 2: USB device + execution from removable/temp + startup (+25 pts)
        has_usb = (
            SignalType.UNKNOWN_USB_INSERTED in seen_signal_types or
            "USB_LINKED_EXECUTION" in seen_signal_types or
            SignalType.REMOVABLE_MEDIA_EXECUTION in seen_signal_types
        )
        if has_usb and (has_temp or SignalType.REMOVABLE_MEDIA_EXECUTION in seen_signal_types) and has_startup:
            bonus_score += 25
            reasons.append("+25 pts: Correlation bonus: Removable media connection + execution + persistence")

        # Correlation 3: Login failure burst + session unlock/access (+15 pts)
        has_burst = SignalType.REPEATED_LOGIN_FAILURES in seen_signal_types
        has_unlock = SignalType.SUSPICIOUS_SESSION_UNLOCK in seen_signal_types
        if has_burst and has_unlock:
            bonus_score += 15
            reasons.append("+15 pts: Correlation bonus: Rapid failed login burst followed by session unlock")

        # Correlation 4: Unusual parent process + (temp or unsigned) (+15 pts)
        has_parent = SignalType.UNUSUAL_PARENT_PROCESS in seen_signal_types
        if has_parent and (has_temp or has_unsigned):
            bonus_score += 15
            reasons.append("+15 pts: Correlation bonus: Suspicious parent process + unverified executable location")

        # Correlation 5: Posture degraded + (unsigned or startup persistence) (+15 pts)
        has_posture = (
            SignalType.DEFENDER_RTP_DISABLED in seen_signal_types or
            SignalType.FIREWALL_DEGRADED in seen_signal_types or
            SignalType.SECURITY_POSTURE_DEGRADED in seen_signal_types
        )
        if has_posture and (has_unsigned or has_startup):
            bonus_score += 15
            reasons.append("+15 pts: Correlation bonus: Active persistence/execution while defense posture is degraded")

        # 3. Total Normalized Score
        total_score = max(0, min(100, base_score + bonus_score))
        level = ThreatLevel.from_score(total_score)
        reasons.append(f"Total: {total_score} / 100 ({level})")

        # 4. Confidence Evaluation (Section 22, 23)
        confidence = self._calculate_confidence(cluster, seen_signal_types)

        # 5. Summary Generation (Section 20, 21)
        summary = self._generate_summary(cluster, total_score, level, confidence)

        # Timestamps
        created_at = existing_assessment.created_at_utc if existing_assessment else cluster.created_at_utc
        updated_at = cluster.updated_at_utc

        assessment_id = existing_assessment.id if existing_assessment else f"threat_{cluster.cluster_id}"

        return ThreatAssessment.create(
            subject_type=cluster.subject_type,
            subject_id=cluster.subject_id,
            subject_label=cluster.subject_label,
            score=total_score,
            signals=cluster.signals,
            confidence=confidence,
            summary=summary,
            reasons=reasons,
            status=existing_assessment.status if existing_assessment else ThreatStatus.ACTIVE,
            assessment_id=assessment_id,
            created_at_utc=created_at,
            updated_at_utc=updated_at,
        )

    def _calculate_confidence(self, cluster: SignalCluster, signal_types: Set[str]) -> str:
        """
        Determines confidence based on independent evidence sources and OS telemetry depth.
        Never fabricates certainty for single weak signals.
        """
        # Count distinct subject domains involved in the cluster
        sources = set()
        for s in cluster.signals:
            sources.add(s.subject_type)

        # Defender confirmation is high certainty
        has_defender = (
            SignalType.DEFENDER_SEVERE_THREAT in signal_types or
            SignalType.DEFENDER_RTP_DISABLED in signal_types
        )
        if has_defender:
            return ThreatConfidence.HIGH

        if len(sources) >= 3 or len(cluster.signals) >= 4 or (len(sources) >= 2 and len(cluster.signals) >= 3):
            return ThreatConfidence.HIGH
        elif len(sources) >= 2 or len(cluster.signals) >= 2:
            return ThreatConfidence.MEDIUM
        return ThreatConfidence.LOW

    def _generate_summary(
        self,
        cluster: SignalCluster,
        score: int,
        level: str,
        confidence: str
    ) -> str:
        """Constructs concise, evidence-based explanatory prose."""
        sub = cluster.subject_label
        sig_count = len(cluster.signals)

        if level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL):
            return (
                f"Elevated risk activity observed for '{sub}'. "
                f"Detected {sig_count} correlated security signals with {confidence.lower()} confidence. "
                "Multiple persistence or execution anomalies require attention."
            )
        elif level == ThreatLevel.MEDIUM:
            return (
                f"Unusual behavior observed for '{sub}'. "
                f"Detected {sig_count} security signals ({score}/100) with {confidence.lower()} confidence."
            )
        elif level == ThreatLevel.LOW:
            return f"Low risk security signal recorded for '{sub}' ({score}/100)."
        else:
            return f"Informational security observation for '{sub}' ({score}/100)."
