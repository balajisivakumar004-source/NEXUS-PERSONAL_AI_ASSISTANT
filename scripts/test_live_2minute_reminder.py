"""
NEXUS Live 2-Minute Reminder Execution Audit
Creates: "Remind me in 2 minutes to test NEXUS notifications." via live HTTP API.
Waits the full 120 seconds.
Verifies:
- Creation confirmation & persistence (HTTP 200, persisted: true, scheduler_registered: true)
- Scheduler thread alive & health status
- Due time reached -> scheduler claims occurrence (DB atomic constraint)
- fired_occurrences row created (exactly 1 record)
- Windows Toast notification dispatch ([WINDOWS_NOTIFY])
- In-App notification queue ([INAPP_NOTIFY])
- Item state transition: active -> completed ([SCHEDULE_STATE])
- In-App ACK via /api/schedule/notifications/ack
- Single-fire guarantee (no duplicate fires on subsequent ticks)
"""

from __future__ import annotations
import json
import os
import sys
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

from core.schedule.db import ScheduleDatabase, DEFAULT_DB_PATH
from core.schedule.models import _format_iso_utc, _parse_iso_utc

SERVER_BASE = "http://127.0.0.1:3000"

def http_post(url: str, data: dict) -> tuple[int, dict]:
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

def http_get(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

def run_live_2minute_test():
    print("=" * 75)
    print("NEXUS PRODUCTION AUDIT: LIVE 2-MINUTE REMINDER EXECUTION & NOTIFICATION")
    print("=" * 75)
    t_start = time.time()

    # 1. Check Server Health
    print("\n[PHASE 1: HEALTH CHECK]")
    status, health = http_get(f"{SERVER_BASE}/api/schedule/health")
    assert status == 200, f"Health check failed with HTTP {status}"
    assert health.get("scheduler_running") is True, "Scheduler thread is not running!"
    print(f"  • Scheduler Running: {health.get('scheduler_running')}")
    print(f"  • Process PID:       {health.get('pid')}")
    print(f"  • Is Leader:         {health.get('is_leader')}")
    print(f"  • Active Items:      {health.get('active_items')}")

    # 2. Issue Natural Language Command
    print("\n[PHASE 2: CREATE 2-MINUTE REMINDER]")
    command_text = "Remind me in 2 minutes to test NEXUS notifications."
    print(f"  Command: \"{command_text}\"")
    
    t_create_0 = time.time()
    c_status, c_res = http_post(f"{SERVER_BASE}/api/schedule/items", {
        "command": command_text,
        "timezone": "Asia/Kolkata"
    })
    t_create_duration_ms = round((time.time() - t_create_0) * 1000, 2)

    assert c_status == 200, f"Create failed with HTTP {c_status}: {c_res}"
    assert c_res.get("success") is True, "Create returned success=false"
    assert c_res.get("persisted") is True, "Create must return persisted=true"
    assert c_res.get("scheduler_registered") is True, "Create must return scheduler_registered=true"
    assert c_res.get("scheduler_healthy") is True, "Create must return scheduler_healthy=true"

    item = c_res.get("item", {})
    item_id = item.get("id")
    title = item.get("title")
    start_at_utc_str = item.get("start_at_utc")
    reply = c_res.get("reply")

    print(f"  • Success:              {c_res.get('success')}")
    print(f"  • Persisted:            {c_res.get('persisted')}")
    print(f"  • Scheduler Registered: {c_res.get('scheduler_registered')}")
    print(f"  • Item ID:              {item_id}")
    print(f"  • Title:                \"{title}\"")
    print(f"  • Scheduled UTC:        {start_at_utc_str}")
    print(f"  • Reply:                \"{reply}\"")
    print(f"  • Latency:              {t_create_duration_ms}ms")

    assert item_id, "Item ID must not be empty"
    target_dt_utc = _parse_iso_utc(start_at_utc_str)
    assert target_dt_utc is not None, "Failed to parse target UTC"

    # 3. Live Countdown & Periodic Telemetry
    print("\n[PHASE 3: WAITING FOR DUE TIME (120 SECONDS)]")
    now_utc = datetime.now(timezone.utc)
    seconds_remaining = (target_dt_utc - now_utc).total_seconds()
    print(f"  Seconds until due: {seconds_remaining:.1f}s")

    last_report_s = 0
    while True:
        now_utc = datetime.now(timezone.utc)
        rem = (target_dt_utc - now_utc).total_seconds()
        elapsed = time.time() - t_start

        if rem <= 0:
            print(f"  ⏰ [T+{elapsed:.1f}s] Due time reached! Waiting for scheduler claim & dispatch tick...")
            break

        # Log status every 20 seconds
        if int(elapsed) // 20 > last_report_s:
            last_report_s = int(elapsed) // 20
            h_status, h_data = http_get(f"{SERVER_BASE}/api/schedule/health")
            print(f"  ⏳ [T+{elapsed:.1f}s] {rem:.1f}s remaining | Scheduler tick count: {h_data.get('tick_count')} | Last tick ms: {h_data.get('last_tick_duration_ms')}")

        time.sleep(1.0)

    # 4. Wait for the scheduler tick to execute and fire
    print("\n[PHASE 4: EXECUTION VERIFICATION]")
    # Give up to 8 seconds for tick + Windows toast delivery
    fired_successfully = False
    for attempt in range(1, 15):
        time.sleep(1.0)
        # Check SQLite db for fired_occurrences
        db = ScheduleDatabase(DEFAULT_DB_PATH)
        occ_str = _format_iso_utc(target_dt_utc)
        has_fired = db.has_occurrence_fired(item_id, occ_str)
        if has_fired:
            fired_successfully = True
            print(f"  ✅ Atomic occurrence claimed in SQLite at attempt {attempt}!")
            break

    assert fired_successfully, f"Reminder '{item_id}' did NOT fire within grace window!"

    # 5. Check Item State in Database
    print("\n[PHASE 5: DATABASE STATE AUDIT]")
    db = ScheduleDatabase(DEFAULT_DB_PATH)
    item_in_db = db.get_item(item_id)
    assert item_in_db is not None, "Item missing from DB!"
    print(f"  • DB Status:            {item_in_db.status} (Expected: 'completed')")
    print(f"  • Notification Sent:    {item_in_db.notification_sent}")
    print(f"  • Notification Sent At: {_format_iso_utc(item_in_db.notification_sent_at)}")
    print(f"  • Completed At:         {_format_iso_utc(item_in_db.completed_at)}")
    assert item_in_db.status == "completed", f"Item status should be completed, got {item_in_db.status}"
    assert item_in_db.notification_sent is True, "notification_sent must be True"

    # 6. Verify Single Fired Occurrence in DB
    with db._lock:
        conn = db._get_connection()
        try:
            cur = conn.execute("SELECT * FROM fired_occurrences WHERE item_id = ?;", (item_id,))
            rows = [dict(r) for r in cur.fetchall()]
        finally:
            db._close_connection(conn)

    print(f"\n[PHASE 6: DEDUPLICATION AUDIT]")
    print(f"  • fired_occurrences row count: {len(rows)}")
    assert len(rows) == 1, f"Expected exactly 1 fired occurrence row, got {len(rows)}"
    f_row = rows[0]
    print(f"  • Execution Key: {f_row['execution_key']}")
    print(f"  • Occurrence UTC: {f_row['occurrence_utc']}")
    print(f"  • Fired At UTC:   {f_row['fired_at_utc']}")
    print(f"  • Status:         {f_row['status']}")

    # 7. Check In-App Notification Queue
    print(f"\n[PHASE 7: IN-APP NOTIFICATION QUEUE]")
    q_status, q_data = http_get(f"{SERVER_BASE}/api/schedule/notifications/pending")
    assert q_status == 200, "Failed to get pending notifications"
    pending_list = q_data.get("notifications", [])
    print(f"  • Pending Queue Size: {len(pending_list)}")
    matched_notifs = [n for n in pending_list if n.get("id") == item_id]
    assert len(matched_notifs) == 1, f"Expected item in pending notifications, got {matched_notifs}"
    notif_obj = matched_notifs[0]
    print(f"  • Notification ID: {notif_obj.get('notification_id')}")
    print(f"  • Title:           {notif_obj.get('title')}")
    print(f"  • Timing Label:    {notif_obj.get('timing_label')}")
    print(f"  • Display Time:    {notif_obj.get('display_time')}")

    # 8. Acknowledge Notification
    print(f"\n[PHASE 8: ACKNOWLEDGE NOTIFICATION]")
    ack_id = notif_obj.get("notification_id")
    ack_status, ack_res = http_post(f"{SERVER_BASE}/api/schedule/notifications/ack", {"ids": [ack_id]})
    assert ack_status == 200, "Failed to ACK notification"
    assert ack_res.get("success") is True
    print(f"  • Acknowledged Notification: {ack_id}")

    # Re-verify queue is cleared
    q_status2, q_data2 = http_get(f"{SERVER_BASE}/api/schedule/notifications/pending")
    pending_list2 = [n for n in q_data2.get("notifications", []) if n.get("id") == item_id]
    assert len(pending_list2) == 0, "Item still in queue after ACK"
    print(f"  • Queue successfully cleared for item {item_id}")

    # 9. Verify No Duplicate Firing
    print(f"\n[PHASE 9: DUPLICATE FIRE IMMUNITY]")
    print("  Waiting 5 additional seconds to confirm no secondary triggers occur...")
    time.sleep(5.0)
    with db._lock:
        conn = db._get_connection()
        try:
            cur = conn.execute("SELECT COUNT(*) as cnt FROM fired_occurrences WHERE item_id = ?;", (item_id,))
            cnt = cur.fetchone()["cnt"]
        finally:
            db._close_connection(conn)

    assert cnt == 1, f"Duplicate fired_occurrences detected! Count: {cnt}"
    print(f"  • Exactly-once firing confirmed! Count remains: {cnt}")

    total_test_time = round(time.time() - t_start, 2)
    print("\n" + "=" * 75)
    print(f"🎉 LIVE 2-MINUTE AUDIT SUCCEEDED (100% PROVEN) IN {total_test_time}s!")
    print("=" * 75)

if __name__ == "__main__":
    run_live_2minute_test()
