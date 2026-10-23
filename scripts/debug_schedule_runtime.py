"""
NEXUS Schedule Runtime Diagnostic Utility
Inspects real-time scheduler health, active/due items, fired occurrences,
pending in-app notifications, and audit trail.
"""

from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timezone

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.schedule import schedule_service, _format_iso_utc, format_12hr
from core.schedule.models import ItemStatus
from core.schedule.datetime_parser import get_timezone_obj

def run_diagnostics(user_tz: str = "Asia/Kolkata"):
    tz = get_timezone_obj(user_tz)
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now(tz)

    print("=" * 70)
    print("NEXUS SCHEDULE RUNTIME DIAGNOSTIC AUDIT")
    print("=" * 70)

    # 1. System Times
    print("\n[1. SYSTEM CLOCKS]")
    print(f"  • UTC Time:   {_format_iso_utc(now_utc)}")
    print(f"  • Local Time: {now_local.strftime('%Y-%m-%d %I:%M:%S %p')} ({user_tz})")

    # 2. Scheduler Engine Health
    print("\n[2. SCHEDULER ENGINE HEALTH]")
    health = schedule_service.scheduler.get_health_status()
    for k, v in health.items():
        print(f"  • {k:24}: {v}")

    # 3. Active Items
    print("\n[3. ACTIVE ITEMS]")
    active_items = schedule_service.db.list_items(status=ItemStatus.ACTIVE.value, limit=50)
    print(f"  Total Active Items: {len(active_items)}")
    for idx, item in enumerate(active_items, 1):
        eff_utc = item.get_effective_time_utc()
        eff_str = _format_iso_utc(eff_utc) if eff_utc else "None"
        local_display = item.display_time(user_tz)
        is_due = (eff_utc <= now_utc) if eff_utc else False
        due_tag = " [DUE NOW!]" if is_due else ""
        print(f"  {idx}. [{item.item_type}] '{item.title}' (ID: {item.id})")
        print(f"     Time: {local_display} | UTC: {eff_str}{due_tag}")

    # 4. Due Items (Evaluated at this exact moment)
    print("\n[4. CURRENTLY DUE ITEMS]")
    due_items = schedule_service.db.list_items(status=ItemStatus.ACTIVE.value, to_utc=now_utc, limit=50)
    print(f"  Total Due Items: {len(due_items)}")
    for idx, it in enumerate(due_items, 1):
        eff_utc = it.get_effective_time_utc()
        diff_s = (now_utc - eff_utc).total_seconds() if eff_utc else 0
        print(f"  {idx}. '{it.title}' (Due {diff_s:.1f}s ago)")

    # 5. Fired Occurrences (DB Records)
    print("\n[5. FIRED OCCURRENCES (Deduplication History)]")
    with schedule_service.db._lock:
        conn = schedule_service.db._get_connection()
        try:
            cur = conn.execute("SELECT * FROM fired_occurrences ORDER BY fired_at_utc DESC LIMIT 10;")
            fired_rows = [dict(r) for r in cur.fetchall()]
        finally:
            schedule_service.db._close_connection(conn)

    print(f"  Recent Fired Records: {len(fired_rows)}")
    for r in fired_rows:
        print(f"  • Key: {r['execution_key']} | Fired At: {r['fired_at_utc']} | Status: {r['status']}")

    # 6. Pending In-App Notifications Queue
    print("\n[6. PENDING IN-APP NOTIFICATIONS]")
    pending = schedule_service.scheduler.get_pending_notifications()
    print(f"  Queue Size: {len(pending)}")
    for n in pending:
        print(f"  • [{n.get('notification_id')}] '{n.get('title')}' — {n.get('timing_label')} ({n.get('display_time')})")

    # 7. Audit Log (Recent 10)
    print("\n[7. RECENT AUDIT LOG ENTRIES]")
    with schedule_service.db._lock:
        conn = schedule_service.db._get_connection()
        try:
            cur = conn.execute("SELECT * FROM audit_log ORDER BY timestamp_utc DESC LIMIT 10;")
            audit_rows = [dict(r) for r in cur.fetchall()]
        finally:
            schedule_service.db._close_connection(conn)

    for r in audit_rows:
        print(f"  • [{r['timestamp_utc']}] Item: {r['item_id']} | Action: {r['action']} | Actor: {r['actor']}")

    print("\n" + "=" * 70)
    print("DIAGNOSTIC AUDIT COMPLETE")
    print("=" * 70)

if __name__ == "__main__":
    run_diagnostics()
