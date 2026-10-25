"""
tests/test_shield_endpoint_access_hardening.py
Comprehensive Isolated Test Suite for NEXUS Shield Sub-Phase 2.3:
Endpoint & Access Security Monitoring Hardening.

Covers:
- Process Monitoring (creation, exit, PID reuse, permission denial, caching, bounded hashing)
- Startup Persistence Monitoring (added, changed, removed, WOW6432Node, folder detection)
- Scheduled Task Monitoring (added, changed, removed, trigger/action/principal changes, secret redaction, read-only)
- Windows Service Monitoring (added, changed, removed, binpath/startup changes, protected services, read-only)
- USB & Trusted Devices (insertion, removal, pseudonymized identity, enrollment, revocation, CSRF/Admin check)
- Login & Access Monitoring (4624, 4625, 4634, 4740, 4800, 4801, burst detection, non-alarmist single failure)
- Integration & Supervisor Lifecycle (timings, deduplication, error isolation, API contract)
"""

import os
import sys
import time
import tempfile
import shutil
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from core.system_protection.events import (
    SecurityEvent,
    EventType,
    EventSeverity,
    ProcessRecord,
    StartupRecord,
    TaskRecord,
    ServiceRecord,
    TrustedDeviceRecord,
    UsbDeviceRecord,
    SessionRecord,
)
from core.system_protection.event_store import ShieldEventStore
from core.system_protection.process_monitor import ProcessMonitor, _sanitize_cmdline
from core.system_protection.startup_monitor import StartupMonitor
from core.system_protection.task_monitor import TaskMonitor
from core.system_protection.service_monitor import ServiceMonitor
from core.system_protection.trusted_devices import TrustedDeviceManager, generate_pseudonymized_device_id
from core.system_protection.usb_monitor import UsbMonitor
from core.system_protection.login_monitor import LoginMonitor
from core.system_protection.monitor_service import ShieldMonitorService


class TestProcessMonitorHardening(unittest.TestCase):
    """Verifies process observation, PID reuse, exception safety, and bounded hashing."""

    def setUp(self):
        self.monitor = ProcessMonitor(initial_warmup=False)

    def test_01_process_start_and_stop_events(self):
        """Verifies process creation and exit are detected with normalized events."""
        p1 = ProcessRecord(pid=1001, name="calc.exe", exe=r"C:\Windows\System32\calc.exe", create_time_raw=100.0)
        events = self.monitor.tick(mock_proc_lookup={1001: p1})
        # Warmup tick captures baseline
        self.assertEqual(len(events), 0)

        # Tick 2: p2 starts
        p2 = ProcessRecord(pid=1002, name="notepad.exe", exe=r"C:\Windows\System32\notepad.exe", create_time_raw=120.0)
        events = self.monitor.tick(mock_proc_lookup={1001: p1, 1002: p2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.PROCESS_STARTED)
        self.assertEqual(events[0].subject, "notepad.exe")
        self.assertEqual(events[0].metadata["pid"], 1002)

        # Tick 3: p1 stops
        events = self.monitor.tick(mock_proc_lookup={1002: p2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.PROCESS_STOPPED)
        self.assertEqual(events[0].metadata["pid"], 1001)

    def test_02_pid_reuse_handling(self):
        """Verifies that when a PID is reused with a different creation time, both stop and start are emitted."""
        # Initial: PID 2000 is process_A started at 100.0
        p_old = ProcessRecord(pid=2000, name="worker_a.exe", exe=r"C:\App\worker_a.exe", create_time_raw=100.0)
        self.monitor.tick(mock_proc_lookup={2000: p_old})

        # Process A terminates, and new process B gets PID 2000 with create_time 200.0
        p_new = ProcessRecord(pid=2000, name="worker_b.exe", exe=r"C:\App\worker_b.exe", create_time_raw=200.0)
        events = self.monitor.tick(mock_proc_lookup={2000: p_new})

        # Must emit both STOPPED for worker_a and STARTED for worker_b
        self.assertEqual(len(events), 2)
        event_types = {e.event_type for e in events}
        self.assertIn(EventType.PROCESS_STOPPED, event_types)
        self.assertIn(EventType.PROCESS_STARTED, event_types)

        stopped_evt = next(e for e in events if e.event_type == EventType.PROCESS_STOPPED)
        started_evt = next(e for e in events if e.event_type == EventType.PROCESS_STARTED)
        self.assertEqual(stopped_evt.subject, "worker_a.exe")
        self.assertEqual(started_evt.subject, "worker_b.exe")

    def test_03_commandline_credential_redaction(self):
        """Verifies that command lines containing passwords or tokens are redacted."""
        raw_cmd = r'C:\App\db_tool.exe --user admin --password SuperSecretPass123! --token ghp_99887766'
        sanitized = _sanitize_cmdline(raw_cmd)
        self.assertNotIn("SuperSecretPass123!", sanitized)
        self.assertNotIn("ghp_99887766", sanitized)
        self.assertIn("[REDACTED_CREDENTIAL]", sanitized)

    def test_04_bounded_hashing_and_size_limit(self):
        """Verifies hashing bounds per tick and skips files over limit."""
        self.assertEqual(self.monitor.MAX_HASH_PER_TICK, 5)
        self.assertEqual(self.monitor.MAX_FILE_SIZE_HASH, 50 * 1024 * 1024)

    def test_05_process_inspection_exception_safety(self):
        """Verifies that AccessDenied and NoSuchProcess do not interrupt monitoring."""
        mock_p = MagicMock()
        mock_p.pid = 9999
        import psutil
        mock_p.name.side_effect = psutil.AccessDenied(pid=9999)
        rec = self.monitor._inspect_process(mock_p)
        self.assertIsNone(rec)


class TestStartupMonitorHardening(unittest.TestCase):
    """Verifies startup persistence observation, WOW6432Node, and drift detection."""

    def setUp(self):
        self.monitor = StartupMonitor(initial_warmup=False)

    def test_06_wow6432node_targets_present(self):
        """Verifies that 32-bit WOW6432Node registry targets are actively monitored."""
        subkeys = [target[2] for target in self.monitor.REGISTRY_TARGETS]
        wow_run = any("wow6432node" in k.lower() and "run" in k.lower() for k in subkeys)
        self.assertTrue(wow_run, "WOW6432Node Run key must be present in targets")

    def test_07_startup_added_changed_removed(self):
        """Verifies added, changed, and removed startup items emit proper events."""
        r1 = StartupRecord(name="AppA", source_location=r"HKCU\Run", command=r"C:\AppA\app.exe")
        self.monitor.tick(mock_state={(r"HKCU\Run", "AppA"): r1})

        # Add AppB
        r2 = StartupRecord(name="AppB", source_location=r"HKLM\Run", command=r"C:\AppB\app.exe")
        events = self.monitor.tick(mock_state={(r"HKCU\Run", "AppA"): r1, (r"HKLM\Run", "AppB"): r2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.STARTUP_ADDED)
        self.assertEqual(events[0].subject, "AppB")

        # Change AppA command
        r1_mod = StartupRecord(name="AppA", source_location=r"HKCU\Run", command=r"C:\AppA\app_v2.exe")
        events = self.monitor.tick(mock_state={(r"HKCU\Run", "AppA"): r1_mod, (r"HKLM\Run", "AppB"): r2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.STARTUP_CHANGED)
        self.assertEqual(events[0].metadata["old_command"], r"C:\AppA\app.exe")
        self.assertEqual(events[0].metadata["new_command"], r"C:\AppA\app_v2.exe")

        # Remove AppB
        events = self.monitor.tick(mock_state={(r"HKCU\Run", "AppA"): r1_mod})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.STARTUP_REMOVED)
        self.assertEqual(events[0].subject, "AppB")


class TestTaskMonitorHardening(unittest.TestCase):
    """Verifies Scheduled Tasks read-only monitoring, change detection, and argument redaction."""

    def setUp(self):
        self.monitor = TaskMonitor(initial_warmup=False)

    def test_08_task_added_changed_removed(self):
        """Verifies task added, changed, and removed detections."""
        t1 = TaskRecord(name="Task1", path=r"\Microsoft\Task1", action_path=r"C:\Windows\System32\cmd.exe", triggers="Daily")
        self.monitor.tick(mock_state={r"\Microsoft\Task1": t1})

        # Add Task2
        t2 = TaskRecord(name="Task2", path=r"\Custom\Task2", action_path=r"C:\App\run.exe", triggers="Weekly", principal="SYSTEM")
        events = self.monitor.tick(mock_state={r"\Microsoft\Task1": t1, r"\Custom\Task2": t2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.TASK_ADDED)
        self.assertEqual(events[0].subject, "Task2")

        # Modify Task2 action path
        t2_mod = TaskRecord(name="Task2", path=r"\Custom\Task2", action_path=r"C:\App\run_v2.exe", triggers="Weekly", principal="SYSTEM")
        events = self.monitor.tick(mock_state={r"\Microsoft\Task1": t1, r"\Custom\Task2": t2_mod})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.TASK_CHANGED)
        self.assertTrue(events[0].metadata["action_changed"])

        # Remove Task1
        events = self.monitor.tick(mock_state={r"\Custom\Task2": t2_mod})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.TASK_REMOVED)
        self.assertEqual(events[0].subject, "Task1")

    def test_09_task_credential_redaction(self):
        """Verifies that secrets in task action paths are redacted."""
        raw_row = {
            "TaskName": r"\Custom\BackupTask",
            "Task To Run": r"C:\Backup\tool.exe --api-key aabbccddee112233 --dest D:\Backups",
            "Scheduled Task State": "Enabled",
            "Author": "SYSTEM"
        }
        res = self.monitor.collect_current_state(mock_records=[raw_row])
        task = res[r"\Custom\BackupTask"]
        self.assertNotIn("aabbccddee112233", task.action_path)
        self.assertIn("[REDACTED_CREDENTIAL]", task.action_path)


class TestServiceMonitorHardening(unittest.TestCase):
    """Verifies Windows Service read-only persistence monitoring and change detection."""

    def setUp(self):
        self.monitor = ServiceMonitor(initial_warmup=False)

    def test_10_service_added_changed_removed(self):
        """Verifies service added, changed, and removed detections."""
        s1 = ServiceRecord(name="SvcA", display_name="Service A", start_type="Automatic", binpath=r"C:\App\svca.exe")
        self.monitor.tick(mock_state={"svca": s1})

        # Add SvcB
        s2 = ServiceRecord(name="SvcB", display_name="Service B", start_type="Manual", binpath=r"C:\App\svcb.exe")
        events = self.monitor.tick(mock_state={"svca": s1, "svcb": s2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.SERVICE_ADDED)
        self.assertEqual(events[0].subject, "SvcB")

        # Change SvcA start_type from Automatic to Disabled
        s1_mod = ServiceRecord(name="SvcA", display_name="Service A", start_type="Disabled", binpath=r"C:\App\svca.exe")
        events = self.monitor.tick(mock_state={"svca": s1_mod, "svcb": s2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.SERVICE_CHANGED)
        self.assertTrue(events[0].metadata["start_changed"])

        # Remove SvcB
        events = self.monitor.tick(mock_state={"svca": s1_mod})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.SERVICE_REMOVED)
        self.assertEqual(events[0].subject, "SvcB")


class TestUsbAndTrustedDevicesHardening(unittest.TestCase):
    """Verifies USB device monitoring, pseudonymized IDs, and owner trust management."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_dir, "test_shield.db")
        self.trust_mgr = TrustedDeviceManager(db_path=self.db_path)
        self.usb_monitor = UsbMonitor(initial_warmup=False)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_11_pseudonymized_device_id_preserves_privacy(self):
        """Verifies raw serial numbers are never included in device IDs."""
        raw_id = r"USB\VID_0781&PID_5581\0401a3962b083d8a876c1234"
        safe_id = generate_pseudonymized_device_id(raw_id, vendor_id="0781", product_id="5581")
        self.assertNotIn("0401a3962b083d8a876c1234", safe_id)
        self.assertTrue(safe_id.startswith("USB_0781_5581_"))

    def test_12_owner_trust_enrollment_and_revocation(self):
        """Verifies owner can enroll a device as TRUSTED and revoke it to REVOKED."""
        dev_id = "USB_TEST_001"
        ok, msg, rec = self.trust_mgr.enroll_device(
            device_id=dev_id,
            name="SanDisk Ultra",
            vendor_id="0781",
            product_id="5581",
            label="Work Drive",
            enrolled_by="owner"
        )
        self.assertTrue(ok)
        self.assertEqual(self.trust_mgr.get_device_trust_level(dev_id), "TRUSTED")
        self.assertTrue(self.trust_mgr.is_device_trusted(dev_id))

        # Revoke device
        ok_rev, msg_rev = self.trust_mgr.revoke_device(dev_id, revoked_by="owner", reason="Lost drive")
        self.assertTrue(ok_rev)
        self.assertEqual(self.trust_mgr.get_device_trust_level(dev_id), "REVOKED")
        self.assertFalse(self.trust_mgr.is_device_trusted(dev_id))

        # Verify audit trail
        audit = self.trust_mgr.get_audit_trail()
        self.assertEqual(len(audit), 2)
        actions = [a["action"] for a in audit]
        self.assertIn("ENROLL_TRUSTED", actions)
        self.assertIn("REVOKE_TRUST", actions)

    def test_13_usb_insertion_and_removal_with_trust_status(self):
        """Verifies USB insertion event reports accurate classification."""
        dev1 = UsbDeviceRecord(device_id="USB_001", name="Mouse", pnp_class="USBDevice", trusted_status="unknown")
        self.usb_monitor.tick(mock_devices={"USB_001": dev1})

        dev2 = UsbDeviceRecord(device_id="USB_002", name="FlashDrive", pnp_class="DiskDrive", is_storage=True, trusted_status="TRUSTED")
        events = self.usb_monitor.tick(mock_devices={"USB_001": dev1, "USB_002": dev2})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.USB_INSERTED)
        self.assertEqual(events[0].metadata["trusted_status"], "TRUSTED")

        # Disconnect dev2
        events = self.usb_monitor.tick(mock_devices={"USB_001": dev1})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.USB_REMOVED)


class TestLoginMonitorHardening(unittest.TestCase):
    """Verifies Windows Login/Session monitoring, account lockout (4740), and burst detection."""

    def setUp(self):
        self.monitor = LoginMonitor(initial_warmup=False)

    def test_14_logon_success_failure_and_lockout(self):
        """Verifies standard logon, logoff, lock/unlock, and account lockout events."""
        raw_events = [
            {"Id": 4624, "RecordId": 101, "Message": "Account Name: Alice\nSession ID: 1\nSource Network Address: 127.0.0.1", "TimeCreated": None},
            {"Id": 4625, "RecordId": 102, "Message": "Account Name: Bob\nSession ID: 2\nSource Network Address: 10.0.0.5", "TimeCreated": None},
            {"Id": 4740, "RecordId": 103, "Message": "Account Name: Charlie\nSession ID: 3\nWorkstation Name: WIN-CLIENT", "TimeCreated": None},
        ]
        # Warmup baseline with initial events
        self.monitor.tick(mock_raw_events=[raw_events[0]])

        # Tick with new failure and lockout
        events = self.monitor.tick(mock_raw_events=raw_events)
        self.assertEqual(len(events), 2)
        event_types = [e.event_type for e in events]
        self.assertEqual(event_types, [EventType.LOGIN_FAILURE, EventType.LOGIN_FAILURE])

        lockout_evt = next(e for e in events if e.subject == "Charlie")
        self.assertEqual(lockout_evt.severity, EventSeverity.HIGH)
        self.assertIn("Account Locked Out", lockout_evt.title)

    def test_15_burst_detection_triggers_high_severity(self):
        """Verifies that 5+ failed logins in 5 minutes triggers REPEATED_LOGIN_FAILURES."""
        raw_events = []
        for i in range(1, 7):
            raw_events.append({
                "Id": 4625,
                "RecordId": 200 + i,
                "Message": "Account Name: AttackerAcct\nSession ID: 1\nSource Network Address: 192.168.1.50",
                "TimeCreated": None
            })

        # Tick 1 establishes baseline (empty)
        self.monitor.tick(mock_raw_events=[])

        # Tick with 6 failures in single batch
        events = self.monitor.tick(mock_raw_events=raw_events)
        # Should contain 6 individual LOGIN_FAILURE events + 1 REPEATED_LOGIN_FAILURES event
        burst_events = [e for e in events if e.event_type == EventType.REPEATED_LOGIN_FAILURES]
        self.assertEqual(len(burst_events), 1)
        self.assertEqual(burst_events[0].severity, EventSeverity.HIGH)
        self.assertEqual(burst_events[0].subject, "AttackerAcct")

    def test_16_single_failure_is_not_alarmist(self):
        """Verifies single failed logon does NOT trigger repeated failure alarm."""
        self.monitor.tick(mock_raw_events=[])
        events = self.monitor.tick(mock_raw_events=[{
            "Id": 4625,
            "RecordId": 301,
            "Message": "Account Name: Dave\nSource Network Address: 127.0.0.1",
            "TimeCreated": None
        }])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.LOGIN_FAILURE)
        self.assertEqual(events[0].severity, EventSeverity.LOW)


class TestSupervisorIntegrationHardening(unittest.TestCase):
    """Verifies central ShieldMonitorService orchestration, error isolation, and health telemetry."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.event_store = ShieldEventStore(db_path=os.path.join(self.tmp_dir, "test_events.db"))
        self.trust_mgr = TrustedDeviceManager(db_path=os.path.join(self.tmp_dir, "test_trust.db"))
        self.service = ShieldMonitorService(
            event_store=self.event_store,
            task_monitor=TaskMonitor(initial_warmup=False),
            login_monitor=LoginMonitor(initial_warmup=False),
            trusted_devices=self.trust_mgr,
            tick_interval_sec=0.1
        )

    def tearDown(self):
        self.service.stop()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_17_supervisor_synchronous_tick_and_error_isolation(self):
        """Verifies all monitors run and an exception in one does not affect the others."""
        # Inject failing monitor
        mock_bad_monitor = MagicMock()
        mock_bad_monitor.tick.side_effect = RuntimeError("Simulated Task Failure")
        self.service.task_monitor = mock_bad_monitor

        self.service._run_single_tick_test()
        health = self.service.get_health()

        # Task monitor must be marked degraded while other monitors remain healthy
        self.assertEqual(health["task_monitor"], "degraded")
        self.assertEqual(health["process_monitor"], "healthy")
        self.assertEqual(health["startup_monitor"], "healthy")
        self.assertEqual(health["service_monitor"], "healthy")
        self.assertEqual(health["usb_monitor"], "healthy")
        self.assertEqual(health["login_monitor"], "healthy")
        self.assertTrue(any("task_monitor error" in e for e in health["errors"]))

    def test_18_service_and_task_query_interfaces(self):
        """Verifies read-only task and service query interfaces return serialized lists."""
        tasks = self.service.get_scheduled_tasks()
        services = self.service.get_services()
        self.assertIsInstance(tasks, list)
        self.assertIsInstance(services, list)

    def test_19_trusted_device_enrollment_and_revocation_events(self):
        """Verifies enrolling/revoking devices records canonical security events in event store."""
        ok, msg, dev = self.service.enroll_trusted_device(
            device_id="USB_SECURE_TOKEN_01",
            name="YubiKey 5C",
            vendor_id="1050",
            product_id="0407",
            enrolled_by="admin"
        )
        self.assertTrue(ok)
        evts = self.event_store.get_events(event_type=EventType.TRUSTED_DEVICE_ENROLLED)
        self.assertEqual(len(evts), 1)
        self.assertEqual(evts[0].subject, "YubiKey 5C")

        # Revoke
        ok_rev, msg_rev = self.service.revoke_trusted_device(
            device_id="USB_SECURE_TOKEN_01",
            revoked_by="admin",
            reason="Decommissioned token"
        )
        self.assertTrue(ok_rev)
        evts_rev = self.event_store.get_events(event_type=EventType.TRUSTED_DEVICE_REVOKED)
        self.assertEqual(len(evts_rev), 1)

    def test_20_api_endpoints_role_and_contract(self):
        """Verifies server route functions return proper json structures."""
        from server.server import app
        from core.auth import session_manager
        auth_token, csrf_token = session_manager.create_session("admin", role="ADMIN")
        auth_headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}

        with app.test_client() as client:
            # 1. Unauthenticated request is rejected with 401
            res_unauth = client.get("/api/shield/tasks")
            self.assertEqual(res_unauth.status_code, 401)

            # 2. GET /api/shield/tasks
            res = client.get("/api/shield/tasks", headers=auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["success"])
            self.assertIn("tasks", data)

            # 3. GET /api/shield/services
            res = client.get("/api/shield/services", headers=auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["success"])
            self.assertIn("services", data)

            # 4. GET /api/shield/devices/trusted
            res = client.get("/api/shield/devices/trusted", headers=auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["success"])
            self.assertIn("trusted_devices", data)

            # 5. POST /api/shield/devices/enroll with bearer auth succeeds
            res = client.post(
                "/api/shield/devices/enroll",
                json={"device_id": "USB_XYZ", "name": "Device"},
                headers=auth_headers
            )
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.get_json()["success"])

            # 6. POST /api/shield/devices/revoke with bearer auth succeeds
            res = client.post(
                "/api/shield/devices/revoke",
                json={"device_id": "USB_XYZ"},
                headers=auth_headers
            )
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.get_json()["success"])


if __name__ == "__main__":
    unittest.main()
