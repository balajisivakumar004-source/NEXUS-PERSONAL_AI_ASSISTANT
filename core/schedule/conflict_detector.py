"""
NEXUS Calendar Conflict Detector
Detects overlapping events using interval intersection:
(new_start < existing_end) and (new_end > existing_start)
All comparisons are normalized in UTC before evaluation.
"""

from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from .models import ScheduleItem, ItemType, ItemStatus, format_12hr


@dataclass
class ConflictResult:
    has_conflict: bool
    conflicting_items: List[ScheduleItem]
    warning_message: Optional[str] = None


class ConflictDetector:
    """
    Checks for scheduling collisions between proposed events and existing calendar entries.
    """

    @staticmethod
    def check_conflict(
        new_start_utc: datetime,
        new_end_utc: Optional[datetime],
        existing_items: List[ScheduleItem],
        ignore_item_id: Optional[str] = None,
        default_duration_minutes: int = 30
    ) -> ConflictResult:
        """
        Evaluates interval overlap against active events.
        """
        # Ensure UTC timezone
        if new_start_utc.tzinfo is None:
            new_start_utc = new_start_utc.replace(tzinfo=timezone.utc)
        else:
            new_start_utc = new_start_utc.astimezone(timezone.utc)

        if new_end_utc is None:
            new_end_utc = new_start_utc + timedelta(minutes=max(15, default_duration_minutes))
        elif new_end_utc.tzinfo is None:
            new_end_utc = new_end_utc.replace(tzinfo=timezone.utc)
        else:
            new_end_utc = new_end_utc.astimezone(timezone.utc)

        if new_end_utc <= new_start_utc:
            new_end_utc = new_start_utc + timedelta(minutes=15)

        conflicts: List[ScheduleItem] = []

        for item in existing_items:
            # Only active items can cause conflicts
            if item.status != ItemStatus.ACTIVE.value:
                continue
            if ignore_item_id and item.id == ignore_item_id:
                continue
            # Events and meetings are the primary source of conflict
            if item.item_type not in (ItemType.EVENT.value, ItemType.REMINDER.value):
                continue

            ex_start = item.start_at_utc
            if not ex_start:
                continue

            if ex_start.tzinfo is None:
                ex_start = ex_start.replace(tzinfo=timezone.utc)
            else:
                ex_start = ex_start.astimezone(timezone.utc)

            ex_end = item.end_at_utc
            if not ex_end:
                ex_duration = max(15, item.duration_minutes or 30)
                ex_end = ex_start + timedelta(minutes=ex_duration)
            elif ex_end.tzinfo is None:
                ex_end = ex_end.replace(tzinfo=timezone.utc)
            else:
                ex_end = ex_end.astimezone(timezone.utc)

            # Standard overlap interval test:
            # new_start < existing_end and new_end > existing_start
            if new_start_utc < ex_end and new_end_utc > ex_start:
                conflicts.append(item)

        if not conflicts:
            return ConflictResult(has_conflict=False, conflicting_items=[], warning_message=None)

        # Build clear warning message
        first = conflicts[0]
        local_first_start = first.to_local_datetime(first.start_at_utc)
        local_first_end = first.to_local_datetime(first.end_at_utc) if first.end_at_utc else None

        if local_first_start:
            time_str = format_12hr(local_first_start)
            if local_first_end:
                time_str = f"{time_str}–{format_12hr(local_first_end)}"
            warning = f"You already have '{first.title}' from {time_str}."
        else:
            warning = f"You already have '{first.title}' scheduled at an overlapping time."

        if len(conflicts) > 1:
            warning += f" (Total {len(conflicts)} conflicting events)"

        return ConflictResult(
            has_conflict=True,
            conflicting_items=conflicts,
            warning_message=warning
        )
