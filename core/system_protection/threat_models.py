"""
NEXUS Shield Phase 3: Canonical Threat & Correlation Models.

Provides:
- SecuritySignal: Canonical representation of an observed security signal
- ThreatAssessment: Correlated threat evaluation for a subject entity
- SecurityAlert: User-facing alert generated when risk thresholds are crossed
- ThreatLevel, ThreatStatus, ThreatConfidence, SignalType constants

Strictly observational and non-controlling.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from .models import _format_iso_utc, _redact_user_path


class SignalType:
    # Process signals
    UNSIGNED_PROCESS = "UNSIGNED_PROCESS"
    UNKNOWN_PUBLISHER = "UNKNOWN_PUBLISHER"
    TEMP_PATH_EXECUTION = "TEMP_PATH_EXECUTION"
    DOWNLOADS_EXECUTION = "DOWNLOADS_EXECUTION"
    UNUSUAL_PARENT_PROCESS = "UNUSUAL_PARENT_PROCESS"
    HASH_CHANGED = "HASH_CHANGED"

    # Persistence signals
    NEW_STARTUP_ENTRY = "NEW_STARTUP_ENTRY"
    STARTUP_TARGET_CHANGED = "STARTUP_TARGET_CHANGED"
    NEW_SCHEDULED_TASK = "NEW_SCHEDULED_TASK"
    SCHEDULED_TASK_MODIFIED = "SCHEDULED_TASK_MODIFIED"
    NEW_SERVICE_REGISTERED = "NEW_SERVICE_REGISTERED"
    SERVICE_TARGET_MODIFIED = "SERVICE_TARGET_MODIFIED"

    # Hardware & Peripheral signals
    UNKNOWN_USB_INSERTED = "UNKNOWN_USB_INSERTED"
    REVOKED_USB_CONNECTED = "REVOKED_USB_CONNECTED"
    REMOVABLE_MEDIA_EXECUTION = "REMOVABLE_MEDIA_EXECUTION"

    # Authentication & Session signals
    REPEATED_LOGIN_FAILURES = "REPEATED_LOGIN_FAILURES"
    ACCOUNT_LOCKED_OUT = "ACCOUNT_LOCKED_OUT"
    SUSPICIOUS_SESSION_UNLOCK = "SUSPICIOUS_SESSION_UNLOCK"

    # Telemetry & Collector Health signals
    COLLECTOR_HEALTH_WARNING = "COLLECTOR_HEALTH_WARNING"

    # Posture degradation signals (Phase 1 integration)
    DEFENDER_RTP_DISABLED = "DEFENDER_RTP_DISABLED"
    DEFENDER_AV_DISABLED = "DEFENDER_AV_DISABLED"
    DEFENDER_BEHAVIOR_MON_DISABLED = "DEFENDER_BEHAVIOR_MON_DISABLED"
    DEFENDER_SEVERE_THREAT = "DEFENDER_SEVERE_THREAT"
    FIREWALL_DEGRADED = "FIREWALL_DEGRADED"
    SECURITY_POSTURE_DEGRADED = "SECURITY_POSTURE_DEGRADED"


class ThreatLevel:
    INFO = "INFO"          # 0 - 19
    LOW = "LOW"            # 20 - 39
    MEDIUM = "MEDIUM"      # 40 - 59
    HIGH = "HIGH"          # 60 - 79
    CRITICAL = "CRITICAL"  # 80 - 100

    ALL = [INFO, LOW, MEDIUM, HIGH, CRITICAL]

    @classmethod
    def from_score(cls, score: int) -> str:
        s = max(0, min(100, int(score)))
        if s >= 80:
            return cls.CRITICAL
        elif s >= 60:
            return cls.HIGH
        elif s >= 40:
            return cls.MEDIUM
        elif s >= 20:
            return cls.LOW
        return cls.INFO


class ThreatStatus:
    ACTIVE = "ACTIVE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    EXPIRED = "EXPIRED"

    ALL = [ACTIVE, ACKNOWLEDGED, RESOLVED, EXPIRED]


class ThreatConfidence:
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    ALL = [LOW, MEDIUM, HIGH]


class EvidenceSemantic:
    OBSERVATION = "OBSERVATION"
    SUSPICIOUS_INDICATOR = "SUSPICIOUS_INDICATOR"
    CORRELATED_THREAT = "CORRELATED_THREAT"
    CONFIRMED_INCIDENT = "CONFIRMED_INCIDENT"

    ALL = [OBSERVATION, SUSPICIOUS_INDICATOR, CORRELATED_THREAT, CONFIRMED_INCIDENT]


class AlertCategory:
    SECURITY_THREAT_ALERT = "SECURITY_THREAT_ALERT"
    MONITOR_HEALTH_WARNING = "MONITOR_HEALTH_WARNING"
    POLICY_WARNING = "POLICY_WARNING"
    INFORMATIONAL_EVENT = "INFORMATIONAL_EVENT"

    ALL = [SECURITY_THREAT_ALERT, MONITOR_HEALTH_WARNING, POLICY_WARNING, INFORMATIONAL_EVENT]


@dataclass
class SecuritySignal:
    """Canonical security signal extracted from raw events or posture changes."""
    id: str
    signal_type: str
    timestamp_utc: datetime
    severity: str
    weight: int
    subject_type: str       # "process", "file", "startup", "device", "account", "system"
    subject_id: Optional[str]
    description: str
    evidence_event_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        signal_type: str,
        severity: str,
        weight: int,
        subject_type: str,
        subject_id: Optional[str],
        description: str,
        evidence_event_ids: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        timestamp_utc: Optional[datetime] = None,
        signal_id: Optional[str] = None,
    ) -> "SecuritySignal":
        ts = timestamp_utc or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return cls(
            id=signal_id or f"sig_{uuid.uuid4().hex[:12]}",
            signal_type=signal_type,
            timestamp_utc=ts,
            severity=severity,
            weight=weight,
            subject_type=subject_type,
            subject_id=subject_id,
            description=_redact_user_path(description),
            evidence_event_ids=list(evidence_event_ids or []),
            metadata=metadata or {},
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "signal_type": self.signal_type,
            "timestamp_utc": _format_iso_utc(self.timestamp_utc),
            "severity": self.severity,
            "weight": self.weight,
            "subject_type": self.subject_type,
            "subject_id": _redact_user_path(self.subject_id) if self.subject_id else None,
            "description": self.description,
            "evidence_event_ids": self.evidence_event_ids,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SecuritySignal":
        ts = datetime.now(timezone.utc)
        ts_str = data.get("timestamp_utc")
        if ts_str:
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            except Exception:
                pass
        return cls(
            id=data.get("id", f"sig_{uuid.uuid4().hex[:12]}"),
            signal_type=data.get("signal_type", SignalType.UNSIGNED_PROCESS),
            timestamp_utc=ts,
            severity=data.get("severity", "INFO"),
            weight=int(data.get("weight", 0)),
            subject_type=data.get("subject_type", "process"),
            subject_id=data.get("subject_id"),
            description=data.get("description", ""),
            evidence_event_ids=data.get("evidence_event_ids") or [],
            metadata=data.get("metadata") or {},
        )


@dataclass
class ThreatAssessment:
    """Correlated threat assessment combining multiple security signals for a subject."""
    id: str
    created_at_utc: datetime
    updated_at_utc: datetime

    subject_type: str
    subject_id: Optional[str]
    subject_label: str

    score: int
    level: str

    signals: List[SecuritySignal] = field(default_factory=list)
    evidence_event_ids: List[str] = field(default_factory=list)

    confidence: str = ThreatConfidence.LOW
    summary: str = ""
    reasons: List[str] = field(default_factory=list)

    status: str = ThreatStatus.ACTIVE
    evidence_semantic: str = EvidenceSemantic.SUSPICIOUS_INDICATOR

    @classmethod
    def create(
        cls,
        subject_type: str,
        subject_id: Optional[str],
        subject_label: str,
        score: int,
        signals: List[SecuritySignal],
        confidence: str = ThreatConfidence.LOW,
        summary: str = "",
        reasons: Optional[List[str]] = None,
        status: str = ThreatStatus.ACTIVE,
        assessment_id: Optional[str] = None,
        created_at_utc: Optional[datetime] = None,
        updated_at_utc: Optional[datetime] = None,
        evidence_semantic: Optional[str] = None,
    ) -> "ThreatAssessment":
        now = datetime.now(timezone.utc)
        c_at = created_at_utc or now
        if c_at.tzinfo is None:
            c_at = c_at.replace(tzinfo=timezone.utc)
        u_at = updated_at_utc or now
        if u_at.tzinfo is None:
            u_at = u_at.replace(tzinfo=timezone.utc)

        ev_ids: List[str] = []
        for s in signals:
            for eid in s.evidence_event_ids:
                if eid not in ev_ids:
                    ev_ids.append(eid)

        normalized_score = max(0, min(100, int(score)))
        level = ThreatLevel.from_score(normalized_score)

        sem = evidence_semantic or (
            EvidenceSemantic.CONFIRMED_INCIDENT if any(s.signal_type == SignalType.DEFENDER_SEVERE_THREAT for s in signals)
            else EvidenceSemantic.CORRELATED_THREAT if len(signals) >= 2 or normalized_score >= 40
            else EvidenceSemantic.SUSPICIOUS_INDICATOR if normalized_score >= 20
            else EvidenceSemantic.OBSERVATION
        )

        return cls(
            id=assessment_id or f"threat_{uuid.uuid4().hex[:12]}",
            created_at_utc=c_at,
            updated_at_utc=u_at,
            subject_type=subject_type,
            subject_id=subject_id,
            subject_label=_redact_user_path(subject_label),
            score=normalized_score,
            level=level,
            signals=signals,
            evidence_event_ids=ev_ids,
            confidence=confidence,
            summary=_redact_user_path(summary),
            reasons=list(reasons or []),
            status=status,
            evidence_semantic=sem,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "created_at_utc": _format_iso_utc(self.created_at_utc),
            "updated_at_utc": _format_iso_utc(self.updated_at_utc),
            "subject_type": self.subject_type,
            "subject_id": _redact_user_path(self.subject_id) if self.subject_id else None,
            "subject_label": self.subject_label,
            "score": self.score,
            "level": self.level,
            "signals": [s.to_dict() for s in self.signals],
            "signals_count": len(self.signals),
            "evidence_event_ids": self.evidence_event_ids,
            "confidence": self.confidence,
            "summary": self.summary,
            "reasons": self.reasons,
            "status": self.status,
            "evidence_semantic": self.evidence_semantic,
            "action_taken": "None. Monitoring and alerting only.",
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ThreatAssessment":
        now = datetime.now(timezone.utc)
        c_at, u_at = now, now
        if data.get("created_at_utc"):
            try:
                c_at = datetime.fromisoformat(data["created_at_utc"].replace("Z", "+00:00"))
            except Exception:
                pass
        if data.get("updated_at_utc"):
            try:
                u_at = datetime.fromisoformat(data["updated_at_utc"].replace("Z", "+00:00"))
            except Exception:
                pass

        raw_signals = data.get("signals") or []
        parsed_signals = [
            s if isinstance(s, SecuritySignal) else SecuritySignal.from_dict(s)
            for s in raw_signals
        ]

        return cls(
            id=data.get("id", f"threat_{uuid.uuid4().hex[:12]}"),
            created_at_utc=c_at,
            updated_at_utc=u_at,
            subject_type=data.get("subject_type", "process"),
            subject_id=data.get("subject_id"),
            subject_label=data.get("subject_label", "Unknown Subject"),
            score=int(data.get("score", 0)),
            level=data.get("level", ThreatLevel.INFO),
            signals=parsed_signals,
            evidence_event_ids=data.get("evidence_event_ids") or [],
            confidence=data.get("confidence", ThreatConfidence.LOW),
            summary=data.get("summary", ""),
            reasons=data.get("reasons") or [],
            status=data.get("status", ThreatStatus.ACTIVE),
            evidence_semantic=data.get("evidence_semantic", EvidenceSemantic.SUSPICIOUS_INDICATOR),
        )


@dataclass
class SecurityAlert:
    """User-facing notification record dispatched when threat thresholds are breached."""
    id: str
    assessment_id: str
    alert_key: str
    level: str
    title: str
    message: str
    created_at_utc: datetime
    acknowledged: bool = False
    acknowledged_at_utc: Optional[datetime] = None
    dispatched_notification: bool = False
    category: str = AlertCategory.SECURITY_THREAT_ALERT
    evidence_summary: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        assessment_id: str,
        alert_key: str,
        level: str,
        title: str,
        message: str,
        dispatched_notification: bool = False,
        evidence_summary: Optional[Dict[str, Any]] = None,
        created_at_utc: Optional[datetime] = None,
        alert_id: Optional[str] = None,
        category: Optional[str] = None,
    ) -> "SecurityAlert":
        ts = created_at_utc or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return cls(
            id=alert_id or f"alert_{uuid.uuid4().hex[:12]}",
            assessment_id=assessment_id,
            alert_key=alert_key,
            level=level,
            title=title,
            message=_redact_user_path(message),
            created_at_utc=ts,
            acknowledged=False,
            acknowledged_at_utc=None,
            dispatched_notification=dispatched_notification,
            category=category or AlertCategory.SECURITY_THREAT_ALERT,
            evidence_summary=evidence_summary or {},
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "assessment_id": self.assessment_id,
            "alert_key": self.alert_key,
            "level": self.level,
            "title": self.title,
            "message": self.message,
            "created_at_utc": _format_iso_utc(self.created_at_utc),
            "acknowledged": self.acknowledged,
            "acknowledged_at_utc": _format_iso_utc(self.acknowledged_at_utc) if self.acknowledged_at_utc else None,
            "dispatched_notification": self.dispatched_notification,
            "category": self.category,
            "evidence_summary": self.evidence_summary,
            "action_taken": "None. Monitoring and alerting only.",
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SecurityAlert":
        now = datetime.now(timezone.utc)
        c_at = now
        if data.get("created_at_utc"):
            try:
                c_at = datetime.fromisoformat(data["created_at_utc"].replace("Z", "+00:00"))
            except Exception:
                pass
        ack_at = None
        if data.get("acknowledged_at_utc"):
            try:
                ack_at = datetime.fromisoformat(data["acknowledged_at_utc"].replace("Z", "+00:00"))
            except Exception:
                pass

        return cls(
            id=data.get("id", f"alert_{uuid.uuid4().hex[:12]}"),
            assessment_id=data.get("assessment_id", ""),
            alert_key=data.get("alert_key", ""),
            level=data.get("level", ThreatLevel.INFO),
            title=data.get("title", ""),
            message=data.get("message", ""),
            created_at_utc=c_at,
            acknowledged=bool(data.get("acknowledged", False)),
            acknowledged_at_utc=ack_at,
            dispatched_notification=bool(data.get("dispatched_notification", False)),
            category=data.get("category", AlertCategory.SECURITY_THREAT_ALERT),
            evidence_summary=data.get("evidence_summary") or {},
        )
