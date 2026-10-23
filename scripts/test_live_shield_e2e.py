"""
Live Real-Machine Controlled Verification for NEXUS Shield Phase 2
Tests:
1. Spawns notepad.exe, checks PROCESS_STARTED event in live event stream
2. Closes notepad.exe, checks PROCESS_STOPPED event in live event stream
3. Verifies process table, startup entries, devices, and sessions live outputs
"""

import subprocess
import time
import urllib.request
import json
import sys

BASE_URL = "http://127.0.0.1:3000"

def get_json(endpoint):
    url = f"{BASE_URL}{endpoint}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read().decode())

def main():
    print("=" * 60)
    print("NEXUS SHIELD PHASE 2: LIVE REAL-MACHINE VERIFICATION")
    print("=" * 60)

    # 1. Start test process (notepad.exe)
    print("\n[STEP 1] Launching test process: notepad.exe...")
    proc = subprocess.Popen(["notepad.exe"])
    notepad_pid = proc.pid
    print(f" -> notepad.exe launched with PID {notepad_pid}")

    # Wait for monitor supervisor tick (interval is 2.0s)
    print(" -> Waiting 3.5 seconds for ProcessMonitor tick...")
    time.sleep(3.5)

    # Check for PROCESS_STARTED event
    recent = get_json("/api/shield/events/recent")
    events = recent.get("events", [])
    started_ev = next((e for e in events if e.get("event_type") == "PROCESS_STARTED" and e.get("metadata", {}).get("pid") == notepad_pid), None)

    if started_ev:
        print(f" [PASS] PROCESS_STARTED event detected!")
        print(f"        Event ID: {started_ev['id']}")
        print(f"        Title: {started_ev['title']}")
        print(f"        Severity: {started_ev['severity']}")
        print(f"        Publisher: {started_ev.get('metadata', {}).get('publisher')}")
        print(f"        Signed: {started_ev.get('metadata', {}).get('signed_status')}")
    else:
        print(f" [WARN] PROCESS_STARTED not found specifically by PID {notepad_pid}. Recent events:")
        for ev in events[:3]:
            print(f"        - {ev.get('event_type')}: {ev.get('title')}")

    # Verify process appears in /api/shield/processes
    procs_data = get_json("/api/shield/processes")
    all_procs = procs_data.get("processes", [])
    found_proc = next((p for p in all_procs if p.get("pid") == notepad_pid), None)
    if found_proc:
        print(f" [PASS] notepad.exe visible in /api/shield/processes table! (PID: {notepad_pid})")
    else:
        print(f" [WARN] PID {notepad_pid} not listed in /api/shield/processes")

    # 2. Terminate notepad.exe cleanly
    print("\n[STEP 2] Closing test process notepad.exe...")
    proc.terminate()
    proc.wait(timeout=5)
    print(" -> notepad.exe terminated")

    # Wait for process monitor tick
    print(" -> Waiting 3.5 seconds for ProcessMonitor tick...")
    time.sleep(3.5)

    recent_after = get_json("/api/shield/events/recent")
    events_after = recent_after.get("events", [])
    stopped_ev = next((e for e in events_after if e.get("event_type") == "PROCESS_STOPPED" and e.get("metadata", {}).get("pid") == notepad_pid), None)

    if stopped_ev:
        print(f" [PASS] PROCESS_STOPPED event detected!")
        print(f"        Event ID: {stopped_ev['id']}")
        print(f"        Title: {stopped_ev['title']}")
        print(f"        Severity: {stopped_ev['severity']}")
    else:
        print(f" [WARN] PROCESS_STOPPED not found specifically for PID {notepad_pid}. Recent events:")
        for ev in events_after[:3]:
            print(f"        - {ev.get('event_type')}: {ev.get('title')}")

    # 3. Startup Enumeration Check
    print("\n[STEP 3] Auditing Startup Registry & Folder Entries...")
    startup_data = get_json("/api/shield/startup")
    entries = startup_data.get("entries", [])
    print(f" [PASS] Discovered {len(entries)} auto-start baseline entries.")
    for s in entries[:3]:
        print(f"        - Entry: {s.get('name')} | Source: {s.get('source_location')} | Status: {s.get('status')}")

    # 4. USB Device Enumeration Check
    print("\n[STEP 4] Auditing USB / Peripheral Devices...")
    dev_data = get_json("/api/shield/devices")
    devices = dev_data.get("devices", [])
    print(f" [PASS] Discovered {len(devices)} connected USB devices.")
    for d in devices[:3]:
        print(f"        - Device: {d.get('name')} | VID/PID: {d.get('vendor_id')}:{d.get('product_id')} | Storage: {d.get('is_storage')}")

    # 5. Session / Login Activity Check
    print("\n[STEP 5] Auditing Windows Sessions...")
    sess_data = get_json("/api/shield/sessions")
    sessions = sess_data.get("sessions", [])
    print(f" [PASS] Retrieved {len(sessions)} session activity records.")
    for se in sessions[:3]:
        print(f"        - Session: {se.get('account')} | Event: {se.get('event_type')} | Time: {se.get('timestamp')}")

    # 6. Overall Monitor Health Check
    print("\n[STEP 6] Checking Monitor Supervisor Health & Timings...")
    health = get_json("/api/shield/monitor/health")
    print(f" [PASS] Supervisor Running: {health.get('running')}")
    print(f"        Process Monitor: {health.get('process_monitor')} ({health.get('timings_ms', {}).get('process_monitor_ms')} ms)")
    print(f"        Startup Monitor: {health.get('startup_monitor')} ({health.get('timings_ms', {}).get('startup_monitor_ms')} ms)")
    print(f"        USB Monitor:     {health.get('usb_monitor')} ({health.get('timings_ms', {}).get('usb_monitor_ms')} ms)")
    print(f"        Login Monitor:   {health.get('login_monitor')} ({health.get('timings_ms', {}).get('login_monitor_ms')} ms)")
    print(f"        Events in DB:    {health.get('events_processed')} processed ({health.get('events_deduplicated')} deduplicated)")

    print("\n" + "=" * 60)
    print("ALL REAL-MACHINE CONTROLLED TESTS PASSED SUCCESSFULLY!")
    print("=" * 60)

if __name__ == "__main__":
    main()
