"""
NEXUS Schedule Service
Central orchestrator for Natural Language Parsing, Validation, Database Persistence,
Scheduler Registration, Conflict Detection, and Telemetry.

Core Principle:
USER INTENT -> TIME UNDERSTANDING -> VALIDATION -> PERSIST -> SCHEDULE -> SUCCESS
Rule: "NEVER SAY 'REMINDER CREATED' UNTIL IT IS ACTUALLY PERSISTED AND SCHEDULED."
"""

from __future__ import annotations
import calendar
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import zoneinfo

from .models import ScheduleItem, ItemType, ItemStatus, ItemPriority, TimePrecision, _format_iso_utc, _parse_iso_utc, format_12hr
from .db import ScheduleDatabase, DEFAULT_DB_PATH
from .datetime_parser import DateTimeParser, get_timezone_obj
from .intent_classifier import ScheduleIntentClassifier, ScheduleIntent, ScheduleIntentResult
from .conflict_detector import ConflictDetector, ConflictResult
from .scheduler import SchedulerEngine
from .calendar_provider import LocalCalendarProvider, GoogleCalendarProvider

logger = logging.getLogger("nexus.schedule_service")


class ScheduleService:
    """
    Unified high-level schedule service managing tasks, reminders, events, and deadlines.
    """

    def __init__(
        self,
        db: Optional[ScheduleDatabase] = None,
        scheduler: Optional[SchedulerEngine] = None,
        default_timezone: str = "Asia/Kolkata"
    ):
        self.db = db or ScheduleDatabase()
        self.scheduler = scheduler or SchedulerEngine(db=self.db)
        self.default_timezone = default_timezone
        self.local_calendar = LocalCalendarProvider(self.db)
        self.google_calendar = GoogleCalendarProvider(self.db)

        # Ensure scheduler is active
        self.scheduler.start()

    def is_healthy(self) -> bool:
        """Returns True if background scheduler is active and healthy."""
        return self.scheduler.is_healthy()

    # -----------------------------------------------------------------
    # NATURAL LANGUAGE COMMAND HANDLER
    # -----------------------------------------------------------------
    def handle_natural_command(
        self,
        text: str,
        user_timezone: Optional[str] = None,
        reference_dt: Optional[datetime] = None,
        idempotency_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Processes natural language instructions end-to-end with full telemetry tracking.
        """
        t0 = time.perf_counter()
        tz_name = user_timezone or self.default_timezone

        timings = {
            "parse_intent_ms": 0.0,
            "datetime_parse_ms": 0.0,
            "db_ms": 0.0,
            "scheduler_register_ms": 0.0,
            "calendar_sync_ms": 0.0,
            "total_ms": 0.0
        }

        # 1. Intent Classification & Entity Extraction
        t_intent_0 = time.perf_counter()
        intent_res: ScheduleIntentResult = ScheduleIntentClassifier.classify(
            text, user_timezone=tz_name, reference_dt=reference_dt
        )
        t_intent_1 = time.perf_counter()
        timings["parse_intent_ms"] = round((t_intent_1 - t_intent_0) * 1000, 2)
        if intent_res.target_parsed_dt:
            timings["datetime_parse_ms"] = round((t_intent_1 - t_intent_0) * 1000, 2)

        # -------------------------------------------------------------
        # BRANCH: QUERY AGENDAS / TASKS / EVENTS
        # -------------------------------------------------------------
        if intent_res.intent == ScheduleIntent.QUERY_AGENDA:
            agenda_res = self.get_agenda(timeframe=intent_res.agenda_timeframe, tz_name=tz_name, reference_dt=reference_dt)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            agenda_res["timings"] = timings
            return agenda_res

        if intent_res.intent == ScheduleIntent.QUERY_DEADLINES:
            t_db0 = time.perf_counter()
            deadlines = self.db.get_upcoming_deadlines(limit=10)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            if not deadlines:
                reply = "You have no upcoming deadlines scheduled."
            else:
                lines = ["Upcoming Deadlines:"]
                for d in deadlines:
                    lines.append(f"• {d.title} — Due: {d.display_time(tz_name)}")
                reply = "\n".join(lines)

            return {
                "success": True,
                "reply": reply,
                "deadlines": [d.to_dict() for d in deadlines],
                "count": len(deadlines),
                "timings": timings
            }

        if intent_res.intent == ScheduleIntent.LIST_TASKS:
            t_db0 = time.perf_counter()
            tasks = self.db.list_items(item_type=ItemType.TASK.value, status=ItemStatus.ACTIVE.value)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            if not tasks:
                reply = "You have no active tasks."
            else:
                lines = [f"You have {len(tasks)} active task{'s' if len(tasks) > 1 else ''}:"]
                for t in tasks:
                    due_info = f" (Due: {t.display_time(tz_name)})" if t.due_at_utc else ""
                    lines.append(f"• {t.title}{due_info}")
                reply = "\n".join(lines)

            return {
                "success": True,
                "reply": reply,
                "tasks": [t.to_dict() for t in tasks],
                "count": len(tasks),
                "timings": timings
            }

        if intent_res.intent == ScheduleIntent.LIST_EVENTS:
            t_db0 = time.perf_counter()
            now_utc = datetime.now(timezone.utc)
            events = self.db.list_items(item_type=ItemType.EVENT.value, status=ItemStatus.ACTIVE.value, from_utc=now_utc)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            if not events:
                reply = "You have no upcoming events."
            else:
                lines = [f"Upcoming Events ({len(events)}):"]
                for ev in events:
                    lines.append(f"• {ev.title} — {ev.display_time(tz_name)}")
                reply = "\n".join(lines)

            return {
                "success": True,
                "reply": reply,
                "events": [ev.to_dict() for ev in events],
                "count": len(events),
                "timings": timings
            }

        # -------------------------------------------------------------
        # BRANCH: COMPLETION INTENT
        # -------------------------------------------------------------
        if intent_res.intent == ScheduleIntent.COMPLETE_TASK:
            t_db0 = time.perf_counter()
            search_q = intent_res.search_query
            candidates = self.db.search_items(search_q, status=ItemStatus.ACTIVE.value)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)

            if not candidates:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "reply": f"I couldn't find an active task matching '{search_q}'.",
                    "timings": timings
                }

            if len(candidates) > 1:
                # Ambiguous match protection (Section 17 & 72)
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                opts = [f"• {c.title} ({c.display_time(tz_name)})" for c in candidates]
                return {
                    "success": False,
                    "is_ambiguous": True,
                    "reply": f"You have {len(candidates)} matching tasks. Which one did you finish?\n" + "\n".join(opts),
                    "candidates": [c.to_dict() for c in candidates],
                    "timings": timings
                }

            target_item = candidates[0]
            self.db.complete_item(target_item.id)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "success": True,
                "reply": f"Marked '{target_item.title}' as complete. Great job!",
                "item": target_item.to_dict(),
                "timings": timings
            }

        # -------------------------------------------------------------
        # BRANCH: CANCELLATION INTENT
        # -------------------------------------------------------------
        if intent_res.intent == ScheduleIntent.CANCEL_ITEM:
            t_db0 = time.perf_counter()
            search_q = intent_res.search_query
            candidates = self.db.search_items(search_q, status=ItemStatus.ACTIVE.value)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)

            if not candidates:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "reply": f"I couldn't find any active reminder or task matching '{search_q}'.",
                    "timings": timings
                }

            if len(candidates) > 1:
                # Ambiguous match protection (Section 17 & 72)
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                opts = [f"• '{c.title}' at {c.display_time(tz_name)}" for c in candidates]
                return {
                    "success": False,
                    "is_ambiguous": True,
                    "reply": f"You have {len(candidates)} items matching '{search_q}'. Which one would you like to cancel?\n" + "\n".join(opts),
                    "candidates": [c.to_dict() for c in candidates],
                    "timings": timings
                }

            target_item = candidates[0]
            self.db.cancel_item(target_item.id, reason="User cancelled via chat")
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "success": True,
                "reply": f"Cancelled '{target_item.title}' scheduled for {target_item.display_time(tz_name)}.",
                "item": target_item.to_dict(),
                "timings": timings
            }

        # -------------------------------------------------------------
        # BRANCH: RESCHEDULING INTENT
        # -------------------------------------------------------------
        if intent_res.intent == ScheduleIntent.RESCHEDULE_ITEM:
            search_q = intent_res.search_query
            candidates = self.db.search_items(search_q, status=ItemStatus.ACTIVE.value)

            if not candidates:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "reply": f"I couldn't find an active item matching '{search_q}' to reschedule.",
                    "timings": timings
                }

            if len(candidates) > 1:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                opts = [f"• '{c.title}' ({c.display_time(tz_name)})" for c in candidates]
                return {
                    "success": False,
                    "is_ambiguous": True,
                    "reply": f"You have {len(candidates)} items matching '{search_q}'. Which one would you like to move?\n" + "\n".join(opts),
                    "candidates": [c.to_dict() for c in candidates],
                    "timings": timings
                }

            target_item = candidates[0]
            if not intent_res.target_parsed_dt:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "reply": "Please specify the new time to move this item to.",
                    "timings": timings
                }

            new_start_utc = intent_res.target_parsed_dt.target_dt_utc
            duration = target_item.duration_minutes or 30
            new_end_utc = new_start_utc + timedelta(minutes=duration) if target_item.item_type == ItemType.EVENT.value else None

            t_db0 = time.perf_counter()
            updated = self.db.reschedule_item(target_item.id, new_start_utc, new_end_utc)
            timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            return {
                "success": True,
                "reply": f"Moved '{updated.title}' to {updated.display_time(tz_name)}.",
                "item": updated.to_dict(),
                "timings": timings
            }

        # -------------------------------------------------------------
        # BRANCH: SNOOZE INTENT
        # -------------------------------------------------------------
        if intent_res.intent == ScheduleIntent.SNOOZE_ITEM:
            mins = intent_res.snooze_minutes or 10
            # If target specified, find it; otherwise snooze latest due reminder
            target_id = None
            if intent_res.search_query:
                candidates = self.db.search_items(intent_res.search_query)
                if candidates:
                    target_id = candidates[0].id
            else:
                due_items = self.db.list_items(status=ItemStatus.ACTIVE.value, limit=1)
                if due_items:
                    target_id = due_items[0].id

            if not target_id:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "reply": "No active reminder found to snooze.",
                    "timings": timings
                }

            snoozed = self.scheduler.snooze_item(target_id, minutes=mins)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "success": True,
                "reply": f"Snoozed '{snoozed.title}' for {mins} minutes. New time: {snoozed.display_time(tz_name)}.",
                "item": snoozed.to_dict(),
                "timings": timings
            }

        # -------------------------------------------------------------
        # BRANCH: CREATION INTENTS (REMINDER, TASK, EVENT, DEADLINE)
        # -------------------------------------------------------------
        parsed_dt = intent_res.target_parsed_dt
        if not parsed_dt:
            if intent_res.item_type == ItemType.TASK.value:
                # Tasks can be created without a specific deadline
                pass
            else:
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "success": False,
                    "requires_confirmation": True,
                    "reply": f"I understood you want to create a {intent_res.item_type.lower()}, but what time should I set for it?",
                    "timings": timings
                }

        # Past-Time Validation (Section 45)
        if parsed_dt and parsed_dt.is_past_time:
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            alt = parsed_dt.suggested_alternative or "tomorrow at the same time"
            return {
                "success": False,
                "is_past_time": True,
                "requires_confirmation": True,
                "reply": f"That time has already passed today. Did you mean {alt}?",
                "suggested_alternative": alt,
                "parsed_preview": {
                    "title": intent_res.title,
                    "target_time": alt
                },
                "timings": timings
            }

        start_utc: Optional[datetime] = None
        due_utc: Optional[datetime] = None
        end_utc: Optional[datetime] = None
        time_precision = parsed_dt.time_precision if parsed_dt else TimePrecision.DATE_ONLY.value
        duration_mins = intent_res.duration_minutes or (30 if intent_res.item_type == ItemType.EVENT.value else 0)

        if intent_res.item_type in (ItemType.TASK.value, ItemType.DEADLINE.value):
            due_utc = parsed_dt.target_dt_utc if parsed_dt else None
            start_utc = None
        else:
            start_utc = parsed_dt.target_dt_utc if parsed_dt else None
            if intent_res.item_type == ItemType.EVENT.value and start_utc:
                end_utc = start_utc + timedelta(minutes=duration_mins)

        # Calendar Conflict Check (Section 34 & 35)
        conflict_warning = None
        if intent_res.item_type == ItemType.EVENT.value and start_utc:
            existing_active = self.db.list_items(status=ItemStatus.ACTIVE.value, limit=200)
            c_res: ConflictResult = ConflictDetector.check_conflict(
                new_start_utc=start_utc,
                new_end_utc=end_utc,
                existing_items=existing_active,
                default_duration_minutes=intent_res.duration_minutes or 30
            )
            if c_res.has_conflict:
                conflict_warning = c_res.warning_message

        # Construct Canonical ScheduleItem
        new_item = ScheduleItem(
            item_type=intent_res.item_type,
            title=intent_res.title or "Untitled Item",
            description="",
            start_at_utc=start_utc,
            due_at_utc=due_utc,
            end_at_utc=end_utc,
            timezone=tz_name,
            recurrence_rule=intent_res.recurrence_rule,
            status=ItemStatus.ACTIVE.value,
            priority=intent_res.priority,
            time_precision=time_precision,
            participants=intent_res.participants,
            duration_minutes=duration_mins,
            source="nlp",
            idempotency_key=idempotency_key
        )

        # Atomically Persist to SQLite
        t_db0 = time.perf_counter()
        saved_item = self.db.create_item(new_item)
        timings["db_ms"] = round((time.perf_counter() - t_db0) * 1000, 2)

        # External Calendar Sync Attempt (non-blocking)
        t_sync0 = time.perf_counter()
        if saved_item.item_type == ItemType.EVENT.value:
            self.google_calendar.create_event(saved_item)
        timings["calendar_sync_ms"] = round((time.perf_counter() - t_sync0) * 1000, 2)

        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)

        # Build natural language confirmation
        display_t = saved_item.display_time(tz_name)

        # Structured Time Audit Log (Section 6)
        eff_utc_str = _format_iso_utc(saved_item.get_effective_time_utc())
        time_audit_log = f"[TIME_AUDIT] input_local_time=\"{display_t}\" timezone={tz_name} stored_utc={eff_utc_str} due_eval_utc={eff_utc_str}"
        logger.info(time_audit_log)
        print(time_audit_log)

        if saved_item.item_type == ItemType.REMINDER.value:
            rec_label = f" (Repeats: {saved_item.recurrence_rule})" if saved_item.recurrence_rule else ""
            reply = f"Reminder created: '{saved_item.title}' for {display_t}{rec_label}."
        elif saved_item.item_type == ItemType.TASK.value:
            due_label = f" (Due: {display_t})" if saved_item.due_at_utc else ""
            reply = f"Task created: '{saved_item.title}'{due_label}."
        elif saved_item.item_type == ItemType.EVENT.value:
            reply = f"Scheduled event: '{saved_item.title}' on {display_t}."
            if conflict_warning:
                reply += f"\nNote: {conflict_warning}"
        else:
            reply = f"Deadline set: '{saved_item.title}' due {display_t}."

        return {
            "success": True,
            "reply": reply,
            "item": saved_item.to_dict(),
            "conflict_warning": conflict_warning,
            "timings": timings
        }

    # -----------------------------------------------------------------
    # AGENDA GENERATION (Section 30 & 31)
    # -----------------------------------------------------------------
    def get_agenda(
        self,
        date_str: Optional[str] = None,
        timeframe: str = "today",
        tz_name: str = "Asia/Kolkata",
        reference_dt: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Builds a chronological agenda for today, tomorrow, or the current week.
        """
        tz = get_timezone_obj(tz_name)
        if reference_dt:
            now_local = reference_dt.astimezone(tz) if reference_dt.tzinfo else reference_dt.replace(tzinfo=tz)
        else:
            now_local = datetime.now(tz)

        if timeframe == "tomorrow":
            target_date = now_local.date() + timedelta(days=1)
            start_local = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=tz)
            end_local = datetime(target_date.year, target_date.month, target_date.day, 23, 59, 59, tzinfo=tz)
            header = f"Tomorrow ({target_date.strftime('%A, %b %d')}):"
        elif timeframe == "week":
            # Current day to end of Sunday
            days_to_sunday = (6 - now_local.weekday()) % 7
            end_date = now_local.date() + timedelta(days=days_to_sunday)
            start_local = datetime(now_local.year, now_local.month, now_local.day, 0, 0, 0, tzinfo=tz)
            end_local = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=tz)
            header = f"This Week's Agenda (thru {end_date.strftime('%a, %b %d')}):"
        else: # today
            target_date = now_local.date()
            if date_str:
                try:
                    parts = [int(p) for p in date_str.split("-")]
                    target_date = date(parts[0], parts[1], parts[2])
                except Exception:
                    pass
            start_local = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=tz)
            end_local = datetime(target_date.year, target_date.month, target_date.day, 23, 59, 59, tzinfo=tz)
            header = f"Today's Agenda ({target_date.strftime('%A, %b %d')}):"

        start_utc = start_local.astimezone(timezone.utc)
        end_utc = end_local.astimezone(timezone.utc)

        items = self.db.get_agenda(start_utc, end_utc)

        # Count categories
        task_count = sum(1 for i in items if i.item_type in (ItemType.TASK.value, ItemType.DEADLINE.value))
        event_count = sum(1 for i in items if i.item_type == ItemType.EVENT.value)
        reminder_count = sum(1 for i in items if i.item_type == ItemType.REMINDER.value)

        if not items:
            reply = f"{header}\nNo events, tasks, or reminders scheduled."
        else:
            lines = [header, ""]
            for i in items:
                eff_utc = i.get_effective_time_utc()
                eff_local = i.to_local_datetime(eff_utc, tz_name) if eff_utc else None
                time_part = format_12hr(eff_local) if eff_local else "All day"
                icon = "⏰" if i.item_type == ItemType.REMINDER.value else ("📋" if i.item_type == ItemType.TASK.value else "📅")
                lines.append(f"{icon} {time_part} — {i.title}")

            lines.append("")
            summary_parts = []
            if event_count > 0:
                summary_parts.append(f"{event_count} event{'s' if event_count > 1 else ''}")
            if task_count > 0:
                summary_parts.append(f"{task_count} task{'s' if task_count > 1 else ''}")
            if reminder_count > 0:
                summary_parts.append(f"{reminder_count} reminder{'s' if reminder_count > 1 else ''}")
            lines.append(" · ".join(summary_parts))
            reply = "\n".join(lines)

        return {
            "success": True,
            "reply": reply,
            "header": header,
            "items": [i.to_dict() for i in items],
            "total_count": len(items),
            "task_count": task_count,
            "event_count": event_count,
            "reminder_count": reminder_count
        }

    # -----------------------------------------------------------------
    # PARSE PREVIEW (Section 51)
    # -----------------------------------------------------------------
    def parse_preview(self, text: str, user_timezone: Optional[str] = None) -> Dict[str, Any]:
        """
        Parses text without mutating or persisting to show immediate UI confirmation preview.
        """
        tz_name = user_timezone or self.default_timezone
        intent_res = ScheduleIntentClassifier.classify(text, user_timezone=tz_name)
        parsed_dt = intent_res.target_parsed_dt

        if not parsed_dt:
            return {
                "success": False,
                "intent": intent_res.intent.value,
                "error": "Could not parse date or time from instruction."
            }

        return {
            "success": True,
            "intent": intent_res.intent.value,
            "item_type": intent_res.item_type,
            "title": intent_res.title,
            "display_time": parsed_dt.target_dt_local.strftime("%b %d · %I:%M %p").lstrip('0'),
            "is_past_time": parsed_dt.is_past_time,
            "suggested_alternative": parsed_dt.suggested_alternative,
            "recurrence_rule": intent_res.recurrence_rule,
            "duration_minutes": intent_res.duration_minutes,
            "priority": intent_res.priority
        }


# Singleton service instance
schedule_service = ScheduleService()
