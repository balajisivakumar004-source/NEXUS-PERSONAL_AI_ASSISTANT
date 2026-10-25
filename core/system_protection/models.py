"""
NEXUS Shield — Canonical Security Data Models (Phase 1: Read-Only)
Normalized data structures for Windows Defender, Windows Firewall, Threat History,
Deterministic Health Evaluation, and System Protection Snapshots.
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class ShieldHealthState(str, Enum):
    PROTECTED = "PROTECTED"
    ATTENTION_NEEDED = "ATTENTION_NEEDED"
    AT_RISK = "AT_RISK"
    UNKNOWN = "UNKNOWN"


class ProtectionTelemetryStatus(str, Enum):
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    COLLECTION_ERROR = "COLLECTION_ERROR"


class TelemetryEvidenceLevel(str, Enum):
    AUTHORITATIVE_EFFECTIVE_STATE = "AUTHORITATIVE_EFFECTIVE_STATE"
    CACHED_AUTHORITATIVE = "CACHED_AUTHORITATIVE"
    CONFIGURATION_ONLY = "CONFIGURATION_ONLY"
    COLLECTION_ERROR = "COLLECTION_ERROR"
    UNAVAILABLE = "UNAVAILABLE"


def _format_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Helper to convert datetime into canonical ISO 8601 UTC string."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _redact_user_path(raw_path: str) -> str:
    """
    Redacts local user account names from filesystem paths for privacy (Section 12).
    Example: 'C:\\Users\\john_doe\\Downloads\\file.exe' -> 'C:\\Users\\[USER]\\Downloads\\file.exe'
    """
    if not raw_path:
        return ""
    # Windows User directory pattern
    redacted = re.sub(
        r'([A-Za-z]:[\\/]Users[\\/])([^\s\\/]+)',
        r'\1[USER]',
        raw_path,
        flags=re.IGNORECASE
    )
    # Unix /home/user pattern
    redacted = re.sub(
        r'(/home/)([^/\s]+)',
        r'\1[USER]',
        redacted
    )
    return redacted


@dataclass
class DefenderStatus:
    """Windows Defender security telemetry model."""
    available: bool = False
    antivirus_enabled: Optional[bool] = None
    antispyware_enabled: Optional[bool] = None
    real_time_protection_enabled: Optional[bool] = None
    behavior_monitor_enabled: Optional[bool] = None
    cloud_protection_enabled: Optional[bool] = None
    tamper_protection_enabled: Optional[bool] = None

    engine_version: Optional[str] = None
    signature_version: Optional[str] = None
    signature_updated_at: Optional[datetime] = None
    signature_age_hours: Optional[float] = None

    last_quick_scan_at: Optional[datetime] = None
    last_full_scan_at: Optional[datetime] = None

    source: str = "windows_security"
    error: Optional[str] = None
    duration_ms: float = 0.0
    status: str = ProtectionTelemetryStatus.UNKNOWN.value
    collected_at: Optional[str] = None
    evidence_level: str = TelemetryEvidenceLevel.UNAVAILABLE.value
    confidence_score: float = 0.0
    effective_state_verified: bool = False
    raw_configuration: Optional[Dict[str, Any]] = None
    conflict_detected: bool = False
    conflict_details: Optional[str] = None

    @property
    def definitions_outdated(self) -> bool:
        """Helper to determine if signatures are outdated (>72 hours)."""
        return self.signature_age_hours is not None and self.signature_age_hours > 72.0

    def compute_status(self) -> str:
        if self.error:
            return ProtectionTelemetryStatus.COLLECTION_ERROR.value
        if not self.available:
            return ProtectionTelemetryStatus.UNKNOWN.value
        # If evidence is configuration-only, it cannot confirm effective real-time protection
        if self.evidence_level == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
            if self.antivirus_enabled is False or self.real_time_protection_enabled is False:
                return ProtectionTelemetryStatus.DISABLED.value
            # Configuration may show enabled, but effective runtime is unverified:
            return ProtectionTelemetryStatus.UNKNOWN.value

        if self.antivirus_enabled is True and self.real_time_protection_enabled is True:
            return ProtectionTelemetryStatus.ENABLED.value
        if self.antivirus_enabled is False or self.real_time_protection_enabled is False:
            return ProtectionTelemetryStatus.DISABLED.value
        if self.antivirus_enabled is None and self.real_time_protection_enabled is None:
            return ProtectionTelemetryStatus.UNKNOWN.value
        return ProtectionTelemetryStatus.PARTIAL.value

    def to_dict(self) -> Dict[str, Any]:
        computed = self.compute_status() if self.status == ProtectionTelemetryStatus.UNKNOWN.value else self.status
        return {
            "available": self.available,
            "status": computed,
            "antivirus_enabled": self.antivirus_enabled,
            "antispyware_enabled": self.antispyware_enabled,
            "real_time_protection_enabled": self.real_time_protection_enabled,
            "behavior_monitor_enabled": self.behavior_monitor_enabled,
            "cloud_protection_enabled": self.cloud_protection_enabled,
            "tamper_protection_enabled": self.tamper_protection_enabled,
            "engine_version": self.engine_version,
            "signature_version": self.signature_version,
            "signature_updated_at": _format_iso_utc(self.signature_updated_at),
            "signature_age_hours": round(self.signature_age_hours, 1) if self.signature_age_hours is not None else None,
            "definitions_outdated": self.definitions_outdated,
            "last_quick_scan_at": _format_iso_utc(self.last_quick_scan_at),
            "last_full_scan_at": _format_iso_utc(self.last_full_scan_at),
            "source": self.source,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "collected_at": self.collected_at,
            "evidence_level": self.evidence_level,
            "confidence_score": self.confidence_score,
            "effective_state_verified": self.effective_state_verified,
            "raw_configuration": self.raw_configuration,
            "conflict_detected": self.conflict_detected,
            "conflict_details": self.conflict_details,
        }


@dataclass
class FirewallProfileStatus:
    """Individual Windows Firewall profile status."""
    profile: str
    enabled: Optional[bool] = None
    default_inbound_action: Optional[str] = None
    default_outbound_action: Optional[str] = None
    evidence_level: str = TelemetryEvidenceLevel.UNAVAILABLE.value
    raw_configuration: Optional[Dict[str, Any]] = None
    effective_state_verified: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "profile": self.profile,
            "enabled": self.enabled,
            "default_inbound_action": self.default_inbound_action,
            "default_outbound_action": self.default_outbound_action,
            "evidence_level": self.evidence_level,
            "raw_configuration": self.raw_configuration,
            "effective_state_verified": self.effective_state_verified,
        }


@dataclass
class FirewallStatus:
    """Aggregated Windows Firewall status across Domain, Private, and Public profiles."""
    available: bool = False
    profiles: List[FirewallProfileStatus] = field(default_factory=list)
    domain_enabled: Optional[bool] = None
    private_enabled: Optional[bool] = None
    public_enabled: Optional[bool] = None
    source: str = "windows_security"
    error: Optional[str] = None
    duration_ms: float = 0.0
    status: str = ProtectionTelemetryStatus.UNKNOWN.value
    collected_at: Optional[str] = None
    evidence_level: str = TelemetryEvidenceLevel.UNAVAILABLE.value
    confidence_score: float = 0.0
    effective_state_verified: bool = False
    raw_configuration: Optional[Dict[str, Any]] = None
    conflict_detected: bool = False
    conflict_details: Optional[str] = None

    @property
    def all_profiles_active(self) -> bool:
        if not self.available or self.domain_enabled is None or self.private_enabled is None or self.public_enabled is None:
            return False
        return self.domain_enabled is True and self.private_enabled is True and self.public_enabled is True

    @property
    def any_profile_active(self) -> bool:
        if not self.available:
            return False
        return bool(self.domain_enabled is True or self.private_enabled is True or self.public_enabled is True)

    @property
    def domain_profile(self) -> FirewallProfileStatus:
        for p in self.profiles:
            if (p.profile or "").lower() == "domain":
                return p
        return FirewallProfileStatus(profile="Domain", enabled=self.domain_enabled)

    @property
    def private_profile(self) -> FirewallProfileStatus:
        for p in self.profiles:
            if (p.profile or "").lower() == "private":
                return p
        return FirewallProfileStatus(profile="Private", enabled=self.private_enabled)

    @property
    def public_profile(self) -> FirewallProfileStatus:
        for p in self.profiles:
            if (p.profile or "").lower() == "public":
                return p
        return FirewallProfileStatus(profile="Public", enabled=self.public_enabled)

    def compute_status(self) -> str:
        if self.error:
            return ProtectionTelemetryStatus.COLLECTION_ERROR.value
        if not self.available:
            return ProtectionTelemetryStatus.UNKNOWN.value
        # If evidence is configuration-only, cannot confirm effective packet filtering policy
        if self.evidence_level == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
            if self.domain_enabled is False and self.private_enabled is False and self.public_enabled is False:
                return ProtectionTelemetryStatus.DISABLED.value
            if self.domain_enabled is False or self.private_enabled is False or self.public_enabled is False:
                return ProtectionTelemetryStatus.PARTIAL.value
            # All local profiles configured enabled, but effective policy unverified:
            return ProtectionTelemetryStatus.UNKNOWN.value

        if self.all_profiles_active:
            return ProtectionTelemetryStatus.ENABLED.value
        if self.domain_enabled is False and self.private_enabled is False and self.public_enabled is False:
            return ProtectionTelemetryStatus.DISABLED.value
        if self.any_profile_active:
            return ProtectionTelemetryStatus.PARTIAL.value
        return ProtectionTelemetryStatus.UNKNOWN.value

    def to_dict(self) -> Dict[str, Any]:
        computed = self.compute_status() if self.status == ProtectionTelemetryStatus.UNKNOWN.value else self.status
        return {
            "available": self.available,
            "status": computed,
            "profiles": [p.to_dict() for p in self.profiles],
            "domain_enabled": self.domain_enabled,
            "private_enabled": self.private_enabled,
            "public_enabled": self.public_enabled,
            "all_active": self.all_profiles_active,
            "any_active": self.any_profile_active,
            "source": self.source,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "collected_at": self.collected_at,
            "evidence_level": self.evidence_level,
            "confidence_score": self.confidence_score,
            "effective_state_verified": self.effective_state_verified,
            "raw_configuration": self.raw_configuration,
            "conflict_detected": self.conflict_detected,
            "conflict_details": self.conflict_details,
        }


@dataclass
class ThreatRecord:
    """Individual threat or malware detection record."""
    threat_id: Optional[str] = None
    name: str = "Unknown Threat"
    severity: str = "Unknown"
    status: str = "Detected"
    detected_at: Optional[datetime] = None
    affected_items: List[str] = field(default_factory=list)
    source: str = "defender_detections"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "threat_id": self.threat_id,
            "name": self.name,
            "severity": self.severity,
            "status": self.status,
            "detected_at": _format_iso_utc(self.detected_at),
            "affected_items": [_redact_user_path(item) for item in self.affected_items],
            "source": self.source,
        }


@dataclass
class HealthDeduction:
    """Audit item explaining deduction in security health score."""
    reason: str
    points: int
    category: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reason": self.reason,
            "points": self.points,
            "category": self.category,
        }


@dataclass
class ShieldHealthEvaluation:
    """Deterministic security health assessment and explainability model."""
    state: str = ShieldHealthState.UNKNOWN.value
    score: int = 0
    summary: str = ""
    deductions: List[HealthDeduction] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    evaluated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "score": self.score,
            "summary": self.summary,
            "deductions": [d.to_dict() for d in self.deductions],
            "warnings": self.warnings,
            "evaluated_at": self.evaluated_at,
        }


@dataclass
class SecuritySnapshot:
    """Complete consolidated security snapshot for NEXUS Shield."""
    status: str = "success"  # success | partial | error
    shield_state: str = ShieldHealthState.UNKNOWN.value
    shield_score: int = 0
    health_evaluation: Optional[ShieldHealthEvaluation] = None
    defender: Optional[DefenderStatus] = None
    firewall: Optional[FirewallStatus] = None
    recent_threats: List[ThreatRecord] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    checked_at: str = ""
    cache_hit: bool = False
    stale: bool = False
    timings_ms: Dict[str, float] = field(default_factory=dict)
    error: Optional[str] = None
    evidence_level: str = TelemetryEvidenceLevel.UNAVAILABLE.value
    evidence_confidence: float = 0.0

    @property
    def timestamp_utc(self) -> datetime:
        if self.checked_at:
            try:
                clean = self.checked_at.replace("Z", "+00:00")
                return datetime.fromisoformat(clean)
            except Exception:
                pass
        return datetime.now(timezone.utc)

    @property
    def threats(self) -> List[ThreatRecord]:
        return self.recent_threats

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "shield_state": self.shield_state,
            "shield_score": self.shield_score,
            "health_evaluation": self.health_evaluation.to_dict() if self.health_evaluation else None,
            "defender": self.defender.to_dict() if self.defender else None,
            "firewall": self.firewall.to_dict() if self.firewall else None,
            "recent_threats": [t.to_dict() for t in self.recent_threats],
            "threats": [t.to_dict() for t in self.recent_threats],
            "warnings": self.warnings,
            "checked_at": self.checked_at,
            "timestamp": self.checked_at,
            "timestamp_utc": _format_iso_utc(self.timestamp_utc),
            "cache_hit": self.cache_hit,
            "stale": self.stale,
            "timings_ms": self.timings_ms,
            "error": self.error,
            "evidence_level": self.evidence_level,
            "evidence_confidence": self.evidence_confidence,
        }
