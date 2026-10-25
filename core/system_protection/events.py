"""
NEXUS Shield Phase 2: Canonical Security Event Model & Supporting Types.

Defines:
- SecurityEvent (canonical schema required by Section 3)
- Event types and severity constants
- Supporting snapshot records: ProcessRecord, StartupRecord, UsbDeviceRecord, SessionRecord
- Deterministic fingerprinting, serialization, and path redaction
"""

import hashlib
import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .models import _redact_user_path, _format_iso_utc


class EventType:
    PROCESS_STARTED = "PROCESS_STARTED"
    PROCESS_STOPPED = "PROCESS_STOPPED"
    STARTUP_ADDED = "STARTUP_ADDED"
    STARTUP_REMOVED = "STARTUP_REMOVED"
    STARTUP_CHANGED = "STARTUP_CHANGED"
    USB_INSERTED = "USB_INSERTED"
    USB_REMOVED = "USB_REMOVED"
    LOGIN_SUCCESS = "LOGIN_SUCCESS"
    LOGIN_FAILURE = "LOGIN_FAILURE"
    LOGOFF = "LOGOFF"
    SESSION_LOCKED = "SESSION_LOCKED"
    SESSION_UNLOCKED = "SESSION_UNLOCKED"
    REPEATED_LOGIN_FAILURES = "REPEATED_LOGIN_FAILURES"
    TASK_ADDED = "TASK_ADDED"
    TASK_REMOVED = "TASK_REMOVED"
    TASK_CHANGED = "TASK_CHANGED"
    SERVICE_ADDED = "SERVICE_ADDED"
    SERVICE_REMOVED = "SERVICE_REMOVED"
    SERVICE_CHANGED = "SERVICE_CHANGED"
    TRUSTED_DEVICE_ENROLLED = "TRUSTED_DEVICE_ENROLLED"
    TRUSTED_DEVICE_REVOKED = "TRUSTED_DEVICE_REVOKED"
    DEFENDER_SCAN_REQUESTED = "DEFENDER_SCAN_REQUESTED"
    DEFENDER_SCAN_COMPLETED = "DEFENDER_SCAN_COMPLETED"
    SECURITY_LOCK_POLICY_TRIGGERED = "SECURITY_LOCK_POLICY_TRIGGERED"
    DEFENSIVE_ACTION_EXECUTED = "DEFENSIVE_ACTION_EXECUTED"

    ALL = {
        PROCESS_STARTED, PROCESS_STOPPED,
        STARTUP_ADDED, STARTUP_REMOVED, STARTUP_CHANGED,
        TASK_ADDED, TASK_REMOVED, TASK_CHANGED,
        SERVICE_ADDED, SERVICE_REMOVED, SERVICE_CHANGED,
        USB_INSERTED, USB_REMOVED,
        TRUSTED_DEVICE_ENROLLED, TRUSTED_DEVICE_REVOKED,
        LOGIN_SUCCESS, LOGIN_FAILURE, LOGOFF,
        SESSION_LOCKED, SESSION_UNLOCKED,
        REPEATED_LOGIN_FAILURES,
        DEFENDER_SCAN_REQUESTED, DEFENDER_SCAN_COMPLETED,
        SECURITY_LOCK_POLICY_TRIGGERED, DEFENSIVE_ACTION_EXECUTED
    }


class EventSeverity:
    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    ALL = {INFO, LOW, MEDIUM, HIGH}


@dataclass
class SecurityEvent:
    """Canonical security event model for NEXUS Shield Phase 2."""
    id: str
    event_type: str
    timestamp_utc: datetime
    source: str
    severity: str
    title: str
    description: str
    subject: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        event_type: str,
        title: str,
        description: str,
        source: str = "nexus_shield",
        severity: str = EventSeverity.INFO,
        subject: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        evidence: Optional[Dict[str, Any]] = None,
        timestamp_utc: Optional[datetime] = None,
        event_id: Optional[str] = None,
    ) -> "SecurityEvent":
        ts = timestamp_utc or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return cls(
            id=event_id or f"evt_{uuid.uuid4().hex[:12]}",
            event_type=event_type,
            timestamp_utc=ts,
            source=source,
            severity=severity,
            title=title,
            description=description,
            subject=subject,
            metadata=metadata or {},
            evidence=evidence or {},
        )

    def generate_fingerprint(self) -> str:
        """
        Generates deterministic fingerprint for event deduplication.
        Fingerprint combines: event_type + timestamp (rounded to 1s) + subject + stable source/evidence identifier.
        """
        ts_iso = self.timestamp_utc.strftime("%Y-%m-%dT%H:%M:%S")
        subj = self.subject or ""
        # Extract primary unique marker from evidence if present
        evidence_marker = (
            str(self.evidence.get("pid") or self.evidence.get("device_id") or self.evidence.get("record_id") or "")
        )
        raw = f"{self.event_type}:{ts_iso}:{subj}:{self.source}:{evidence_marker}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        """Serializes event to dictionary with sanitized paths and ISO-8601 timestamps."""
        # Sanitize metadata and evidence paths
        def _sanitize(val: Any) -> Any:
            if isinstance(val, str):
                return _redact_user_path(val)
            elif isinstance(val, list):
                return [_sanitize(x) for x in val]
            elif isinstance(val, dict):
                return {k: _sanitize(v) for k, v in val.items()}
            return val

        return {
            "id": self.id,
            "event_type": self.event_type,
            "timestamp_utc": _format_iso_utc(self.timestamp_utc),
            "source": self.source,
            "severity": self.severity,
            "title": self.title,
            "description": _redact_user_path(self.description),
            "subject": _redact_user_path(self.subject) if self.subject else None,
            "metadata": _sanitize(self.metadata),
            "evidence": _sanitize(self.evidence),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SecurityEvent":
        ts_str = data.get("timestamp_utc") or data.get("timestamp") or ""
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except Exception:
            ts = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        return cls(
            id=data.get("id") or f"evt_{uuid.uuid4().hex[:12]}",
            event_type=data.get("event_type", EventType.PROCESS_STARTED),
            timestamp_utc=ts,
            source=data.get("source", "nexus_shield"),
            severity=data.get("severity", EventSeverity.INFO),
            title=data.get("title", "Security Event"),
            description=data.get("description", ""),
            subject=data.get("subject"),
            metadata=data.get("metadata") or {},
            evidence=data.get("evidence") or {},
        )


@dataclass
class ProcessRecord:
    """Read-only view model for an active process."""
    pid: int
    name: str
    ppid: Optional[int] = None
    exe: Optional[str] = None
    cmdline: Optional[str] = None
    create_time: Optional[str] = None
    publisher: Optional[str] = "Unknown publisher"
    signed_status: str = "Unsigned process"
    hash_sha256: Optional[str] = None
    security_signals: List[str] = field(default_factory=list)
    create_time_raw: float = 0.0
    parent_create_time: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pid": self.pid,
            "name": self.name,
            "ppid": self.ppid,
            "exe": _redact_user_path(self.exe) if self.exe else None,
            "cmdline": _redact_user_path(self.cmdline) if self.cmdline else None,
            "create_time": self.create_time,
            "parent_create_time": self.parent_create_time,
            "publisher": self.publisher,
            "signed_status": self.signed_status,
            "hash_sha256": self.hash_sha256,
            "security_signals": self.security_signals,
        }


@dataclass
class StartupRecord:
    """Read-only view model for a startup entry."""
    name: str
    source_location: str
    command: str
    executable: Optional[str] = None
    publisher: Optional[str] = "Unknown publisher"
    status: str = "Baseline"
    first_seen: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "source_location": self.source_location,
            "command": _redact_user_path(self.command),
            "executable": _redact_user_path(self.executable) if self.executable else None,
            "publisher": self.publisher,
            "status": self.status,
            "first_seen": self.first_seen,
        }


@dataclass
class UsbDeviceRecord:
    """Read-only view model for a detected USB device."""
    device_id: str
    name: str
    pnp_class: str
    vendor_id: Optional[str] = None
    product_id: Optional[str] = None
    manufacturer: Optional[str] = None
    is_storage: bool = False
    trusted_status: str = "unknown"
    first_seen: str = ""
    last_seen: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "pnp_class": self.pnp_class,
            "vendor_id": self.vendor_id,
            "product_id": self.product_id,
            "manufacturer": self.manufacturer,
            "is_storage": self.is_storage,
            "trusted_status": self.trusted_status,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
        }


@dataclass
class SessionRecord:
    """Read-only view model for a login/session event."""
    timestamp: str
    account: str
    event_type: str
    logon_type: str
    origin: str
    session_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "account": _redact_user_path(self.account),
            "event_type": self.event_type,
            "logon_type": self.logon_type,
            "origin": self.origin,
            "session_id": self.session_id,
        }


@dataclass
class TaskRecord:
    """Read-only view model for a scheduled task entry."""
    name: str
    path: str
    state: str = "Unknown"
    enabled: bool = True
    action_type: str = "Execute"
    action_path: Optional[str] = None
    triggers: str = "N/A"
    principal: str = "SYSTEM"
    last_run_time: Optional[str] = None
    next_run_time: Optional[str] = None
    status: str = "Baseline"
    first_seen: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "state": self.state,
            "enabled": self.enabled,
            "action_type": self.action_type,
            "action_path": _redact_user_path(self.action_path) if self.action_path else None,
            "triggers": self.triggers,
            "principal": _redact_user_path(self.principal),
            "last_run_time": self.last_run_time,
            "next_run_time": self.next_run_time,
            "status": self.status,
            "first_seen": self.first_seen,
        }


@dataclass
class ServiceRecord:
    """Read-only view model for a Windows service entry."""
    name: str
    display_name: str
    status: str = "Stopped"
    start_type: str = "Manual"
    binpath: Optional[str] = None
    service_type: Optional[str] = None
    account: Optional[str] = None
    publisher: Optional[str] = "Unknown publisher"
    status_detail: str = "Baseline"
    first_seen: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "status": self.status,
            "start_type": self.start_type,
            "binpath": _redact_user_path(self.binpath) if self.binpath else None,
            "service_type": self.service_type,
            "account": _redact_user_path(self.account) if self.account else None,
            "publisher": self.publisher,
            "status_detail": self.status_detail,
            "first_seen": self.first_seen,
        }


@dataclass
class TrustedDeviceRecord:
    """Read-only view model for an enrolled or recognized USB device."""
    device_id: str
    name: str
    vendor_id: Optional[str] = None
    product_id: Optional[str] = None
    trust_level: str = "UNKNOWN"
    enrolled_at: Optional[str] = None
    enrolled_by: Optional[str] = None
    label: Optional[str] = None
    notes: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "vendor_id": self.vendor_id,
            "product_id": self.product_id,
            "trust_level": self.trust_level,
            "enrolled_at": self.enrolled_at,
            "enrolled_by": self.enrolled_by,
            "label": self.label,
            "notes": self.notes,
        }
