"""
NEXUS Schedule Models
Canonical data models for Tasks, Reminders, Events, and Deadlines.
"""

from __future__ import annotations
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import zoneinfo


class ItemType(str, Enum):
    REMINDER = "REMINDER"
    TASK = "TASK"
    EVENT = "EVENT"
    DEADLINE = "DEADLINE"

    @classmethod
    def from_str(cls, val: str) -> "ItemType":
        u = (val or "").strip().upper()
        if u in ("REMINDER", "REMINDERS"):
            return cls.REMINDER
        if u in ("TASK", "TASKS", "TODO"):
            return cls.TASK
        if u in ("EVENT", "EVENTS", "MEETING", "APPOINTMENT"):
            return cls.EVENT
        if u in ("DEADLINE", "DEADLINES", "DUE"):
            return cls.DEADLINE
        return cls.REMINDER


class ItemStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    OVERDUE = "overdue"
    MISSED = "missed"


class ItemPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"

    @classmethod
    def from_str(cls, val: Optional[str]) -> str:
        if not val:
            return cls.NORMAL.value
        v = val.strip().lower()
        if v in ("urgent", "critical", "p0", "asap"):
            return cls.URGENT.value
        if v in ("high", "important", "p1"):
            return cls.HIGH.value
        if v in ("low", "minor", "p3"):
            return cls.LOW.value
        return cls.NORMAL.value


class TimePrecision(str, Enum):
    MINUTE = "minute"
    DATE_ONLY = "date_only"
    APPROXIMATE = "approximate"


def _format_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def format_12hr(dt: datetime, include_seconds: bool = False) -> str:
    """Format datetime into 12-hour AM/PM string, e.g. '8:00 PM'."""
    h = dt.hour
    m = dt.minute
    s = dt.second
    ampm = "PM" if h >= 12 else "AM"
    dh = 12 if h % 12 == 0 else h % 12
    if include_seconds:
        return f"{dh}:{m:02d}:{s:02d} {ampm}"
    return f"{dh}:{m:02d} {ampm}"


@dataclass
class ScheduleItem:
    id: str = field(default_factory=lambda: f"item_{uuid.uuid4().hex[:12]}")
    item_type: str = ItemType.REMINDER.value
    title: str = ""
    description: str = ""

    start_at_utc: Optional[datetime] = None
    due_at_utc: Optional[datetime] = None
    end_at_utc: Optional[datetime] = None

    timezone: str = "Asia/Kolkata"
    recurrence_rule: Optional[str] = None

    status: str = ItemStatus.ACTIVE.value
    priority: str = ItemPriority.NORMAL.value
    time_precision: str = TimePrecision.MINUTE.value

    location: str = ""
    participants: List[str] = field(default_factory=list)
    duration_minutes: int = 0

    notification_sent: bool = False
    notification_sent_at: Optional[datetime] = None
    notification_delivered: bool = False

    completed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None

    source: str = "nlp"
    metadata: Dict[str, Any] = field(default_factory=dict)
    idempotency_key: Optional[str] = None

    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def get_effective_time_utc(self) -> Optional[datetime]:
        """Return the primary operational timestamp (start_at or due_at)."""
        if self.start_at_utc:
            return self.start_at_utc
        if self.due_at_utc:
            return self.due_at_utc
        return None

    def to_local_datetime(self, dt_utc: Optional[datetime], tz_name: Optional[str] = None) -> Optional[datetime]:
        if dt_utc is None:
            return None
        target_tz = tz_name or self.timezone or "Asia/Kolkata"
        try:
            tz = zoneinfo.ZoneInfo(target_tz)
        except Exception:
            tz = timezone.utc
        return dt_utc.astimezone(tz)

    def display_time(self, tz_name: Optional[str] = None) -> str:
        """Formatted human-readable string in user's local timezone."""
        target_dt = self.get_effective_time_utc()
        if not target_dt:
            return "No time set"
        local_dt = self.to_local_datetime(target_dt, tz_name)
        if not local_dt:
            return "No time set"

        date_str = local_dt.strftime("%b %d, %Y")
        time_str = format_12hr(local_dt)

        if self.time_precision == TimePrecision.DATE_ONLY.value:
            return f"{date_str} (All Day)"
        
        if self.item_type == ItemType.EVENT.value and self.end_at_utc:
            local_end = self.to_local_datetime(self.end_at_utc, tz_name)
            if local_end and local_end.date() == local_dt.date():
                return f"{date_str} · {time_str} – {format_12hr(local_end)}"

        return f"{date_str} · {time_str}"

    def to_dict(self) -> Dict[str, Any]:
        """Canonical dictionary representation."""
        effective_utc = self.get_effective_time_utc()
        local_dt = self.to_local_datetime(effective_utc) if effective_utc else None
        
        return {
            "id": self.id,
            "type": self.item_type,
            "item_type": self.item_type,
            "title": self.title,
            "description": self.description,
            "start_at_utc": _format_iso_utc(self.start_at_utc),
            "due_at_utc": _format_iso_utc(self.due_at_utc),
            "end_at_utc": _format_iso_utc(self.end_at_utc),
            "timezone": self.timezone,
            "display_time": self.display_time(),
            "local_date": local_dt.strftime("%Y-%m-%d") if local_dt else None,
            "local_time": local_dt.strftime("%H:%M:%S") if local_dt else None,
            "local_time_12h": format_12hr(local_dt) if local_dt else None,
            "recurrence_rule": self.recurrence_rule,
            "recurrence": self.recurrence_rule,
            "status": self.status,
            "priority": self.priority,
            "time_precision": self.time_precision,
            "location": self.location,
            "participants": self.participants,
            "duration_minutes": self.duration_minutes,
            "notification_sent": self.notification_sent,
            "notification_sent_at": _format_iso_utc(self.notification_sent_at),
            "notification_delivered": self.notification_delivered,
            "completed_at": _format_iso_utc(self.completed_at),
            "cancelled_at": _format_iso_utc(self.cancelled_at),
            "source": self.source,
            "metadata": self.metadata,
            "idempotency_key": self.idempotency_key,
            "created_at": _format_iso_utc(self.created_at),
            "updated_at": _format_iso_utc(self.updated_at),
        }

    def to_legacy_dict(self) -> Dict[str, Any]:
        """
        Backwards-compatible dict matching the legacy Flutter / pc_bridge format:
        { 'schedule_id', 'id', 'title', 'date', 'time', 'recurrence', 'status', 'next_trigger_at', ... }
        """
        effective_utc = self.get_effective_time_utc()
        local_dt = self.to_local_datetime(effective_utc) if effective_utc else None
        
        date_str = local_dt.strftime("%Y-%m-%d") if local_dt else ""
        time_str = local_dt.strftime("%H:%M:%S") if local_dt else ""
        next_trigger = local_dt.isoformat() if local_dt else ""

        rec_str = self.recurrence_rule or "none"
        if rec_str.startswith("FREQ="):
            if "FREQ=DAILY" in rec_str:
                rec_str = "daily"
            elif "BYDAY=MO" in rec_str and "WE" not in rec_str:
                rec_str = "monday"
            elif "BYDAY=TU" in rec_str:
                rec_str = "tuesday"
            elif "BYDAY=WE" in rec_str:
                rec_str = "wednesday"
            elif "BYDAY=TH" in rec_str:
                rec_str = "thursday"
            elif "BYDAY=FR" in rec_str:
                rec_str = "friday"
            elif "BYDAY=SA" in rec_str:
                rec_str = "saturday"
            elif "BYDAY=SU" in rec_str:
                rec_str = "sunday"

        return {
            "schedule_id": self.id,
            "id": self.id,
            "user_id": "authenticated_user",
            "created_by_device": self.source,
            "title": self.title,
            "message": self.title,
            "date": date_str,
            "time": time_str,
            "timezone": self.timezone,
            "recurrence": rec_str,
            "recurrence_rule": self.recurrence_rule,
            "status": "pending" if self.status == ItemStatus.ACTIVE.value else self.status,
            "priority": self.priority,
            "type": self.item_type,
            "created_at": _format_iso_utc(self.created_at),
            "updated_at": _format_iso_utc(self.updated_at),
            "next_trigger_at": next_trigger,
            "display_time": self.display_time(),
            "pending_phone_notification": False
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScheduleItem":
        """Deserialize from dictionary."""
        item_id = data.get("id") or data.get("schedule_id") or f"item_{uuid.uuid4().hex[:12]}"
        item_type = ItemType.from_str(data.get("type") or data.get("item_type") or "REMINDER").value
        
        start_at = _parse_iso_utc(data.get("start_at_utc") or data.get("start_at") or data.get("start"))
        due_at = _parse_iso_utc(data.get("due_at_utc") or data.get("due_at") or data.get("dueDate"))
        end_at = _parse_iso_utc(data.get("end_at_utc") or data.get("end_at") or data.get("end"))

        tz = data.get("timezone") or "Asia/Kolkata"

        # If dates are in naive or date+time string format from legacy client
        if not start_at and data.get("date") and data.get("time"):
            try:
                dt_str = f"{data['date']} {data['time']}"
                local_dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                local_tz = zoneinfo.ZoneInfo(tz)
                start_at = local_dt.replace(tzinfo=local_tz).astimezone(timezone.utc)
            except Exception:
                pass

        status_val = data.get("status", ItemStatus.ACTIVE.value)
        if status_val == "pending":
            status_val = ItemStatus.ACTIVE.value

        participants = data.get("participants", [])
        if isinstance(participants, str):
            try:
                participants = json.loads(participants)
            except Exception:
                participants = [p.strip() for p in participants.split(",") if p.strip()]

        metadata = data.get("metadata", {})
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except Exception:
                metadata = {}

        return cls(
            id=item_id,
            item_type=item_type,
            title=(data.get("title") or data.get("message") or "").strip(),
            description=(data.get("description") or "").strip(),
            start_at_utc=start_at,
            due_at_utc=due_at,
            end_at_utc=end_at,
            timezone=tz,
            recurrence_rule=data.get("recurrence_rule") or data.get("recurrence"),
            status=status_val,
            priority=ItemPriority.from_str(data.get("priority")),
            time_precision=data.get("time_precision", TimePrecision.MINUTE.value),
            location=data.get("location", ""),
            participants=participants,
            duration_minutes=int(data.get("duration_minutes") or data.get("duration") or 0),
            notification_sent=bool(data.get("notification_sent", False)),
            notification_sent_at=_parse_iso_utc(data.get("notification_sent_at")),
            notification_delivered=bool(data.get("notification_delivered", False)),
            completed_at=_parse_iso_utc(data.get("completed_at")),
            cancelled_at=_parse_iso_utc(data.get("cancelled_at")),
            source=data.get("source", "nlp"),
            metadata=metadata,
            idempotency_key=data.get("idempotency_key"),
            created_at=_parse_iso_utc(data.get("created_at")) or datetime.now(timezone.utc),
            updated_at=_parse_iso_utc(data.get("updated_at")) or datetime.now(timezone.utc)
        )
