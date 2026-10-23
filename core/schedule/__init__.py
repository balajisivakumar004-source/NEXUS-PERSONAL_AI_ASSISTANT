"""
NEXUS Schedule Package
Tasks, Reminders, Events, Deadlines, and Calendar Intelligence Engine.
"""

from .models import (
    ScheduleItem,
    ItemType,
    ItemStatus,
    ItemPriority,
    TimePrecision,
    format_12hr,
    _format_iso_utc,
    _parse_iso_utc,
)
from .db import ScheduleDatabase, DEFAULT_DB_PATH
from .datetime_parser import DateTimeParser, ParsedDateTime
from .recurrence import natural_to_rrule, compute_next_occurrence, parse_rrule_string
from .conflict_detector import ConflictDetector, ConflictResult
from .scheduler import SchedulerEngine
from .calendar_provider import CalendarProvider, LocalCalendarProvider, GoogleCalendarProvider
from .intent_classifier import ScheduleIntentClassifier, ScheduleIntent, ScheduleIntentResult
from .service import ScheduleService, schedule_service

__all__ = [
    "ScheduleItem",
    "ItemType",
    "ItemStatus",
    "ItemPriority",
    "TimePrecision",
    "format_12hr",
    "ScheduleDatabase",
    "DEFAULT_DB_PATH",
    "DateTimeParser",
    "ParsedDateTime",
    "natural_to_rrule",
    "compute_next_occurrence",
    "parse_rrule_string",
    "ConflictDetector",
    "ConflictResult",
    "SchedulerEngine",
    "CalendarProvider",
    "LocalCalendarProvider",
    "GoogleCalendarProvider",
    "ScheduleIntentClassifier",
    "ScheduleIntent",
    "ScheduleIntentResult",
    "ScheduleService",
    "schedule_service",
]
