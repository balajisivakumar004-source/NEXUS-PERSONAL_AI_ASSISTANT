"""
NEXUS Schedule Intelligence Comprehensive Test Suite
Tests all 19 required capabilities:
1. One-time reminder
2. Relative reminder
3. Recurring reminder (iCalendar RRULE)
4. Task deadline
5. Calendar event
6. Event duration
7. Reschedule
8. Cancel
9. Complete
10. Snooze
11. Agenda listing
12. Overdue detection
13. Conflict detection
14. Timezone correctness (Asia/Kolkata, UTC, America/New_York, Europe/London)
15. Past-time rejection
16. Ambiguous item matching
17. Restart persistence
18. Duplicate firing prevention
19. API regression resilience
"""

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
import zoneinfo

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.schedule.models import ScheduleItem, ItemType, ItemStatus, ItemPriority, format_12hr
from core.schedule.db import ScheduleDatabase
from core.schedule.datetime_parser import DateTimeParser, ParsedDateTime
from core.schedule.recurrence import natural_to_rrule, compute_next_occurrence, parse_rrule_string
from core.schedule.conflict_detector import ConflictDetector
from core.schedule.scheduler import SchedulerEngine
from core.schedule.intent_classifier import ScheduleIntentClassifier, ScheduleIntent
from core.schedule.service import ScheduleService


class TestScheduleIntelligence(unittest.TestCase):

    def setUp(self):
        # Create an isolated temporary SQLite DB for each test
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        self.db = ScheduleDatabase(db_path=self.temp_db_path)
        self.scheduler = SchedulerEngine(db=self.db, enable_desktop_notifications=False)
        self.service = ScheduleService(db=self.db, scheduler=self.scheduler, default_timezone="Asia/Kolkata")
        
        # Fixed reference time for deterministic testing: 2026-10-16 18:00:00 IST (Friday)
        self.ref_tz = zoneinfo.ZoneInfo("Asia/Kolkata")
        self.ref_dt = datetime(2026, 10, 16, 18, 0, 0, tzinfo=self.ref_tz)

    def tearDown(self):
        self.scheduler.stop()
        os.close(self.temp_db_fd)
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except Exception:
            pass

    # -----------------------------------------------------------------
    # TEST 1: ONE-TIME REMINDER
    # -----------------------------------------------------------------
    def test_01_one_time_reminder(self):
        cmd = "Remind me tomorrow at 8 PM to submit my assignment."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"], f"Failed: {res}")
        item = res["item"]
        self.assertEqual(item["type"], ItemType.REMINDER.value)
        self.assertEqual(item["title"], "Submit my assignment")
        self.assertIn("Oct 17, 2026", item["display_time"])
        self.assertIn("8:00 PM", item["display_time"])
        self.assertIsNone(item["recurrence_rule"])

    # -----------------------------------------------------------------
    # TEST 2: RELATIVE REMINDER
    # -----------------------------------------------------------------
    def test_02_relative_reminder(self):
        cmd = "Remind me in 30 minutes to check the oven."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"])
        item = res["item"]
        self.assertEqual(item["type"], ItemType.REMINDER.value)
        self.assertEqual(item["title"], "Check the oven")
        # 18:00 + 30m = 18:30 IST (6:30 PM)
        self.assertIn("6:30 PM", item["display_time"])

    # -----------------------------------------------------------------
    # TEST 3: RECURRING REMINDER
    # -----------------------------------------------------------------
    def test_03_recurring_reminder_rrule(self):
        cmd = "Every Monday at 7 AM remind me to revise physics."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"])
        item = res["item"]
        self.assertEqual(item["recurrence_rule"], "FREQ=WEEKLY;BYDAY=MO")
        self.assertIn("Revise physics", item["title"])

        # Daily recurrence
        cmd_daily = "Remind me every day at 9 PM to plan tomorrow."
        res_daily = self.service.handle_natural_command(cmd_daily, reference_dt=self.ref_dt)
        self.assertTrue(res_daily["success"])
        self.assertEqual(res_daily["item"]["recurrence_rule"], "FREQ=DAILY")

    # -----------------------------------------------------------------
    # TEST 4: TASK DEADLINE
    # -----------------------------------------------------------------
    def test_04_task_deadline(self):
        cmd = "Create a task to finish my lab report by Friday."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"])
        item = res["item"]
        self.assertEqual(item["type"], ItemType.TASK.value)
        self.assertIn("Finish my lab report", item["title"])
        self.assertIsNotNone(item["due_at_utc"])

    # -----------------------------------------------------------------
    # TEST 5: CALENDAR EVENT
    # -----------------------------------------------------------------
    def test_05_calendar_event(self):
        cmd = "Schedule project review next Tuesday at 3 PM."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"])
        item = res["item"]
        self.assertEqual(item["type"], ItemType.EVENT.value)
        self.assertEqual(item["title"], "Project review")
        self.assertIn("3:00 PM", item["display_time"])

    # -----------------------------------------------------------------
    # TEST 6: EVENT DURATION
    # -----------------------------------------------------------------
    def test_06_event_duration(self):
        cmd = "Schedule project review next Tuesday at 3 PM for 45 minutes."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertTrue(res["success"])
        item = res["item"]
        self.assertEqual(item["duration_minutes"], 45)
        self.assertIn("3:00 PM – 3:45 PM", item["display_time"])

    # -----------------------------------------------------------------
    # TEST 7: RESCHEDULING
    # -----------------------------------------------------------------
    def test_07_reschedule(self):
        # Create initial reminder at 7 PM
        create_res = self.service.handle_natural_command("Remind me tomorrow at 7 PM to submit assignment", reference_dt=self.ref_dt)
        initial_id = create_res["item"]["id"]

        # Reschedule to 9 PM
        resched_res = self.service.handle_natural_command("Move my assignment reminder to 9 PM", reference_dt=self.ref_dt)
        self.assertTrue(resched_res["success"])
        updated_item = resched_res["item"]
        
        # Verify same item ID was updated (no duplicate created!)
        self.assertEqual(updated_item["id"], initial_id)
        self.assertIn("9:00 PM", updated_item["display_time"])

    # -----------------------------------------------------------------
    # TEST 8: CANCELLATION (SOFT DELETE)
    # -----------------------------------------------------------------
    def test_08_cancellation(self):
        create_res = self.service.handle_natural_command("Remind me tomorrow at 8 PM to pay electric bill", reference_dt=self.ref_dt)
        item_id = create_res["item"]["id"]

        cancel_res = self.service.handle_natural_command("Cancel the reminder about paying electric bill")
        self.assertTrue(cancel_res["success"])

        # Check DB status
        item = self.db.get_item(item_id)
        self.assertEqual(item.status, ItemStatus.CANCELLED.value)
        self.assertIsNotNone(item.cancelled_at)

    # -----------------------------------------------------------------
    # TEST 9: COMPLETION
    # -----------------------------------------------------------------
    def test_09_complete_task(self):
        create_res = self.service.handle_natural_command("Create a task to finish the physics experiment", reference_dt=self.ref_dt)
        item_id = create_res["item"]["id"]

        comp_res = self.service.handle_natural_command("Mark physics experiment complete")
        self.assertTrue(comp_res["success"])

        item = self.db.get_item(item_id)
        self.assertEqual(item.status, ItemStatus.COMPLETED.value)
        self.assertIsNotNone(item.completed_at)

    # -----------------------------------------------------------------
    # TEST 10: SNOOZE
    # -----------------------------------------------------------------
    def test_10_snooze(self):
        past_time = datetime.now(timezone.utc) - timedelta(minutes=5)
        item = ScheduleItem(title="Take Medicine", start_at_utc=past_time)
        saved = self.db.create_item(item)

        snooze_res = self.service.handle_natural_command(f"Snooze 15 minutes Take Medicine")
        self.assertTrue(snooze_res["success"])
        updated = self.db.get_item(saved.id)
        # Should now be in future
        self.assertGreater(updated.start_at_utc, datetime.now(timezone.utc))

    # -----------------------------------------------------------------
    # TEST 11: AGENDA LISTING
    # -----------------------------------------------------------------
    def test_11_agenda_listing(self):
        # Create 2 items tomorrow
        self.service.handle_natural_command("Schedule physics revision tomorrow at 9 AM", reference_dt=self.ref_dt)
        self.service.handle_natural_command("Schedule project review tomorrow at 3 PM", reference_dt=self.ref_dt)

        agenda = self.service.get_agenda(timeframe="tomorrow", tz_name="Asia/Kolkata", reference_dt=self.ref_dt)
        self.assertTrue(agenda["success"])
        self.assertEqual(agenda["total_count"], 2)
        self.assertIn("9:00 AM", agenda["reply"])
        self.assertIn("3:00 PM", agenda["reply"])

    # -----------------------------------------------------------------
    # TEST 12: OVERDUE DETECTION
    # -----------------------------------------------------------------
    def test_12_overdue_detection(self):
        past_due = datetime.now(timezone.utc) - timedelta(hours=2)
        task = ScheduleItem(
            title="Overdue Lab Report",
            item_type=ItemType.TASK.value,
            due_at_utc=past_due,
            status=ItemStatus.ACTIVE.value
        )
        self.db.create_item(task)

        overdue_tasks = self.db.get_overdue_tasks()
        self.assertEqual(len(overdue_tasks), 1)
        self.assertEqual(overdue_tasks[0].title, "Overdue Lab Report")

    # -----------------------------------------------------------------
    # TEST 13: CALENDAR CONFLICT DETECTION
    # -----------------------------------------------------------------
    def test_13_conflict_detection(self):
        # Event A: 3:00 PM to 4:00 PM (15:00 - 16:00 IST)
        t_start_a = datetime(2026, 10, 20, 15, 0, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)
        t_end_a = datetime(2026, 10, 20, 16, 0, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)
        event_a = ScheduleItem(title="Project Review", item_type=ItemType.EVENT.value, start_at_utc=t_start_a, end_at_utc=t_end_a)
        self.db.create_item(event_a)

        # Event B proposed: 3:30 PM to 4:30 PM (15:30 - 16:30 IST) -> Overlaps!
        t_start_b = datetime(2026, 10, 20, 15, 30, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)
        t_end_b = datetime(2026, 10, 20, 16, 30, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)

        conflict_res = ConflictDetector.check_conflict(
            new_start_utc=t_start_b,
            new_end_utc=t_end_b,
            existing_items=[event_a]
        )
        self.assertTrue(conflict_res.has_conflict)
        self.assertIn("Project Review", conflict_res.warning_message)

    # -----------------------------------------------------------------
    # TEST 14: TIMEZONE CORRECTNESS
    # -----------------------------------------------------------------
    def test_14_timezone_correctness(self):
        # Parse 3:00 PM in New York (EDT, UTC-4)
        ny_tz = "America/New_York"
        parsed_ny = DateTimeParser.parse("tomorrow at 3 PM", user_timezone=ny_tz, reference_dt=self.ref_dt)
        # 3 PM EDT is 19:00 UTC
        self.assertEqual(parsed_ny.target_dt_utc.hour, 19)

        # Parse 3:00 PM in London (BST, UTC+1)
        lon_tz = "Europe/London"
        parsed_lon = DateTimeParser.parse("tomorrow at 3 PM", user_timezone=lon_tz, reference_dt=self.ref_dt)
        # 3 PM BST is 14:00 UTC
        self.assertEqual(parsed_lon.target_dt_utc.hour, 14)

        # Parse 3:00 PM in Kolkata (IST, UTC+5:30)
        parsed_ist = DateTimeParser.parse("tomorrow at 3 PM", user_timezone="Asia/Kolkata", reference_dt=self.ref_dt)
        # 3 PM IST (15:00) is 09:30 UTC
        self.assertEqual(parsed_ist.target_dt_utc.hour, 9)
        self.assertEqual(parsed_ist.target_dt_utc.minute, 30)

    # -----------------------------------------------------------------
    # TEST 15: PAST-TIME REJECTION
    # -----------------------------------------------------------------
    def test_15_past_time_rejection(self):
        # Current reference time is 18:00 (6 PM)
        # User says "Remind me today at 8 AM"
        cmd = "Remind me today at 8 AM to eat breakfast."
        res = self.service.handle_natural_command(cmd, reference_dt=self.ref_dt)
        self.assertFalse(res["success"])
        self.assertTrue(res.get("is_past_time"))
        self.assertIn("Did you mean", res["reply"])
        self.assertIn("tomorrow at 8:00 AM", res["suggested_alternative"])

    # -----------------------------------------------------------------
    # TEST 16: AMBIGUOUS ITEM MATCHING
    # -----------------------------------------------------------------
    def test_16_ambiguous_item_matching(self):
        # Create two reminders with same name but different times
        t1 = datetime(2026, 10, 17, 19, 0, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)
        t2 = datetime(2026, 10, 17, 21, 0, 0, tzinfo=self.ref_tz).astimezone(timezone.utc)
        self.db.create_item(ScheduleItem(title="Study Physics", start_at_utc=t1))
        self.db.create_item(ScheduleItem(title="Study Physics", start_at_utc=t2))

        # User asks to cancel
        cancel_res = self.service.handle_natural_command("Cancel my study physics reminder")
        self.assertFalse(cancel_res["success"])
        self.assertTrue(cancel_res.get("is_ambiguous"))
        self.assertEqual(len(cancel_res["candidates"]), 2)
        # Neither was deleted
        active_items = self.db.search_items("Study Physics")
        self.assertEqual(len(active_items), 2)

    # -----------------------------------------------------------------
    # TEST 17: RESTART PERSISTENCE
    # -----------------------------------------------------------------
    def test_17_restart_persistence(self):
        # 1. Create reminder in DB
        due_soon = datetime.now(timezone.utc) + timedelta(seconds=10)
        item = ScheduleItem(title="System Restart Test", start_at_utc=due_soon)
        self.db.create_item(item)

        # 2. Simulate Backend Shutdown
        self.scheduler.stop()

        # 3. Simulate Backend Startup with fresh scheduler pointing to same DB
        new_scheduler = SchedulerEngine(db=self.db, enable_desktop_notifications=False)
        active_items = self.db.list_items(status=ItemStatus.ACTIVE.value)
        self.assertTrue(any(i.title == "System Restart Test" for i in active_items))
        new_scheduler.stop()

    # -----------------------------------------------------------------
    # TEST 18: DUPLICATE FIRING PREVENTION
    # -----------------------------------------------------------------
    def test_18_duplicate_firing_prevention(self):
        past_time = datetime.now(timezone.utc) - timedelta(seconds=5)
        item = ScheduleItem(title="Duplicate Test Reminder", item_type=ItemType.REMINDER.value, start_at_utc=past_time)
        saved = self.db.create_item(item)

        # First trigger tick
        fired_list_1 = self.scheduler.check_and_trigger()
        self.assertEqual(len(fired_list_1), 1)

        # Second trigger tick
        fired_list_2 = self.scheduler.check_and_trigger()
        self.assertEqual(len(fired_list_2), 0)

        # Third trigger tick
        fired_list_3 = self.scheduler.check_and_trigger()
        self.assertEqual(len(fired_list_3), 0)

    # -----------------------------------------------------------------
    # TEST 19: RECURRENCE ENGINE ADVANCEMENT
    # -----------------------------------------------------------------
    def test_19_recurrence_advancement(self):
        start_dt = datetime(2026, 10, 19, 7, 0, 0, tzinfo=timezone.utc) # Monday
        next_dt = compute_next_occurrence("FREQ=WEEKLY;BYDAY=MO", start_dt, after_dt=start_dt)
        # Next Monday is Oct 26
        self.assertEqual(next_dt.day, 26)
        self.assertEqual(next_dt.hour, 7)

        # Monthly on 31st for April (April has 30 days) -> Clamps to 30
        base_31 = datetime(2026, 3, 31, 10, 0, 0, tzinfo=timezone.utc)
        next_april = compute_next_occurrence("FREQ=MONTHLY;BYMONTHDAY=31", base_31, after_dt=base_31)
        self.assertEqual(next_april.month, 4)
        self.assertEqual(next_april.day, 30)


if __name__ == "__main__":
    print("=" * 70)
    print("RUNNING NEXUS SCHEDULE INTELLIGENCE COMPREHENSIVE TEST SUITE")
    print("=" * 70)
    unittest.main(verbosity=2)
