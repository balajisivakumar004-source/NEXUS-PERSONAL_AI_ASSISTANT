"""
NEXUS Shield Phase 5: Security Intelligence & Evidence Data Models.

Defines:
- SecurityEvidence: Canonical evidence unit grounded in Phase 1-4 telemetry.
- SecurityExplanation: Grounded, Jarvis-style structured explanation response.
- ClaimCategory, EvidenceQuality, DetailMode enums.
"""

from __future__ import annotations
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        clean = s.replace("Z", "+00:00")
        return datetime.fromisoformat(clean)
    except Exception:
        return None


class ClaimCategory:
    """Categorizes the factual epistemological nature of a security statement."""
    OBSERVED = "OBSERVED"                         # Direct OS sensor observation (e.g. process launched)
    INFERRED = "INFERRED"                         # Inferred from correlated events
    ASSESSED = "ASSESSED"                         # Deterministic heuristic scoring (e.g. risk score 65)
    CONFIRMED_BY_PROVIDER = "CONFIRMED_BY_PROVIDER"  # Confirmed by Windows Defender / OS provider
    UNKNOWN = "UNKNOWN"                           # Telemetry unobserved or unavailable


class EvidenceQuality:
    HIGH = "HIGH"        # Direct OS/provider authoritative record
    MEDIUM = "MEDIUM"    # Correlated Phase 2/3 behavioral telemetry
    LOW = "LOW"          # Incomplete or partial metadata


class DetailMode:
    BRIEF = "brief"          # 2-4 sentences (<=120 words)
    STANDARD = "standard"    # Balanced explanation (<=350 words, default)
    TECHNICAL = "technical"  # Comprehensive score breakdown, timestamps, IDs (<=700 words)

    ALL = [BRIEF, STANDARD, TECHNICAL]


@dataclass
class SecurityEvidence:
    """
    Canonical evidence unit grounded in actual NEXUS Shield Phase 1-4 telemetry.
    Never invented or hallucinated.
    """
    evidence_id: str                           # Short reference ID e.g. "E1", "E2"
    evidence_type: str                         # e.g. "process_event", "threat_assessment"
    source_phase: int                          # 1, 2, 3, or 4
    timestamp_utc: Optional[datetime]          # Actual occurrence time
    subject: Optional[str]                     # Target process, file, device, or system
    summary: str                               # Concise human-readable factual description
    raw_reference_id: Optional[str] = None     # ID in underlying database
    confidence: str = "HIGH"                   # HIGH, MEDIUM, LOW
    metadata: Dict[str, Any] = field(default_factory=dict) # Underlying telemetry attributes
    quality: str = EvidenceQuality.HIGH        # HIGH, MEDIUM, LOW
    claim_category: str = ClaimCategory.OBSERVED
    source_table: Optional[str] = None         # DB table provenance

    def get_chip_label(self) -> str:
        """User-friendly chip tag for UI citation drill-down."""
        type_labels = {
            "posture_snapshot": "Security Posture",
            "defender_status": "Defender Status",
            "firewall_status": "Firewall Status",
            "threat_detection": "Defender Threat",
            "process_event": "Process Event",
            "startup_event": "Startup Event",
            "usb_event": "USB Event",
            "login_event": "Login Event",
            "security_signal": "Security Signal",
            "threat_assessment": "Threat Assessment",
            "security_alert": "Security Alert",
            "defensive_action": "Defensive Action",
            "audit_record": "Audit Ledger",
            "trusted_item": "Trusted Item",
            "security_policy": "Security Policy"
        }
        return type_labels.get(self.evidence_type, self.evidence_type.replace("_", " ").title())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "evidence_type": self.evidence_type,
            "source_phase": self.source_phase,
            "timestamp_utc": _to_iso(self.timestamp_utc),
            "subject": self.subject,
            "summary": self.summary,
            "raw_reference_id": self.raw_reference_id,
            "confidence": self.confidence,
            "quality": self.quality,
            "claim_category": self.claim_category,
            "source_table": self.source_table,
            "chip_label": self.get_chip_label(),
            "metadata": self.metadata
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> SecurityEvidence:
        return cls(
            evidence_id=d.get("evidence_id", ""),
            evidence_type=d.get("evidence_type", "unknown"),
            source_phase=int(d.get("source_phase", 1)),
            timestamp_utc=_parse_iso(d.get("timestamp_utc")),
            subject=d.get("subject"),
            summary=d.get("summary", ""),
            raw_reference_id=d.get("raw_reference_id"),
            confidence=d.get("confidence", "MEDIUM"),
            metadata=d.get("metadata", {}),
            quality=d.get("quality", EvidenceQuality.HIGH),
            claim_category=d.get("claim_category", ClaimCategory.OBSERVED),
            source_table=d.get("source_table")
        )


@dataclass
class SecurityExplanation:
    """
    Canonical explanation result grounded in retrieved Shield evidence.
    Answers user questions with Jarvis-like calm, concise, technically accurate clarity.
    """
    answer: str                                # The factual, calm explanation text
    confidence: str                            # Overall explanation confidence (HIGH, MEDIUM, LOW)
    evidence_ids: List[str]                    # Sequence of cited evidence IDs (e.g. ["E1", "E2"])
    evidence_count: int                        # Total pieces of evidence retrieved and used
    unsupported_claims: List[str]              # Claims stripped or flagged during grounding validation
    recommended_actions: List[Dict[str, Any]]  # Existing safe Phase 4 action recommendations (if any)
    generated_at_utc: datetime                 # Timestamp of generation
    grounded: bool                             # True if 100% of claims are anchored to evidence
    intent: str = "SECURITY_SUMMARY"           # Classified security intent
    detail_mode: str = DetailMode.STANDARD     # brief, standard, or technical
    evidence_items: List[Dict[str, Any]] = field(default_factory=list) # Full structured evidence list for UI
    telemetry: Dict[str, Any] = field(default_factory=dict)            # Timing and execution telemetry
    observed_facts: List[str] = field(default_factory=list)            # Direct observed telemetry facts
    inferences: List[str] = field(default_factory=list)                # Bounded heuristic correlations
    uncertainties: List[str] = field(default_factory=list)             # Known telemetry gaps or unavailable sources
    recommendations: List[str] = field(default_factory=list)           # Safe non-destructive owner recommendations

    def to_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "confidence": self.confidence,
            "evidence_ids": self.evidence_ids,
            "evidence_count": self.evidence_count,
            "unsupported_claims": self.unsupported_claims,
            "recommended_actions": self.recommended_actions,
            "generated_at_utc": _to_iso(self.generated_at_utc),
            "grounded": self.grounded,
            "intent": self.intent,
            "detail_mode": self.detail_mode,
            "evidence": self.evidence_items or [e for e in self.evidence_items],
            "telemetry": self.telemetry,
            "observed_facts": self.observed_facts,
            "inferences": self.inferences,
            "uncertainties": self.uncertainties,
            "recommendations": self.recommendations
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> SecurityExplanation:
        return cls(
            answer=d.get("answer", ""),
            confidence=d.get("confidence", "MEDIUM"),
            evidence_ids=d.get("evidence_ids", []),
            evidence_count=int(d.get("evidence_count", 0)),
            unsupported_claims=d.get("unsupported_claims", []),
            recommended_actions=d.get("recommended_actions", []),
            generated_at_utc=_parse_iso(d.get("generated_at_utc")) or datetime.now(timezone.utc),
            grounded=bool(d.get("grounded", True)),
            intent=d.get("intent", "SECURITY_SUMMARY"),
            detail_mode=d.get("detail_mode", DetailMode.STANDARD),
            evidence_items=d.get("evidence", []),
            telemetry=d.get("telemetry", {}),
            observed_facts=d.get("observed_facts", []),
            inferences=d.get("inferences", []),
            uncertainties=d.get("uncertainties", []),
            recommendations=d.get("recommendations", [])
        )
