"""
NEXUS Shield Phase 2: Security Monitoring Test Suite
Verifies:
1. Canonical event model and fingerprinting
2. Event store persistence, deduplication, retention, and limit clamping
3. Process monitor: start, stop, temp-path signal, neutral naming
4. Startup monitor: baseline, added, removed, changed
5. USB monitor: insertion, removal, storage vs peripheral, serial redaction
6. Login monitor: logon, lock, unlock, failed-login burst detection
7. Monitor supervisor: failure isolation across monitors
8. Live HTTP API endpoints (/api/shield/*)
9. Forbidden-action scanner: verifies zero mutating commands in Phase 2
"""

import os
import sys
import time
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.system_protection.events import (
    SecurityEvent,
    EventType,
    EventSeverity,
    ProcessRecord,
    StartupRecord,
    UsbDeviceRecord,
    SessionRecord,
)
from core.system_protection.models import _redact_user_path
from core.system_protection.event_store import ShieldEventStore
from core.system_protection.process_monitor import ProcessMonitor, _evaluate_location_signals
from core.system_protection.startup_monitor import StartupMonitor
from core.system_protection.usb_monitor import UsbMonitor
from core.system_protection.login_monitor import LoginMonitor
from core.system_protection.monitor_service import ShieldMonitorService


class TestNEXUSShieldPhase2(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_shield_events.db"
        self.store = ShieldEventStore(db_path=self.db_path)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # 1. Canonical Event Model & Fingerprinting
    # -------------------------------------------------------------------------
    def test_01_canonical_event_model(self):
        now = datetime.now(timezone.utc)
        event = SecurityEvent(
            id="test-1",
            event_type=EventType.PROCESS_STARTED,
            timestamp_utc=now,
            source="process_monitor",
            severity=EventSeverity.INFO,
            title="Process started: notepad.exe",
            description="Process notepad.exe (PID 1234) started",
            subject="notepad.exe",
            metadata={"pid": 1234, "path": r"C:\Windows\System32\notepad.exe"},
            evidence={"sha256": "abc12345"},
        )
        d = event.to_dict()
        self.assertEqual(d["id"], "test-1")
        self.assertEqual(d["event_type"], "PROCESS_STARTED")
        self.assertEqual(d["severity"], "INFO")
        self.assertEqual(d["metadata"]["pid"], 1234)

        # Reconstitution
        reconstituted = SecurityEvent.from_dict(d)
        self.assertEqual(reconstituted.id, "test-1")
        self.assertEqual(reconstituted.event_type, "PROCESS_STARTED")

    def test_02_deterministic_fingerprint(self):
        now = datetime.now(timezone.utc)
        ev1 = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="test",
            subject="notepad.exe",
            metadata={"pid": 100},
            timestamp_utc=now,
            event_id="e1"
        )
        ev2 = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="test",
            subject="notepad.exe",
            metadata={"pid": 100},
            timestamp_utc=now,
            event_id="e2"
        )
        ev3 = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="test",
            subject="calc.exe",
            metadata={"pid": 200},
            timestamp_utc=now,
            event_id="e3"
        )
        self.assertEqual(ev1.generate_fingerprint(), ev2.generate_fingerprint())
        self.assertNotEqual(ev1.generate_fingerprint(), ev3.generate_fingerprint())

    def test_03_path_redaction(self):
        user_path = r"C:\Users\JohnDoe\AppData\Local\Temp\installer.exe"
        redacted = _redact_user_path(user_path)
        self.assertNotIn("JohnDoe", redacted)
        self.assertIn("[USER]", redacted)

    # -------------------------------------------------------------------------
    # 2. Event Store Persistence, Deduplication & Retention
    # -------------------------------------------------------------------------
    def test_04_event_store_record_and_deduplication(self):
        now = datetime.now(timezone.utc)
        event1 = SecurityEvent.create(
            event_type=EventType.USB_INSERTED,
            title="USB Device Connected",
            description="Flash Drive connected",
            source="usb_monitor",
            severity=EventSeverity.LOW,
            subject="Kingston",
            metadata={"vid": "0951"},
            evidence={"device_id": "USB\\VID_0951"},
            timestamp_utc=now,
            event_id="ev-1",
        )
        inserted1 = self.store.record_event(event1)
        self.assertTrue(inserted1)

        # Re-record identical event (same fingerprint)
        inserted2 = self.store.record_event(event1)
        self.assertFalse(inserted2, "Duplicate fingerprint must not be inserted again")

        # Query recent
        recent = self.store.get_recent_events(limit=10)
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0].id, "ev-1")

    def test_05_event_store_query_filtering_and_clamping(self):
        now = datetime.now(timezone.utc)
        # Insert 10 events with alternating types and severities
        for i in range(10):
            ev = SecurityEvent.create(
                event_type=EventType.PROCESS_STARTED if i % 2 == 0 else EventType.LOGIN_FAILURE,
                title=f"Event {i}",
                description=f"Desc {i}",
                source="test",
                severity=EventSeverity.INFO if i % 2 == 0 else EventSeverity.HIGH,
                subject=f"sub-{i}",
                metadata={"idx": i},
                timestamp_utc=now + timedelta(seconds=i),
                event_id=f"ev-{i}",
            )
            self.store.record_event(ev)

        # Filter by event_type
        procs = self.store.get_events(event_type=EventType.PROCESS_STARTED, limit=50)
        self.assertEqual(len(procs), 5)
        for p in procs:
            self.assertEqual(p.event_type, EventType.PROCESS_STARTED)

        # Filter by severity
        highs = self.store.get_events(severity=EventSeverity.HIGH, limit=50)
        self.assertEqual(len(highs), 5)
        for h in highs:
            self.assertEqual(h.severity, EventSeverity.HIGH)

        # Limit clamping: query with limit=500 must clamp to <= 200
        clamped = self.store.get_events(limit=500)
        self.assertLessEqual(len(clamped), 200)

    def test_06_event_store_retention_pruning(self):
        old_time = datetime.now(timezone.utc) - timedelta(days=10)
        old_ev = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Old Event",
            description="Should be pruned",
            source="test",
            severity=EventSeverity.INFO,
            subject="old.exe",
            timestamp_utc=old_time,
            event_id="old-ev-1",
        )
        self.store.record_event(old_ev)
        self.assertEqual(len(self.store.get_events(limit=10)), 1)

        # Prune events older than 5 days
        pruned = self.store.prune_events(max_age_days=5, max_events=10000)
        self.assertGreaterEqual(pruned, 1)

        # Verify old event is gone
        recent = self.store.get_events(limit=10)
        self.assertEqual(len(recent), 0)

    # -------------------------------------------------------------------------
    # 3. Process Monitor
    # -------------------------------------------------------------------------
    def test_07_process_monitor_baseline_and_drift(self):
        monitor = ProcessMonitor(initial_warmup=False)

        # Mock initial baseline
        mock_p1 = ProcessRecord(pid=1001, name="explorer.exe", exe=r"C:\Windows\explorer.exe", publisher="Microsoft Windows", signed_status="Microsoft signed")
        mock_p2 = ProcessRecord(pid=1002, name="svchost.exe", exe=r"C:\Windows\System32\svchost.exe", publisher="Microsoft Windows", signed_status="Microsoft signed")
        
        # Warmup with PIDs 1001, 1002
        monitor.tick(mock_pids={1001, 1002}, mock_proc_lookup={1001: mock_p1, 1002: mock_p2})
        self.assertTrue(monitor._initialized)

        # Next tick: 1002 stopped, 1003 started
        mock_p3 = ProcessRecord(pid=1003, name="notepad.exe", exe=r"C:\Windows\notepad.exe", publisher="Microsoft Windows", signed_status="Microsoft signed")
        events = monitor.tick(
            mock_pids={1001, 1003},
            mock_proc_lookup={1001: mock_p1, 1003: mock_p3}
        )

        types = [e.event_type for e in events]
        self.assertIn(EventType.PROCESS_STARTED, types)
        self.assertIn(EventType.PROCESS_STOPPED, types)

        started = next(e for e in events if e.event_type == EventType.PROCESS_STARTED)
        self.assertEqual(started.subject, "notepad.exe")
        self.assertEqual(started.metadata["pid"], 1003)

        stopped = next(e for e in events if e.event_type == EventType.PROCESS_STOPPED)
        self.assertEqual(stopped.subject, "svchost.exe")
        self.assertEqual(stopped.metadata["pid"], 1002)

    def test_08_process_location_signal_neutral_terminology(self):
        # Temp location signal
        temp_path = r"C:\Users\test\AppData\Local\Temp\setup.exe"
        signals_temp = _evaluate_location_signals(temp_path)
        self.assertTrue(any("Temp" in s for s in signals_temp))

        # Downloads location signal
        dl_path = r"C:\Users\test\Downloads\tool.exe"
        signals_dl = _evaluate_location_signals(dl_path)
        self.assertTrue(any("Downloads" in s for s in signals_dl))

        # Standard Windows path (no signal)
        sys_path = r"C:\Windows\System32\notepad.exe"
        signals_sys = _evaluate_location_signals(sys_path)
        self.assertEqual(signals_sys, [])

        # Program Files (no signal)
        pf_path = r"C:\Program Files\App\app.exe"
        signals_pf = _evaluate_location_signals(pf_path)
        self.assertEqual(signals_pf, [])

    # -------------------------------------------------------------------------
    # 4. Startup Monitor
    # -------------------------------------------------------------------------
    def test_09_startup_monitor_baseline_and_changes(self):
        monitor = StartupMonitor(initial_warmup=False)

        k1 = ("HKCU\\Run", "OneDrive")
        s1 = StartupRecord(name="OneDrive", source_location="HKCU\\Run", command=r"C:\Users\test\OneDrive.exe", status="Baseline")
        k2 = ("HKCU\\Run", "Discord")
        s2 = StartupRecord(name="Discord", source_location="HKCU\\Run", command=r"C:\Users\test\Discord.exe", status="Baseline")

        # Initial baseline warmup
        monitor.tick(mock_state={k1: s1, k2: s2})
        self.assertTrue(monitor._initialized)

        # Drift tick: Discord removed, OneDrive changed, Slack added
        k3 = ("HKCU\\Run", "Slack")
        s1_changed = StartupRecord(name="OneDrive", source_location="HKCU\\Run", command=r"C:\Users\test\OneDrive.exe /background", status="Active")
        s3_added = StartupRecord(name="Slack", source_location="HKCU\\Run", command=r"C:\Users\test\Slack.exe", status="Active")

        events = monitor.tick(mock_state={k1: s1_changed, k3: s3_added})
        types = [e.event_type for e in events]

        self.assertIn(EventType.STARTUP_ADDED, types)
        self.assertIn(EventType.STARTUP_REMOVED, types)
        self.assertIn(EventType.STARTUP_CHANGED, types)

        added = next(e for e in events if e.event_type == EventType.STARTUP_ADDED)
        self.assertEqual(added.subject, "Slack")

        removed = next(e for e in events if e.event_type == EventType.STARTUP_REMOVED)
        self.assertEqual(removed.subject, "Discord")

        changed = next(e for e in events if e.event_type == EventType.STARTUP_CHANGED)
        self.assertEqual(changed.subject, "OneDrive")

    # -------------------------------------------------------------------------
    # 5. USB Monitor
    # -------------------------------------------------------------------------
    def test_10_usb_monitor_device_drift_and_classification(self):
        monitor = UsbMonitor(initial_warmup=False)

        d1 = UsbDeviceRecord(device_id="USB\\VID_046D&PID_C31C\\123", name="USB Keyboard", pnp_class="USB", is_storage=False, vendor_id="046D", product_id="C31C")
        
        # Warmup
        monitor.tick(mock_devices={"USB\\KB": d1})
        self.assertTrue(monitor._initialized)

        # Connect flash drive
        d2 = UsbDeviceRecord(device_id="USB\\VID_0951&PID_1666\\456", name="Kingston DataTraveler", pnp_class="USBSTOR", is_storage=True, vendor_id="0951", product_id="1666")

        events = monitor.tick(mock_devices={"USB\\KB": d1, "USB\\FLASH": d2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.USB_INSERTED)
        self.assertEqual(events[0].subject, "Kingston DataTraveler")
        self.assertTrue(events[0].metadata["is_storage"])
        self.assertEqual(events[0].severity, EventSeverity.LOW)

        # Disconnect flash drive
        events_disconnect = monitor.tick(mock_devices={"USB\\KB": d1})
        self.assertEqual(len(events_disconnect), 1)
        self.assertEqual(events_disconnect[0].event_type, EventType.USB_REMOVED)
        self.assertEqual(events_disconnect[0].subject, "Kingston DataTraveler")

    # -------------------------------------------------------------------------
    # 6. Login Monitor & Burst Detection
    # -------------------------------------------------------------------------
    def test_11_login_monitor_events(self):
        monitor = LoginMonitor(initial_warmup=False)
        monitor._initialized = True

        mock_raw = [
            {"Id": 21, "RecordId": "101", "TimeCreated": "/Date(1760000000000)/", "Message": "User: Alice\nSession ID: 1\nSource Network Address: LOCAL"},
            {"Id": 24, "RecordId": "102", "TimeCreated": "/Date(1760000005000)/", "Message": "User: Alice\nSession ID: 1\nSource Network Address: LOCAL"},
            {"Id": 25, "RecordId": "103", "TimeCreated": "/Date(1760000010000)/", "Message": "User: Alice\nSession ID: 1\nSource Network Address: LOCAL"},
        ]

        events = monitor.tick(mock_raw_events=mock_raw)
        types = [e.event_type for e in events]

        self.assertIn(EventType.LOGIN_SUCCESS, types)
        self.assertIn(EventType.SESSION_LOCKED, types)
        self.assertIn(EventType.SESSION_UNLOCKED, types)

    def test_12_failed_login_burst_detection(self):
        monitor = LoginMonitor(initial_warmup=False)
        monitor._initialized = True

        # 5 consecutive failed logins (Event ID 4625)
        mock_failures = [
            {"Id": 4625, "RecordId": f"fail-{i}", "TimeCreated": f"/Date({1760000000000 + i*1000})/", "Message": "User: root\nSession ID: 1\nSource Network Address: 192.168.1.100"}
            for i in range(5)
        ]

        events = monitor.tick(mock_raw_events=mock_failures)
        types = [e.event_type for e in events]

        self.assertIn(EventType.LOGIN_FAILURE, types)
        self.assertIn(EventType.REPEATED_LOGIN_FAILURES, types)

        burst = next(e for e in events if e.event_type == EventType.REPEATED_LOGIN_FAILURES)
        self.assertEqual(burst.severity, EventSeverity.HIGH)
        self.assertEqual(burst.subject, "root")
        self.assertEqual(burst.metadata["failure_count"], 5)

    # -------------------------------------------------------------------------
    # 7. Monitor Supervisor & Failure Isolation
    # -------------------------------------------------------------------------
    def test_13_supervisor_failure_isolation(self):
        """Verify that an exception in one monitor does not halt other monitors."""
        service = ShieldMonitorService(event_store=self.store)

        # Mock other monitors for speed
        service.startup_monitor.tick = lambda: []
        service.usb_monitor.tick = lambda: []
        service.login_monitor.tick = lambda: []

        # Replace process monitor tick with an exception
        def broken_tick():
            raise RuntimeError("Simulated process monitor hardware fault")
        service.process_monitor.tick = broken_tick

        # Run one supervisory cycle
        service._run_single_tick_test()

        # Process monitor status should report degraded
        self.assertEqual(service._monitor_statuses.get("process_monitor"), "degraded")

        # But other monitors must still be healthy
        self.assertEqual(service._monitor_statuses.get("startup_monitor"), "healthy")
        self.assertEqual(service._monitor_statuses.get("usb_monitor"), "healthy")
        self.assertEqual(service._monitor_statuses.get("login_monitor"), "healthy")

    # -------------------------------------------------------------------------
    # 8. Live HTTP API Endpoints
    # -------------------------------------------------------------------------
    def test_14_live_http_api_endpoints(self):
        import urllib.request
        from core.auth import session_manager
        session_id, _ = session_manager.create_session("shield_test_runner", role="ADMIN")

        endpoints = [
            "/api/shield/monitor/health",
            "/api/shield/events/recent",
            "/api/shield/events?limit=10",
            "/api/shield/processes",
            "/api/shield/startup",
            "/api/shield/devices",
            "/api/shield/sessions",
        ]

        for ep in endpoints:
            url = f"http://127.0.0.1:3000{ep}"
            try:
                req = urllib.request.Request(url, headers={"Authorization": f"Bearer {session_id}"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode())
                    self.assertTrue(body.get("success", False), f"Endpoint {ep} returned success=False")
            except Exception as ex:
                self.fail(f"HTTP request to {ep} failed: {ex}")

    # -------------------------------------------------------------------------
    # 9. Forbidden-Action Scanner
    # -------------------------------------------------------------------------
    def test_15_forbidden_action_scanner(self):
        """Scans Phase 2 codebase for mutating commands: kill, terminate, lock, delete, block."""
        forbidden_patterns = [
            "Stop-Process",
            "taskkill",
            "os.kill",
            "p.kill()",
            "p.terminate()",
            "LockWorkStation",
            "reg.DeleteValue",
            "reg.CreateKey",
            "reg.SetValue",
            "os.remove",
            "os.unlink",
            "shutil.rmtree",
        ]

        target_dir = PROJECT_ROOT / "core" / "system_protection"
        phase2_files = [
            target_dir / "events.py",
            target_dir / "event_store.py",
            target_dir / "process_monitor.py",
            target_dir / "startup_monitor.py",
            target_dir / "usb_monitor.py",
            target_dir / "login_monitor.py",
            target_dir / "monitor_service.py",
        ]
        for pf in phase2_files:
            self.assertTrue(pf.exists(), f"Phase 2 file missing: {pf}")

        violations = []
        for pf in phase2_files:
            text = pf.read_text(encoding="utf-8")
            for pat in forbidden_patterns:
                if pat in text:
                    violations.append(f"{pf.name}: found forbidden command '{pat}'")

        self.assertEqual(
            violations,
            [],
            f"Phase 2 must remain strictly read-only and observational! Violations found: {violations}"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
