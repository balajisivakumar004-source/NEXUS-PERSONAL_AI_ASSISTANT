import urllib.request
import json
import time
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

BASE_URL = "http://localhost:3000"

def request_json(url, method="GET", data=None):
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8") if data else None,
        headers={"Content-Type": "application/json"} if data else {},
        method=method
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

print("=== 1. TEST TIME FORMATTING & AM/PM LOGIC ===")
from core.calendar_service import format_time_12hr, parse_event_start_datetime

assert format_time_12hr("2026-09-30T07:00") == "7:00 AM", f"Failed 07:00 -> {format_time_12hr('2026-09-30T07:00')}"
assert format_time_12hr("2026-09-30T19:00") == "7:00 PM", f"Failed 19:00 -> {format_time_12hr('2026-09-30T19:00')}"
assert format_time_12hr("2026-09-30T00:00") == "12:00 AM", f"Failed 00:00 -> {format_time_12hr('2026-09-30T00:00')}"
assert format_time_12hr("2026-09-30T12:00") == "12:00 PM", f"Failed 12:00 -> {format_time_12hr('2026-09-30T12:00')}"
assert format_time_12hr("19:05") == "7:05 PM", f"Failed 19:05 -> {format_time_12hr('19:05')}"
assert format_time_12hr("07:05") == "7:05 AM", f"Failed 07:05 -> {format_time_12hr('07:05')}"
print("[PASS] AM/PM 12-Hour formatting passed flawlessly (07:00=7:00 AM, 19:00=7:00 PM).")

print("\n=== 2. CREATE A NEAR-FUTURE EVENT ===")
now = datetime.now()
# Schedule for 3 seconds in the future
near_future = now + timedelta(seconds=3)
start_iso = near_future.strftime("%Y-%m-%dT%H:%M")
end_iso = (near_future + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M")

payload = {
    "title": "NEXUS Reminder Test",
    "start": start_iso,
    "end": end_iso,
    "allDay": False,
    "location": "NEXUS Command Center",
    "description": "Verification of autonomous calendar notification engine",
    "reminderMinutes": 0
}

create_res = request_json(f"{BASE_URL}/api/calendar/events", method="POST", data=payload)
print("Create response:", create_res)
assert create_res.get("success") is True
event_id = create_res["event"]["id"]
print(f"Created Event ID: {event_id} with start {start_iso} ({format_time_12hr(start_iso)})")

print("\n=== 3. WAITING FOR REMINDER ENGINE TO TRIGGER ===")
# Wait for the reminder to fire (monitor runs every 5 seconds)
time.sleep(6)

# Force a check or check pending reminders
pending_res = request_json(f"{BASE_URL}/api/calendar/reminders/pending")
print("Pending reminders after trigger:", pending_res)
assert pending_res.get("success") is True
reminders = pending_res.get("reminders", [])
assert len(reminders) > 0, "Expected at least 1 fired reminder!"

target_reminder = next((r for r in reminders if r["id"] == event_id), None)
assert target_reminder is not None, f"Target reminder {event_id} not in pending reminders!"
print(f"[PASS] Fired Reminder Content: '{target_reminder['title']}' | {target_reminder['message']}")

print("\n=== 4. ACKNOWLEDGE REMINDER & PREVENT DUPLICATES ===")
ack_res = request_json(f"{BASE_URL}/api/calendar/reminders/ack", method="POST", data={"ids": [event_id]})
print("Ack response:", ack_res)
assert ack_res.get("success") is True

# Verify it is no longer pending
pending_after_ack = request_json(f"{BASE_URL}/api/calendar/reminders/pending")
assert not any(r["id"] == event_id for r in pending_after_ack.get("reminders", [])), "Reminder should be cleared from pending!"
print("[PASS] Reminder successfully acknowledged and removed from pending queue.")

# Check again: trigger loop should not fire it again because notificationSent=True
check_again = request_json(f"{BASE_URL}/api/calendar/reminders/check")
print("Check again fired list:", check_again.get("fired", []))
assert not any(r["id"] == event_id for r in check_again.get("fired", [])), "Duplicate notification was fired!"
print("[PASS] Duplicate prevention verified: Event will not fire repeatedly.")

print("\n=== 5. TEST EDIT EVENT RESCHEDULING ===")
future_start = (datetime.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
future_end = (datetime.now() + timedelta(hours=2, minutes=30)).strftime("%Y-%m-%dT%H:%M")

update_res = request_json(
    f"{BASE_URL}/api/calendar/events/{event_id}",
    method="PUT",
    data={"start": future_start, "end": future_end}
)
print("Update response:", update_res)
assert update_res.get("success") is True
assert update_res["event"]["notificationSent"] is False, "Editing to future time should reset notificationSent to False!"
print("[PASS] Rescheduling verified: Editing time to future reset notificationSent to False.")

print("\n=== 6. TEST DELETE EVENT ===")
del_res = request_json(f"{BASE_URL}/api/calendar/events/{event_id}", method="DELETE")
print("Delete response:", del_res)
assert del_res.get("success") is True
print("[PASS] Delete verified: Event cleanly deleted.")

print("\n=== ALL CALENDAR REMINDER ENGINE ACCEPTANCE TESTS PASSED! ===")
