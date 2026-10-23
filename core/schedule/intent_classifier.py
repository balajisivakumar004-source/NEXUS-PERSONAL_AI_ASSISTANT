"""
NEXUS Schedule Intent Classifier & Entity Extractor
Deterministic rule-based intent parsing and entity extraction for natural language
scheduling commands. Distinguishes REMINDER vs EVENT vs TASK vs DEADLINE,
handles rescheduling, cancellation, completion, agenda queries, and ambiguous matches.
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from .models import ItemType, ItemPriority
from .datetime_parser import DateTimeParser, ParsedDateTime
from .recurrence import natural_to_rrule


class ScheduleIntent(str, Enum):
    CREATE_REMINDER = "CREATE_REMINDER"
    CREATE_TASK = "CREATE_TASK"
    CREATE_EVENT = "CREATE_EVENT"
    CREATE_DEADLINE = "CREATE_DEADLINE"

    LIST_TASKS = "LIST_TASKS"
    LIST_EVENTS = "LIST_EVENTS"
    QUERY_AGENDA = "QUERY_AGENDA"
    QUERY_DEADLINES = "QUERY_DEADLINES"

    COMPLETE_TASK = "COMPLETE_TASK"
    CANCEL_ITEM = "CANCEL_ITEM"
    RESCHEDULE_ITEM = "RESCHEDULE_ITEM"
    EDIT_ITEM = "EDIT_ITEM"
    SNOOZE_ITEM = "SNOOZE_ITEM"

    UNKNOWN = "UNKNOWN"


@dataclass
class ScheduleIntentResult:
    intent: ScheduleIntent
    item_type: str                   # "REMINDER", "TASK", "EVENT", "DEADLINE"
    title: str = ""
    target_parsed_dt: Optional[ParsedDateTime] = None
    recurrence_rule: Optional[str] = None
    priority: str = ItemPriority.NORMAL.value
    participants: List[str] = field(default_factory=list)
    location: str = ""
    duration_minutes: int = 0
    search_query: str = ""           # Target title to cancel/edit/complete
    new_title: Optional[str] = None
    agenda_timeframe: str = "today"  # "today", "tomorrow", "week", "upcoming"
    snooze_minutes: int = 10
    raw_text: str = ""
    confidence: float = 1.0


def extract_participants(text: str) -> Tuple[List[str], str]:
    """Extracts participants like 'with Alex and Bob', 'with Dr. Smith', returns (participants, cleaned_text)."""
    m = re.search(r'\bwith\s+([A-Z][a-zA-Z0-9_\.\s]+?)(?=\s+(?:at|on|for|by|in|next|tomorrow|today|this|\.|$))', text)
    if m:
        raw_part = m.group(1).strip()
        cleaned_text = re.sub(re.escape(m.group(0)), "", text).strip()
        names = [n.strip() for n in re.split(r'\band\b|,', raw_part) if n.strip()]
        return names, cleaned_text
    return [], text


def extract_priority(text: str) -> Tuple[str, str]:
    """Extracts priority tags: urgent, high, low, normal."""
    lower = text.lower()
    cleaned = text
    if re.search(r'\b(urgent|criticial|asap)\b', lower):
        cleaned = re.sub(r'\b(urgent|critical|asap)\b', '', cleaned, flags=re.I)
        return ItemPriority.URGENT.value, cleaned.strip()
    if re.search(r'\b(high\s+priority|important)\b', lower):
        cleaned = re.sub(r'\b(high\s+priority|important)\b', '', cleaned, flags=re.I)
        return ItemPriority.HIGH.value, cleaned.strip()
    if re.search(r'\b(low\s+priority|minor)\b', lower):
        cleaned = re.sub(r'\b(low\s+priority|minor)\b', '', cleaned, flags=re.I)
        return ItemPriority.LOW.value, cleaned.strip()
    return ItemPriority.NORMAL.value, cleaned


def clean_search_query(target: str) -> str:
    if not target:
        return ""
    q = target.strip().rstrip('.?!')
    q = re.sub(r'^(?:my\s+|the\s+)?(?:reminder\s+(?:about|to)\s+|reminder\s+|meeting\s+|task\s+(?:about|to)\s+|task\s+|event\s+)', '', q, flags=re.I)
    q = re.sub(r'\s+(?:reminder|task|meeting|event|appointment)$', '', q, flags=re.I)
    q = re.sub(r'^(?:about|for|to)\s+', '', q, flags=re.I)
    return q.strip()


class ScheduleIntentClassifier:
    """
    Deterministic rule-based intent classifier for schedule operations.
    """

    @classmethod
    def classify(
        cls,
        text: str,
        user_timezone: str = "Asia/Kolkata",
        reference_dt: Optional[datetime] = None
    ) -> ScheduleIntentResult:
        raw = text.strip()
        lower = raw.lower()

        priority, cleaned_text = extract_priority(raw)
        participants, cleaned_text = extract_participants(cleaned_text)

        # -------------------------------------------------------------
        # 1. AGENDA & QUERY INTENTS
        # -------------------------------------------------------------
        # "What do I have today?", "What is scheduled tomorrow?", "Show my tasks this week", "What deadlines are coming up?"
        if any(p in lower for p in [
            "what do i have", "what is on my schedule", "show my schedule",
            "what's on my calendar", "whats on my calendar", "what is on my calendar",
            "show agenda", "my agenda", "daily agenda", "agenda today", "agenda tomorrow"
        ]):
            timeframe = "today"
            if "tomorrow" in lower:
                timeframe = "tomorrow"
            elif "week" in lower or "this week" in lower:
                timeframe = "week"
            elif "upcoming" in lower or "next" in lower:
                timeframe = "upcoming"

            return ScheduleIntentResult(
                intent=ScheduleIntent.QUERY_AGENDA,
                item_type=ItemType.EVENT.value,
                agenda_timeframe=timeframe,
                raw_text=raw
            )

        if any(p in lower for p in ["what deadlines", "upcoming deadlines", "deadlines coming up", "show deadlines"]):
            return ScheduleIntentResult(
                intent=ScheduleIntent.QUERY_DEADLINES,
                item_type=ItemType.DEADLINE.value,
                raw_text=raw
            )

        if re.search(r'\b(?:show|list|get|view)\s+(?:all\s+)?(?:my\s+)?tasks\b', lower):
            timeframe = "all"
            if "today" in lower:
                timeframe = "today"
            elif "week" in lower:
                timeframe = "week"
            elif "overdue" in lower:
                timeframe = "overdue"
            return ScheduleIntentResult(
                intent=ScheduleIntent.LIST_TASKS,
                item_type=ItemType.TASK.value,
                agenda_timeframe=timeframe,
                raw_text=raw
            )

        if re.search(r'\b(?:show|list|get|view)\s+(?:all\s+)?(?:my\s+)?(?:calendar\s+)?events\b', lower):
            return ScheduleIntentResult(
                intent=ScheduleIntent.LIST_EVENTS,
                item_type=ItemType.EVENT.value,
                raw_text=raw
            )

        # -------------------------------------------------------------
        # 2. SNOOZE INTENT
        # -------------------------------------------------------------
        # "Snooze 10 minutes", "Snooze 1 hour", "Snooze"
        m_snooze = re.search(r'\bsnooze(?:\s+(?:for\s+)?(\d+)\s*(minutes?|mins?|hours?|hrs?))?', lower)
        if m_snooze and ("snooze" in lower.split()[:2]):
            val = int(m_snooze.group(1)) if m_snooze.group(1) else 10
            unit = m_snooze.group(2) or "min"
            mins = val * 60 if "h" in unit else val
            search_target = re.sub(r'\bsnooze(?:\s+(?:for\s+)?\d+\s*(?:minutes?|mins?|hours?|hrs?))?', '', raw, flags=re.I).strip()
            return ScheduleIntentResult(
                intent=ScheduleIntent.SNOOZE_ITEM,
                item_type=ItemType.REMINDER.value,
                snooze_minutes=mins,
                search_query=clean_search_query(search_target),
                raw_text=raw
            )

        # -------------------------------------------------------------
        # 3. COMPLETION INTENT
        # -------------------------------------------------------------
        # "Mark lab report complete", "I finished the assignment", "Done with physics notes", "Mark task complete"
        m_comp1 = re.search(r'\b(?:mark|set)\s+(?:task\s+|the\s+)?(.+?)\s+(?:as\s+)?(?:complete|completed|done)\b', raw, re.I)
        if m_comp1:
            target = m_comp1.group(1).strip()
            return ScheduleIntentResult(
                intent=ScheduleIntent.COMPLETE_TASK,
                item_type=ItemType.TASK.value,
                search_query=clean_search_query(target),
                raw_text=raw
            )

        m_comp2 = re.search(r'\b(?:i\s+)?(?:finished|completed)\s+(?:the\s+|my\s+)?(.+)', raw, re.I)
        if m_comp2 and not any(k in lower for k in ["remind", "schedule", "create"]):
            target = m_comp2.group(1).strip().rstrip('.?!')
            return ScheduleIntentResult(
                intent=ScheduleIntent.COMPLETE_TASK,
                item_type=ItemType.TASK.value,
                search_query=clean_search_query(target),
                raw_text=raw
            )

        m_comp3 = re.search(r'\bdone\s+with\s+(?:the\s+|my\s+)?(.+)', raw, re.I)
        if m_comp3:
            target = m_comp3.group(1).strip().rstrip('.?!')
            return ScheduleIntentResult(
                intent=ScheduleIntent.COMPLETE_TASK,
                item_type=ItemType.TASK.value,
                search_query=clean_search_query(target),
                raw_text=raw
            )

        # -------------------------------------------------------------
        # 4. CANCELLATION / DELETION INTENT
        # -------------------------------------------------------------
        m_cancel = re.search(r'\b(?:cancel|delete|remove)\s+(?:my\s+|the\s+)?(?:reminder\s+(?:about|to)\s+|reminder\s+|meeting\s+|task\s+(?:about|to)\s+|task\s+|event\s+)?(.+)', raw, re.I)
        if m_cancel and any(w in lower.split()[:2] for w in ["cancel", "delete", "remove"]):
            target = m_cancel.group(1).strip().rstrip('.?!')
            itype = ItemType.REMINDER.value
            if "meeting" in lower or "event" in lower or "appointment" in lower:
                itype = ItemType.EVENT.value
            elif "task" in lower or "todo" in lower:
                itype = ItemType.TASK.value

            return ScheduleIntentResult(
                intent=ScheduleIntent.CANCEL_ITEM,
                item_type=itype,
                search_query=clean_search_query(target),
                raw_text=raw
            )

        raw_clean = raw.rstrip('.?! ')
        lower_clean = raw_clean.lower()

        # -------------------------------------------------------------
        # 5. RESCHEDULING / EDIT INTENT
        # -------------------------------------------------------------
        m_rename = re.search(r'\brename\s+["\']?([^"\']+)["\']?\s+to\s+["\']?([^"\']+)["\']?', raw_clean, re.I)
        if m_rename:
            return ScheduleIntentResult(
                intent=ScheduleIntent.EDIT_ITEM,
                item_type=ItemType.REMINDER.value,
                search_query=clean_search_query(m_rename.group(1)),
                new_title=m_rename.group(2).strip(),
                raw_text=raw
            )

        m_move = re.search(r'\b(?:move|reschedule|change|postpone)\s+(?:my\s+|the\s+)?(.+?)\s+(?:from\s+[^to]+\s+)?to\s+(.+)$', raw_clean, re.I)
        if m_move and any(w in lower_clean.split()[:2] for w in ["move", "reschedule", "change", "postpone"]):
            target_item_query = clean_search_query(m_move.group(1))
            time_part = m_move.group(2).strip()

            target_dt_obj = DateTimeParser.parse(time_part, user_timezone=user_timezone, reference_dt=reference_dt)
            return ScheduleIntentResult(
                intent=ScheduleIntent.RESCHEDULE_ITEM,
                item_type=ItemType.REMINDER.value,
                search_query=target_item_query,
                target_parsed_dt=target_dt_obj,
                raw_text=raw
            )

        # -------------------------------------------------------------
        # 6. CREATION INTENTS (REMINDER, TASK, EVENT, DEADLINE)
        # -------------------------------------------------------------
        rrule_str = natural_to_rrule(raw_clean)
        parsed_dt = DateTimeParser.parse(cleaned_text, user_timezone=user_timezone, reference_dt=reference_dt)

        # Determine explicit item type:
        is_event_keyword = any(k in lower_clean for k in ["schedule", "meeting", "appointment", "calendar"])
        is_task_keyword = any(k in lower_clean for k in ["task", "todo", "finish", "complete"])
        is_deadline_keyword = any(k in lower_clean for k in ["deadline", "is due", "due by", "due on"])
        is_reminder_keyword = any(k in lower_clean for k in ["remind me", "reminder", "remind"])

        if is_deadline_keyword:
            itype = ItemType.DEADLINE.value
            intent_type = ScheduleIntent.CREATE_DEADLINE
        elif is_event_keyword:
            itype = ItemType.EVENT.value
            intent_type = ScheduleIntent.CREATE_EVENT
        elif is_task_keyword:
            itype = ItemType.TASK.value
            intent_type = ScheduleIntent.CREATE_TASK
        elif is_reminder_keyword or parsed_dt is not None:
            itype = ItemType.REMINDER.value
            intent_type = ScheduleIntent.CREATE_REMINDER
        else:
            return ScheduleIntentResult(
                intent=ScheduleIntent.UNKNOWN,
                item_type=ItemType.REMINDER.value,
                raw_text=raw,
                confidence=0.0
            )

        # Extract title with recurring pattern awareness
        title = ""
        # Check explicit patterns like: "Every Monday at 7 AM remind me to revise physics." or "Remind me every day at 9 PM to plan tomorrow."
        m_rec_title = re.search(r'\b(?:remind\s+me\s+)?every\s+.+?\s+(?:remind\s+me\s+to|to)\s+(.+)', raw_clean, re.I)
        if m_rec_title:
            title = m_rec_title.group(1).strip()
        elif parsed_dt:
            title = parsed_dt.clean_title

        if not title:
            title = raw_clean
        duration = parsed_dt.duration_minutes if parsed_dt else 0

        # Clean title further from participant phrases
        if participants:
            for p in participants:
                title = re.sub(r'\bwith\s+' + re.escape(p), '', title, flags=re.I).strip()

        # Clean title from recurrence phrases
        rec_phrases = [
            "every monday and wednesday", "every weekday", "every day",
            "every monday", "every tuesday", "every wednesday", "every thursday",
            "every friday", "every saturday", "every sunday",
            "every week", "every month", "daily", "weekly", "monthly", "biweekly"
        ]
        for rp in rec_phrases:
            title = re.sub(r'\b' + re.escape(rp) + r'\b', '', title, flags=re.I).strip()

        # Strip prefixes
        title = re.sub(
            r'^(?:remind\s+me|create\s+a\s+task|schedule|add\s+a\s+task|set\s+a\s+reminder|task|reminder|event)\s+',
            '',
            title.strip(),
            flags=re.I
        )
        # Strip remaining prepositions
        title = re.sub(r'^(?:to|for|at|on|by)\s+', '', title.strip(), flags=re.I)
        title = re.sub(r'\s+(?:to|for|at|on|by)$', '', title.strip(), flags=re.I)
        title = title.strip().rstrip('.?!')
        if not title:
            title = "Reminder" if itype == ItemType.REMINDER.value else ("Event" if itype == ItemType.EVENT.value else "Task")

        # Capitalize nicely
        if len(title) > 1:
            title = title[0].upper() + title[1:]

        return ScheduleIntentResult(
            intent=intent_type,
            item_type=itype,
            title=title,
            target_parsed_dt=parsed_dt,
            recurrence_rule=rrule_str,
            priority=priority,
            participants=participants,
            duration_minutes=duration,
            raw_text=raw
        )
