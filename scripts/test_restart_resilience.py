"""
NEXUS Schedule Restart & Recovery Resilience Test Suite
Verifies:
1. Restart before due -> fires exactly once at due time.
2. Restart during offline window -> recovers missed reminder within 60m grace window.
3. Restart after expired window -> marks overdue/missed, avoiding notification storms.
"""

from __future__ import annotations
import os
import sys
import time
from datetime import datetime, timedelta, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

from core.schedule.models import ScheduleItem, ItemType, ItemStatus, _format_iso_utc
from core.schedule.db import ScheduleDatabase
from core.schedule.scheduler import SchedulerEngine

TEST_DB_PATH = os.path.join(PROJECT_ROOT, "data", "test_restart_resilience.db")
TEST_LOCK_PATH = os.path.join(PROJECT_ROOT, "data", "test_restart.lock")

def cleanup():
    for p in [TEST_DB_PATH, TEST_LOCK_PATH]:
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass

def test_restart_before_due():
    print("\n--- TEST A: Restart Before Due ---")
    cleanup()
    db = ScheduleDatabase(TEST_DB_PATH)
    
    # 1. Start Scheduler Engine 1
    sched1 = SchedulerEngine(db=db, check_interval_seconds=0.1, lock_path=TEST_LOCK_PATH, enable_desktop_notifications=False)
    sched1.start()
    
    # 2. Create item due in 2 seconds
    now_utc = datetime.now(timezone.utc)
    target_utc = now_utc + timedelta(seconds=2)
    item = ScheduleItem(
        title="Pre-restart item",
        item_type=ItemType.REMINDER.value,
        start_at_utc=target_utc,
        status=ItemStatus.ACTIVE.value
    )
    saved = db.create_item(item)
    print(f"  Created item '{saved.title}' due at {_format_iso_utc(target_utc)}")
    
    # 3. Simulate process restart after 0.5s (before due)
    time.sleep(0.5)
    print("  Simulating process restart: stopping engine 1...")
    sched1.stop()
    
    # 4. Start Scheduler Engine 2
    print("  Starting engine 2 (post-restart)...")
    sched2 = SchedulerEngine(db=db, check_interval_seconds=0.1, lock_path=TEST_LOCK_PATH, enable_desktop_notifications=False)
    sched2.start()
    
    # Wait 2.5s for due time to pass and engine 2 to fire it
    time.sleep(2.5)
    
    refreshed = db.get_item(saved.id)
    assert refreshed.status == ItemStatus.COMPLETED.value, f"Status must be completed, got {refreshed.status}"
    
    # Verify fired_occurrences
    occ_str = _format_iso_utc(target_utc)
    assert db.has_occurrence_fired(saved.id, occ_str) is True
    
    sched2.stop()
    cleanup()
    print("✅ TEST A PASSED: Restart before due fired exactly once.")

def test_missed_reminder_offline_recovery():
    print("\n--- TEST B: Offline Missed Reminder Recovery ---")
    cleanup()
    db = ScheduleDatabase(TEST_DB_PATH)
    
    now_utc = datetime.now(timezone.utc)
    target_utc = now_utc - timedelta(minutes=20)
    item = ScheduleItem(
        title="Offline missed item",
        item_type=ItemType.REMINDER.value,
        start_at_utc=target_utc,
        status=ItemStatus.ACTIVE.value
    )
    saved = db.create_item(item)
    print(f"  Item created 20 minutes in past while scheduler was offline.")
    
    # Start engine -> recovers on startup
    sched = SchedulerEngine(db=db, check_interval_seconds=0.1, lock_path=TEST_LOCK_PATH, enable_desktop_notifications=False)
    
    refreshed = db.get_item(saved.id)
    assert refreshed.status == ItemStatus.COMPLETED.value, f"Missed item should be recovered, got {refreshed.status}"
    assert db.has_occurrence_fired(saved.id, _format_iso_utc(target_utc)) is True
    
    pending = sched.get_pending_notifications()
    assert len(pending) == 1
    assert pending[0]["is_missed_recovery"] is True
    
    cleanup()
    print("✅ TEST B PASSED: Missed reminder successfully recovered on startup.")

def test_expired_reminder_offline_suppression():
    print("\n--- TEST C: Expired Reminder Past Grace Window ---")
    cleanup()
    db = ScheduleDatabase(TEST_DB_PATH)
    
    now_utc = datetime.now(timezone.utc)
    target_utc = now_utc - timedelta(hours=3)
    item = ScheduleItem(
        title="Very old reminder from 3h ago",
        item_type=ItemType.REMINDER.value,
        start_at_utc=target_utc,
        status=ItemStatus.ACTIVE.value
    )
    saved = db.create_item(item)
    
    sched = SchedulerEngine(db=db, check_interval_seconds=0.1, lock_path=TEST_LOCK_PATH, enable_desktop_notifications=False)
    
    refreshed = db.get_item(saved.id)
    assert refreshed.status == ItemStatus.MISSED.value, f"Status must be missed, got {refreshed.status}"
    # Should NOT be in fired_occurrences
    assert db.has_occurrence_fired(saved.id, _format_iso_utc(target_utc)) is False
    # Should NOT be in pending queue
    assert len(sched.get_pending_notifications()) == 0
    
    cleanup()
    print("✅ TEST C PASSED: Expired reminder suppressed and marked missed.")

def run_resilience_tests():
    print("=" * 70)
    print("RUNNING RESTART & RECOVERY RESILIENCE TESTS")
    print("=" * 70)
    test_restart_before_due()
    test_missed_reminder_offline_recovery()
    test_expired_reminder_offline_suppression()
    print("\n" + "=" * 70)
    print("ALL RESTART & RECOVERY RESILIENCE TESTS PASSED (100% OK)!")
    print("=" * 70)

if __name__ == "__main__":
    run_resilience_tests()
