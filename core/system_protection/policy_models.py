"""
NEXUS Shield Phase 4: Policy-Controlled Defensive Protection Data Models.

Defines:
- SecurityPolicy
- DefensiveActionRequest
- ActionAuditEntry
- TrustedItem
- DefensiveActionType, ActionAuthorizationLevel, ActionStatus, TrustScope, USBTrustLevel enums
"""

from __future__ import annotations
import hashlib
import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class DefensiveActionType:
    """Strict allowlist of permitted Phase 4 defensive actions."""
    REQUEST_DEFENDER_QUICK_SCAN = "REQUEST_DEFENDER_QUICK_SCAN"
    REQUEST_DEFENDER_CUSTOM_SCAN = "REQUEST_DEFENDER_CUSTOM_SCAN"
    REQUEST_DEFENDER_REMEDIATION = "REQUEST_DEFENDER_REMEDIATION"
    LOCK_WORKSTATION_FOR_SECURITY_POLICY = "LOCK_WORKSTATION_FOR_SECURITY_POLICY"
    MARK_DEVICE_UNTRUSTED = "MARK_DEVICE_UNTRUSTED"
    ACKNOWLEDGE_THREAT = "ACKNOWLEDGE_THREAT"
    SUPPRESS_FALSE_POSITIVE = "SUPPRESS_FALSE_POSITIVE"

    ALL = {
        REQUEST_DEFENDER_QUICK_SCAN,
        REQUEST_DEFENDER_CUSTOM_SCAN,
        REQUEST_DEFENDER_REMEDIATION,
        LOCK_WORKSTATION_FOR_SECURITY_POLICY,
        MARK_DEVICE_UNTRUSTED,
        ACKNOWLEDGE_THREAT,
        SUPPRESS_FALSE_POSITIVE,
    }


class ActionAuthorizationLevel:
    """Approval modes required for actions."""
    OBSERVE_ONLY = "OBSERVE_ONLY"
    USER_APPROVAL_REQUIRED = "USER_APPROVAL_REQUIRED"
    PREAPPROVED_SECURITY_POLICY = "PREAPPROVED_SECURITY_POLICY"

    ALL = {OBSERVE_ONLY, USER_APPROVAL_REQUIRED, PREAPPROVED_SECURITY_POLICY}


class ActionStatus:
    """Lifecycle statuses for defensive action requests."""
    PROPOSED = "PROPOSED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    PENDING = "PENDING"  # Backward-compatible alias for PROPOSED / AWAITING_APPROVAL
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    REJECTED = "REJECTED"  # Backward-compatible alias for DENIED
    EXECUTING = "EXECUTING"
    SUCCEEDED = "SUCCEEDED"
    DRY_RUN_COMPLETED = "DRY_RUN_COMPLETED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"

    ALL = {
        PROPOSED, AWAITING_APPROVAL, PENDING, APPROVED,
        DENIED, REJECTED, EXECUTING, SUCCEEDED,
        DRY_RUN_COMPLETED, FAILED, EXPIRED, CANCELLED
    }

    TERMINAL = {
        DENIED, REJECTED, SUCCEEDED, DRY_RUN_COMPLETED, FAILED, EXPIRED, CANCELLED
    }


# Permitted state transitions in the defensive action state machine
VALID_TRANSITIONS: Dict[str, Set[str]] = {
    ActionStatus.PROPOSED: {
        ActionStatus.AWAITING_APPROVAL,
        ActionStatus.PENDING,
        ActionStatus.APPROVED,
        ActionStatus.DENIED,
        ActionStatus.REJECTED,
        ActionStatus.EXPIRED,
        ActionStatus.CANCELLED,
    },
    ActionStatus.PENDING: {
        ActionStatus.AWAITING_APPROVAL,
        ActionStatus.APPROVED,
        ActionStatus.DENIED,
        ActionStatus.REJECTED,
        ActionStatus.EXPIRED,
        ActionStatus.CANCELLED,
    },
    ActionStatus.AWAITING_APPROVAL: {
        ActionStatus.APPROVED,
        ActionStatus.DENIED,
        ActionStatus.REJECTED,
        ActionStatus.EXPIRED,
        ActionStatus.CANCELLED,
    },
    ActionStatus.APPROVED: {
        ActionStatus.EXECUTING,
        ActionStatus.CANCELLED,
        ActionStatus.FAILED,
    },
    ActionStatus.EXECUTING: {
        ActionStatus.DRY_RUN_COMPLETED,
        ActionStatus.SUCCEEDED,
        ActionStatus.FAILED,
    },
    # Terminal states have no forward transitions
    ActionStatus.DENIED: set(),
    ActionStatus.REJECTED: set(),
    ActionStatus.DRY_RUN_COMPLETED: set(),
    ActionStatus.SUCCEEDED: set(),
    ActionStatus.FAILED: set(),
    ActionStatus.EXPIRED: set(),
    ActionStatus.CANCELLED: set(),
}


def is_valid_transition(from_status: str, to_status: str) -> bool:
    """Validates whether a status transition is permitted in the lifecycle state machine."""
    if from_status == to_status:
        return True
    allowed = VALID_TRANSITIONS.get(from_status, set())
    return to_status in allowed


class TrustScope:
    """Scope of user trust or false-positive suppression."""
    ONCE = "ONCE"
    UNTIL_FILE_CHANGES = "UNTIL_FILE_CHANGES"
    ALWAYS_FOR_THIS_SIGNED_PUBLISHER = "ALWAYS_FOR_THIS_SIGNED_PUBLISHER"

    ALL = {ONCE, UNTIL_FILE_CHANGES, ALWAYS_FOR_THIS_SIGNED_PUBLISHER}


class USBTrustLevel:
    """USB device classification metadata."""
    TRUSTED = "TRUSTED"
    UNTRUSTED = "UNTRUSTED"
    UNKNOWN = "UNKNOWN"

    ALL = {TRUSTED, UNTRUSTED, UNKNOWN}


def _iso_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(dt: Optional[Union[datetime, str]]) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _from_iso(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str):
        try:
            cleaned = val.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(cleaned)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return _iso_now()


@dataclass
class SecurityPolicy:
    """Canonical Security Policy model for NEXUS Shield Phase 4."""
    id: str
    name: str
    enabled: bool

    trigger_type: str
    minimum_level: str
    minimum_confidence: str

    required_signals: List[str]
    allowed_action: str

    approval_mode: str

    cooldown_seconds: int
    max_actions_per_hour: int

    created_at_utc: datetime
    updated_at_utc: datetime

    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "trigger_type": self.trigger_type,
            "minimum_level": self.minimum_level,
            "minimum_confidence": self.minimum_confidence,
            "required_signals": list(self.required_signals),
            "allowed_action": self.allowed_action,
            "approval_mode": self.approval_mode,
            "cooldown_seconds": self.cooldown_seconds,
            "max_actions_per_hour": self.max_actions_per_hour,
            "created_at_utc": _to_iso(self.created_at_utc),
            "updated_at_utc": _to_iso(self.updated_at_utc),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SecurityPolicy:
        return cls(
            id=data.get("id") or f"policy_{uuid.uuid4().hex[:12]}",
            name=data.get("name") or "Unnamed Security Policy",
            enabled=bool(data.get("enabled", False)),
            trigger_type=data.get("trigger_type") or "threat_assessment",
            minimum_level=data.get("minimum_level") or "HIGH",
            minimum_confidence=data.get("minimum_confidence") or "MEDIUM",
            required_signals=list(data.get("required_signals") or []),
            allowed_action=data.get("allowed_action") or DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            approval_mode=data.get("approval_mode") or ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            cooldown_seconds=int(data.get("cooldown_seconds", 300)),
            max_actions_per_hour=int(data.get("max_actions_per_hour", 6)),
            created_at_utc=_from_iso(data.get("created_at_utc")),
            updated_at_utc=_from_iso(data.get("updated_at_utc")),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class DefensiveActionRequest:
    """Canonical Defensive Action Request model for NEXUS Shield Phase 4."""
    id: str

    assessment_id: str
    policy_id: Optional[str]

    action_type: str
    target_type: str
    target_id: Optional[str]

    requested_at_utc: datetime

    status: str

    requires_approval: bool
    approved_at_utc: Optional[datetime] = None

    executed_at_utc: Optional[datetime] = None

    result: Dict[str, Any] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)

    error: Optional[str] = None

    # Idempotency and audit helpers
    action_key: Optional[str] = None
    target_hash: Optional[str] = None
    target_path: Optional[str] = None
    expires_at_utc: Optional[datetime] = None
    challenge_id: Optional[str] = None
    action_mode: str = "dry_run"
    evidence_hash: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "assessment_id": self.assessment_id,
            "policy_id": self.policy_id,
            "action_type": self.action_type,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "requested_at_utc": _to_iso(self.requested_at_utc),
            "status": self.status,
            "requires_approval": self.requires_approval,
            "approved_at_utc": _to_iso(self.approved_at_utc),
            "executed_at_utc": _to_iso(self.executed_at_utc),
            "expires_at_utc": _to_iso(self.expires_at_utc),
            "result": dict(self.result),
            "evidence": dict(self.evidence),
            "error": self.error,
            "action_key": self.action_key,
            "target_hash": self.target_hash,
            "target_path": self.target_path,
            "challenge_id": self.challenge_id,
            "action_mode": self.action_mode,
            "evidence_hash": self.evidence_hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> DefensiveActionRequest:
        return cls(
            id=data.get("id") or f"action_{uuid.uuid4().hex[:12]}",
            assessment_id=data.get("assessment_id") or "",
            policy_id=data.get("policy_id"),
            action_type=data.get("action_type") or DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type=data.get("target_type") or "system",
            target_id=data.get("target_id"),
            requested_at_utc=_from_iso(data.get("requested_at_utc")),
            status=data.get("status") or ActionStatus.PENDING,
            requires_approval=bool(data.get("requires_approval", True)),
            approved_at_utc=_from_iso(data.get("approved_at_utc")) if data.get("approved_at_utc") else None,
            executed_at_utc=_from_iso(data.get("executed_at_utc")) if data.get("executed_at_utc") else None,
            expires_at_utc=_from_iso(data.get("expires_at_utc")) if data.get("expires_at_utc") else None,
            result=dict(data.get("result") or {}),
            evidence=dict(data.get("evidence") or {}),
            error=data.get("error"),
            action_key=data.get("action_key"),
            target_hash=data.get("target_hash"),
            target_path=data.get("target_path"),
            challenge_id=data.get("challenge_id"),
            action_mode=data.get("action_mode") or "dry_run",
            evidence_hash=data.get("evidence_hash"),
        )


@dataclass
class ChallengeToken:
    """Cryptographic challenge token for human-in-the-loop owner action approval."""
    challenge_id: str
    action_id: str
    token_hash: str
    action_type: str
    session_id: str
    owner_username: str
    created_at_utc: datetime
    expires_at_utc: datetime
    target_id: Optional[str] = None
    policy_id: Optional[str] = None
    evidence_hash: str = ""
    consumed_at_utc: Optional[datetime] = None
    attempts: int = 0
    revoked: bool = False

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        check_now = now or _iso_now()
        return check_now > self.expires_at_utc

    def is_valid(self, now: Optional[datetime] = None) -> bool:
        return (not self.revoked) and (self.consumed_at_utc is None) and (not self.is_expired(now)) and (self.attempts <= 3)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "action_id": self.action_id,
            "token_hash": self.token_hash,
            "action_type": self.action_type,
            "target_id": self.target_id,
            "policy_id": self.policy_id,
            "evidence_hash": self.evidence_hash,
            "session_id": self.session_id,
            "owner_username": self.owner_username,
            "created_at_utc": _to_iso(self.created_at_utc),
            "expires_at_utc": _to_iso(self.expires_at_utc),
            "consumed_at_utc": _to_iso(self.consumed_at_utc),
            "attempts": self.attempts,
            "revoked": self.revoked,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ChallengeToken:
        return cls(
            challenge_id=data.get("challenge_id") or f"chal_{uuid.uuid4().hex[:12]}",
            action_id=data.get("action_id") or "",
            token_hash=data.get("token_hash") or "",
            action_type=data.get("action_type") or "",
            target_id=data.get("target_id"),
            policy_id=data.get("policy_id"),
            evidence_hash=data.get("evidence_hash") or "",
            session_id=data.get("session_id") or "",
            owner_username=data.get("owner_username") or "",
            created_at_utc=_from_iso(data.get("created_at_utc")),
            expires_at_utc=_from_iso(data.get("expires_at_utc")),
            consumed_at_utc=_from_iso(data.get("consumed_at_utc")) if data.get("consumed_at_utc") else None,
            attempts=int(data.get("attempts", 0)),
            revoked=bool(data.get("revoked", False)),
        )


@dataclass
class ActionAuditEntry:
    """Immutable audit record for every action evaluation, approval, and execution."""
    id: str
    action_id: str
    timestamp_utc: datetime
    actor: str  # "nexus_policy_engine", "user_approval", "action_executor"
    action_type: str
    target_fingerprint: str
    policy_id: Optional[str]
    approval_mode: str
    status: str
    provider: str
    duration_ms: float
    result: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    previous_hash: str = "GENESIS"
    entry_hash: Optional[str] = None

    def compute_canonical_payload(self) -> str:
        """Deterministic canonical JSON serialization for hash chaining."""
        payload = {
            "action_id": self.action_id,
            "action_type": self.action_type,
            "actor": self.actor,
            "approval_mode": self.approval_mode,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "id": self.id,
            "policy_id": self.policy_id,
            "provider": self.provider,
            "result": self.result,
            "status": self.status,
            "target_fingerprint": self.target_fingerprint,
            "timestamp_utc": _to_iso(self.timestamp_utc)
        }
        return json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)

    def calculate_entry_hash(self, prev_hash: Optional[str] = None) -> str:
        """Computes SHA-256(previous_hash + canonical_json(payload))."""
        p_hash = prev_hash if prev_hash is not None else (self.previous_hash or "GENESIS")
        raw = f"{p_hash}{self.compute_canonical_payload()}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "action_id": self.action_id,
            "timestamp_utc": _to_iso(self.timestamp_utc),
            "actor": self.actor,
            "action_type": self.action_type,
            "target_fingerprint": self.target_fingerprint,
            "policy_id": self.policy_id,
            "approval_mode": self.approval_mode,
            "status": self.status,
            "provider": self.provider,
            "duration_ms": self.duration_ms,
            "result": dict(self.result),
            "error": self.error,
            "previous_hash": self.previous_hash,
            "entry_hash": self.entry_hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ActionAuditEntry:
        return cls(
            id=data.get("id") or f"audit_{uuid.uuid4().hex[:12]}",
            action_id=data.get("action_id") or "",
            timestamp_utc=_from_iso(data.get("timestamp_utc")),
            actor=data.get("actor") or "system",
            action_type=data.get("action_type") or "",
            target_fingerprint=data.get("target_fingerprint") or "",
            policy_id=data.get("policy_id"),
            approval_mode=data.get("approval_mode") or ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=data.get("status") or "",
            provider=data.get("provider") or "none",
            duration_ms=float(data.get("duration_ms", 0.0)),
            result=dict(data.get("result") or {}),
            error=data.get("error"),
            previous_hash=data.get("previous_hash") or "GENESIS",
            entry_hash=data.get("entry_hash"),
        )


@dataclass
class TrustedItem:
    """Item marked trusted or suppressed by the user."""
    id: str
    item_type: str  # "file_hash", "publisher", "usb_device", "path"
    identifier: str  # SHA-256 hash, publisher name, or device ID
    scope: str  # TrustScope enum
    label: str
    created_at_utc: datetime
    expires_at_utc: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "item_type": self.item_type,
            "identifier": self.identifier,
            "scope": self.scope,
            "label": self.label,
            "created_at_utc": _to_iso(self.created_at_utc),
            "expires_at_utc": _to_iso(self.expires_at_utc),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TrustedItem:
        return cls(
            id=data.get("id") or f"trust_{uuid.uuid4().hex[:12]}",
            item_type=data.get("item_type") or "file_hash",
            identifier=data.get("identifier") or "",
            scope=data.get("scope") or TrustScope.UNTIL_FILE_CHANGES,
            label=data.get("label") or "Trusted Item",
            created_at_utc=_from_iso(data.get("created_at_utc")),
            expires_at_utc=_from_iso(data.get("expires_at_utc")) if data.get("expires_at_utc") else None,
            metadata=dict(data.get("metadata") or {}),
        )
