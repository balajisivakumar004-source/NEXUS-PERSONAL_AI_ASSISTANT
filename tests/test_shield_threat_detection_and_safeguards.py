"""
tests/test_shield_threat_detection_and_safeguards.py
NEXUS Shield Sub-Phase 2.4: Multi-Signal Threat Detection, Evidence-Based Scoring,
Alert Correlation & Security Safeguards Verification Suite.

Mandatory Safeguards:
- Mandatory Safeguard A: 10 automated test scenarios for Scheduled Task permissions,
  fail-closed handling, source continuity loss, and false-removal prevention.
- Mandatory Safeguard B: 12 automated test scenarios for synthetic trusted USB device
  isolation, test store fail-closed checks, HMAC-SHA256 pseudonymization, and zero OS blocking.
- Multi-Signal Threat Correlation across Process, Startup, Scheduled Task, Service, USB, and Login.
- Deterministic Threat Scoring bounds (0-100), confidence degradation, and evidence semantics.
- Alert lifecycle deduplication, escalation, rate-limiting, and category segregation.
"""

from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SERVER_DIR = PROJECT_ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from core.system_protection.events import SecurityEvent, EventType, EventSeverity, TaskRecord, UsbDeviceRecord
from core.system_protection.task_monitor import TaskMonitor
from core.system_protection.trusted_devices import (
    TrustedDeviceManager,
    generate_pseudonymized_device_id,
    DEFAULT_DEVICE_DB_PATH
)
from core.system_protection.threat_models import (
    SecuritySignal,
    ThreatAssessment,
    SecurityAlert,
    ThreatLevel,
    ThreatStatus,
    ThreatConfidence,
    SignalType,
    EvidenceSemantic,
    AlertCategory,
)
from core.system_protection.signal_engine import SignalEngine
from core.system_protection.correlation_engine import CorrelationEngine, SignalCluster
from core.system_protection.threat_scoring import ThreatScoringEngine
from core.system_protection.alert_engine import AlertEngine
from core.system_protection.threat_store import ThreatStore
from core.system_protection.threat_service import ThreatMonitoringService
from core.system_protection.event_store import ShieldEventStore


class TestShieldThreatDetectionAndSafeguards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orig_env = dict(os.environ)

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.isolated_shield_dir = Path(self.temp_dir.name) / "shield"
        self.isolated_shield_dir.mkdir(parents=True, exist_ok=True)
        self.isolated_auth_dir = Path(self.temp_dir.name) / "auth"
        self.isolated_auth_dir.mkdir(parents=True, exist_ok=True)

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_SHIELD_DIR"] = str(self.isolated_shield_dir)
        os.environ["NEXUS_AUTH_DIR"] = str(self.isolated_auth_dir)

    def tearDown(self):
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass
        os.environ.clear()
        os.environ.update(self.orig_env)

    # =========================================================================
    # MANDATORY SAFEGUARD A: SCHEDULED TASK PERMISSIONS (10 Scenarios)
    # =========================================================================

    def test_01_safeguard_a_initial_permission_failure_cold_start(self):
        """Scenario 1: Cold start with inaccessible tasks returns None and sets continuity lost."""
        monitor = TaskMonitor(initial_warmup=False)
        def mock_denied():
            monitor._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
            monitor._error_message = "Access is denied (0x80070005)"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_denied):
            events = monitor.tick()
            self.assertEqual(len(events), 0, "No events should be emitted on collection failure")
            info = monitor.get_status_info()
            self.assertEqual(info["status"], "UNAVAILABLE_DUE_TO_PERMISSIONS")
            self.assertTrue(info["source_continuity_lost"])
            self.assertEqual(info["tasks_count"], 0)

    def test_02_safeguard_a_success_followed_by_permission_failure(self):
        """Scenario 2: Successful baseline followed by permission failure emits 0 removals."""
        monitor = TaskMonitor(initial_warmup=False)
        mock_tasks = {
            r"\Microsoft\Windows\Update\TaskA": TaskRecord(name="TaskA", path=r"\Microsoft\Windows\Update\TaskA", action_path=r"C:\Windows\System32\taska.exe"),
            r"\Microsoft\Windows\Update\TaskB": TaskRecord(name="TaskB", path=r"\Microsoft\Windows\Update\TaskB", action_path=r"C:\Windows\System32\taskb.exe"),
        }
        # First tick establishes baseline
        monitor.tick(mock_state=mock_tasks)
        self.assertEqual(len(monitor.get_tasks()), 2)

        # Subsequent tick fails with permission denied
        def mock_denied():
            monitor._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
            monitor._error_message = "Access is denied (0x80070005)"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_denied):
            events = monitor.tick()
            self.assertEqual(len(events), 0, "Failed collection must NEVER generate TASK_REMOVED events")
            self.assertEqual(len(monitor.get_tasks()), 2, "Baseline must be preserved during collection outage")
            info = monitor.get_status_info()
            self.assertTrue(info["source_continuity_lost"])

    def test_03_safeguard_a_transient_failure_then_recovery(self):
        """Scenario 3: Transient failure followed by recovery resets baseline without false changes."""
        monitor = TaskMonitor(initial_warmup=False)
        mock_tasks_1 = {
            r"\Task1": TaskRecord(name="Task1", path=r"\Task1", action_path=r"C:\Windows\System32\task1.exe"),
        }
        monitor.tick(mock_state=mock_tasks_1)

        # Failure occurs
        def mock_denied():
            monitor._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
            monitor._error_message = "Access is denied"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_denied):
            events = monitor.tick()
            self.assertEqual(len(events), 0)
            self.assertTrue(monitor._source_continuity_lost)

        # Recovery occurs with additional task
        mock_tasks_2 = {
            r"\Task1": TaskRecord(name="Task1", path=r"\Task1", action_path=r"C:\Windows\System32\task1.exe"),
            r"\Task2": TaskRecord(name="Task2", path=r"\Task2", action_path=r"C:\Windows\System32\task2.exe"),
        }
        recovery_events = monitor.tick(mock_state=mock_tasks_2)
        # Safeguard A Rule 2: Recovery pending establishes new baseline without false removal or change alerts
        self.assertEqual(len(recovery_events), 0, "Recovery tick must re-baseline cleanly without false alerts")
        self.assertFalse(monitor._source_continuity_lost)
        self.assertEqual(len(monitor.get_tasks()), 2)

    def test_04_safeguard_a_timeout_handling(self):
        """Scenario 4: Query timeout returns None, marks TIMEOUT status, 0 removals."""
        monitor = TaskMonitor(initial_warmup=False)
        def mock_timeout():
            monitor._status = "TIMEOUT"
            monitor._error_message = "Command timed out after 3.0 seconds"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_timeout):
            events = monitor.tick()
            self.assertEqual(len(events), 0)
            info = monitor.get_status_info()
            self.assertEqual(info["status"], "TIMEOUT")
            self.assertTrue(info["source_continuity_lost"])

    def test_05_safeguard_a_consecutive_permission_failures(self):
        """Scenario 5: Consecutive permission failures maintain last valid count and 0 removals."""
        monitor = TaskMonitor(initial_warmup=False)
        tasks = {r"\TaskA": TaskRecord(name="TaskA", path=r"\TaskA", action_path="C:\\app.exe")}
        monitor.tick(mock_state=tasks)

        def mock_denied():
            monitor._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
            monitor._error_message = "Access is denied"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_denied):
            for _ in range(5):
                ev = monitor.tick()
                self.assertEqual(len(ev), 0)
            info = monitor.get_status_info()
            self.assertTrue(info["source_continuity_lost"])
            self.assertEqual(info["tasks_count"], 1)

    def test_06_safeguard_a_partial_inventory_protection(self):
        """Scenario 6: Partial inventory drop (>80%) unexpectedly suppresses mass removals."""
        monitor = TaskMonitor(initial_warmup=False)
        # Seed 20 tasks
        raw_items = [
            {"TaskName": f"\\AppTask_{i}", "TaskToRun": f"C:\\app_{i}.exe"}
            for i in range(20)
        ]
        monitor.tick(mock_raw_items=raw_items)
        self.assertEqual(len(monitor.get_tasks()), 20)

        # Unexpected drop to 2 tasks without explicit error
        partial_items = [
            {"TaskName": "\\AppTask_0", "TaskToRun": "C:\\app_0.exe"},
            {"TaskName": "\\AppTask_1", "TaskToRun": "C:\\app_1.exe"}
        ]
        events = monitor.tick(mock_raw_items=partial_items)
        # Suppressed because 2 < 0.2 * 20
        self.assertEqual(len(events), 0, "Partial inventory drop must suppress removals to avoid false alerts")

    def test_07_safeguard_a_stale_snapshot_expiration(self):
        """Scenario 7: Snapshot expires after MAX_SNAPSHOT_AGE_SEC but still produces 0 removals."""
        monitor = TaskMonitor(initial_warmup=False)
        tasks = {r"\TaskA": TaskRecord(name="TaskA", path=r"\TaskA", action_path="C:\\app.exe")}
        monitor.tick(mock_state=tasks)

        # Set observation time to 4000 seconds ago
        monitor._last_successful_observation_utc = datetime.now(timezone.utc) - timedelta(seconds=4000)
        info = monitor.get_status_info()
        self.assertTrue(info["is_expired"])
        self.assertGreater(info["freshness_age_sec"], monitor.MAX_SNAPSHOT_AGE_SEC)

        # Inaccessible collection on expired snapshot
        def mock_denied():
            monitor._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
            monitor._error_message = "Access is denied"
            return []

        with patch.object(monitor, "_query_tasks_raw", side_effect=mock_denied):
            events = monitor.tick()
            self.assertEqual(len(events), 0, "Expired snapshot must still NOT emit false TASK_REMOVED events")

    def test_08_safeguard_a_monitor_restart_preserves_honest_status(self):
        """Scenario 8: Monitor restart starts uninitialized with honest UNINITIALIZED status."""
        monitor = TaskMonitor(initial_warmup=False)
        info = monitor.get_status_info()
        self.assertFalse(info["is_initialized"])
        self.assertIn(info["status"], ["UNINITIALIZED", "UNAVAILABLE"])

    def test_09_safeguard_a_case_insensitive_order_independent_comparison(self):
        """Scenario 9: Task ordering changes and casing variations produce 0 spurious changes."""
        monitor = TaskMonitor(initial_warmup=False)
        raw_items_1 = [
            {"TaskName": "\\Microsoft\\TaskA", "TaskToRun": "C:\\app.exe"},
            {"TaskName": "\\Microsoft\\TaskB", "TaskToRun": "C:\\app.exe"},
        ]
        monitor.tick(mock_raw_items=raw_items_1)

        # Same tasks in reverse order with different case
        raw_items_2 = [
            {"TaskName": "\\microsoft\\taskb", "TaskToRun": "C:\\app.exe"},
            {"TaskName": "\\MICROSOFT\\TASKA", "TaskToRun": "C:\\app.exe"},
        ]
        events = monitor.tick(mock_raw_items=raw_items_2)
        self.assertEqual(len(events), 0, "Reordered/case-varying tasks must not generate change events")

    def test_10_safeguard_a_score_not_escalated_by_telemetry_failure(self):
        """Scenario 10: Task collector failure does NOT elevate threat score to CRITICAL."""
        signal_engine = SignalEngine()
        scoring_engine = ThreatScoringEngine()

        event = SecurityEvent.create(
            event_type="COLLECTOR_HEALTH_WARNING",
            title="Task Scheduler Telemetry Degraded",
            description="schtasks query returned UNAVAILABLE_DUE_TO_PERMISSIONS",
            source="task_monitor",
            severity=EventSeverity.INFO,
            subject="task_scheduler",
            evidence={"error": "Access is denied"}
        )
        signals = signal_engine.extract_signals_from_event(event)
        cluster = SignalCluster(
            cluster_id="test_cluster",
            subject_type="system",
            subject_id="task_scheduler",
            subject_label="Task Scheduler",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=signals
        )
        assessment = scoring_engine.evaluate_cluster(cluster)
        self.assertLess(assessment.score, 40, "Collector errors must not escalate threat score")
        self.assertIn(assessment.level, [ThreatLevel.INFO, ThreatLevel.LOW])

    # =========================================================================
    # MANDATORY SAFEGUARD B: TRUSTED USB DATA ISOLATION (12 Scenarios)
    # =========================================================================

    def test_11_safeguard_b_test_mode_fails_closed_without_shield_dir(self):
        """Scenario 1: TrustedDeviceManager raises RuntimeError in test mode if NEXUS_SHIELD_DIR unset."""
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_DEVICES_DB", None)
        os.environ.pop("NEXUS_SHIELD_DEVICE_DB", None)
        with self.assertRaises(RuntimeError) as ctx:
            TrustedDeviceManager()
        self.assertIn("NEXUS_SHIELD_DIR is not configured", str(ctx.exception))

    def test_12_safeguard_b_isolated_test_store_operation(self):
        """Scenario 2: Synthetic devices enroll/revoke cleanly in isolated test DB."""
        db_path = str(self.isolated_shield_dir / "test_devices.db")
        manager = TrustedDeviceManager(db_path=db_path)
        ok, msg, rec = manager.enroll_device("SYNTH_DEV_01", "Synthetic Flash Drive", vendor_id="1234", product_id="5678")
        self.assertTrue(ok)
        self.assertEqual(manager.get_device_trust_level("SYNTH_DEV_01"), "TRUSTED")

        ok_rev, msg_rev = manager.revoke_device("SYNTH_DEV_01", reason="Test revocation")
        self.assertTrue(ok_rev)
        self.assertEqual(manager.get_device_trust_level("SYNTH_DEV_01"), "REVOKED")

    def test_13_safeguard_b_production_db_untouched(self):
        """Scenario 3: Verifies production nexus_shield.db is never opened or mutated during test."""
        prod_path = DEFAULT_DEVICE_DB_PATH
        prod_mtime = prod_path.stat().st_mtime if prod_path.exists() else None

        # Execute tests on isolated instance
        db_path = str(self.isolated_shield_dir / "disposable.db")
        manager = TrustedDeviceManager(db_path=db_path)
        manager.enroll_device("SYNTH_DEV_99", "Dummy Device")

        if prod_path.exists():
            self.assertEqual(prod_path.stat().st_mtime, prod_mtime, "Production DB mtime must not change")

    def test_14_safeguard_b_pseudonymized_device_id_hmac_stability(self):
        """Scenario 4: Deterministic HMAC-SHA256 generation ensures identical IDs from same input."""
        raw_id = r"USB\VID_0781&PID_5583\4C530001221115114132"
        id1 = generate_pseudonymized_device_id(raw_id, vendor_id="0781", product_id="5583")
        id2 = generate_pseudonymized_device_id(raw_id, vendor_id="0781", product_id="5583")
        self.assertEqual(id1, id2)
        self.assertTrue(id1.startswith("USB_0781_5583_"))

    def test_15_safeguard_b_serial_number_redaction(self):
        """Scenario 5: Raw serial numbers are never exposed in generated device IDs."""
        serial = "4C530001221115114132"
        raw_id = f"USB\\VID_0781&PID_5583\\{serial}"
        pseudo_id = generate_pseudonymized_device_id(raw_id, vendor_id="0781", product_id="5583")
        self.assertNotIn(serial, pseudo_id, "Raw serial number must be stripped before ID creation")

    def test_16_safeguard_b_unknown_usb_classified_info_only(self):
        """Scenario 6: Unknown USB insertion emits INFO signal and weight 5, never CRITICAL."""
        signal_engine = SignalEngine()
        event = SecurityEvent.create(
            event_type=EventType.USB_INSERTED,
            title="USB Device Connected",
            description="Unknown USB inserted",
            source="usb_monitor",
            severity=EventSeverity.INFO,
            subject="USB Flash Drive",
            metadata={"device_id": "USB_0781_5583_ABCD", "trusted_status": "unknown", "is_storage": True}
        )
        signals = signal_engine.extract_signals_from_event(event)
        self.assertEqual(len(signals), 1)
        sig = signals[0]
        self.assertEqual(sig.signal_type, SignalType.UNKNOWN_USB_INSERTED)
        self.assertEqual(sig.weight, 5)
        self.assertEqual(sig.severity, "INFO")

    def test_17_safeguard_b_revoked_usb_generates_policy_warning(self):
        """Scenario 7: Revoked USB insertion emits POLICY_WARNING alert, not malware alert."""
        signal_engine = SignalEngine()
        scoring_engine = ThreatScoringEngine()
        store = ThreatStore(self.isolated_shield_dir / "threats.db")
        alert_engine = AlertEngine(threat_store=store, enable_toast=False)

        event = SecurityEvent.create(
            event_type=EventType.USB_INSERTED,
            title="USB Device Connected",
            description="Revoked USB inserted",
            source="usb_monitor",
            severity=EventSeverity.MEDIUM,
            subject="Untrusted Drive",
            metadata={"device_id": "USB_REVOKED_01", "trusted_status": "revoked", "is_storage": True}
        )
        signals = signal_engine.extract_signals_from_event(event)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].signal_type, SignalType.REVOKED_USB_CONNECTED)

        cluster = SignalCluster(
            cluster_id="usb_revoked_cluster",
            subject_type="device",
            subject_id="USB_REVOKED_01",
            subject_label="Untrusted Drive",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=signals
        )
        assessment = scoring_engine.evaluate_cluster(cluster)
        alert = alert_engine.process_assessment(assessment)
        self.assertIsNotNone(alert)
        self.assertEqual(alert.category, AlertCategory.POLICY_WARNING)
        self.assertIn("POLICY WARNING", alert.title)

    def test_18_safeguard_b_trusted_device_enrollment_audit_trail(self):
        """Scenario 8: Enrolling a device records full audit trail entry."""
        db_path = str(self.isolated_shield_dir / "audit_test.db")
        manager = TrustedDeviceManager(db_path=db_path)
        ok, msg, rec = manager.enroll_device("SYNTH_DEV_02", "Office Keyboard", enrolled_by="sec_admin")
        self.assertTrue(ok)
        audit = manager.get_audit_trail("SYNTH_DEV_02")
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["actor"], "sec_admin")
        self.assertEqual(audit[0]["action"], "ENROLL_TRUSTED")
        self.assertEqual(audit[0]["new_level"], "TRUSTED")

    def test_19_safeguard_b_trusted_device_revocation_audit_trail(self):
        """Scenario 9: Revoking a device records full audit trail entry."""
        db_path = str(self.isolated_shield_dir / "audit_test.db")
        manager = TrustedDeviceManager(db_path=db_path)
        manager.enroll_device("SYNTH_DEV_03", "Shared Mouse")
        ok, msg = manager.revoke_device("SYNTH_DEV_03", revoked_by="sec_admin", reason="Stolen hardware")
        self.assertTrue(ok)
        audit = manager.get_audit_trail("SYNTH_DEV_03")
        self.assertEqual(audit[0]["action"], "REVOKE_TRUST")
        self.assertEqual(audit[0]["new_level"], "REVOKED")
        self.assertEqual(audit[0]["reason"], "Stolen hardware")

    def test_20_safeguard_b_zero_os_driver_blocking(self):
        """Scenario 10: Pure logical state inside Shield with zero OS driver modification."""
        db_path = str(self.isolated_shield_dir / "logical_test.db")
        manager = TrustedDeviceManager(db_path=db_path)
        with patch("subprocess.run") as mock_sub:
            manager.enroll_device("SYNTH_04", "Safe Device")
            manager.revoke_device("SYNTH_04")
            mock_sub.assert_not_called()

    def test_21_safeguard_b_auth_and_csrf_required_for_enrollment(self):
        """Scenario 11: Unauthenticated enrollment requests fail closed with 401 or 403."""
        from server import app
        client = app.test_client()
        resp = client.post("/api/shield/devices/enroll", json={"device_id": "SYNTH_05", "name": "HackUSB"})
        self.assertIn(resp.status_code, [401, 403])

    def test_22_safeguard_b_auth_and_csrf_required_for_revocation(self):
        """Scenario 12: Unauthenticated revocation requests fail closed with 401 or 403."""
        from server import app
        client = app.test_client()
        resp = client.post("/api/shield/devices/revoke", json={"device_id": "SYNTH_05"})
        self.assertIn(resp.status_code, [401, 403])

    # =========================================================================
    # MULTI-SIGNAL THREAT CORRELATION & DETECTION
    # =========================================================================

    def test_23_correlation_process_and_startup_persistence(self):
        """Process launched from temp + unsigned + startup entry triggers +20 correlation bonus."""
        now = datetime.now(timezone.utc)
        sig_engine = SignalEngine()
        corr_engine = CorrelationEngine()
        scoring_engine = ThreatScoringEngine()

        ev_proc = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="Temp unsigned process",
            source="process_monitor",
            severity=EventSeverity.LOW,
            subject=r"C:\Users\User\AppData\Local\Temp\malware.exe",
            metadata={"exe": r"C:\Users\User\AppData\Local\Temp\malware.exe", "is_signed": False, "publisher": "Unknown"}
        )
        ev_start = SecurityEvent.create(
            event_type=EventType.STARTUP_ADDED,
            title="Startup Entry Added",
            description="Persistence entry",
            source="startup_monitor",
            severity=EventSeverity.LOW,
            subject="MalwareRun",
            metadata={"name": "MalwareRun", "command": r"C:\Users\User\AppData\Local\Temp\malware.exe"}
        )

        sigs = sig_engine.extract_signals_from_event(ev_proc) + sig_engine.extract_signals_from_event(ev_start)
        clusters = corr_engine.ingest_signals(sigs, current_time=now)
        self.assertEqual(len(clusters), 1, "Process and startup targeting same executable must correlate into 1 cluster")

        assessment = scoring_engine.evaluate_cluster(clusters[0])
        self.assertIn("+20 pts: Correlation bonus: Temp execution + unsigned binary + startup persistence", assessment.reasons)
        self.assertGreaterEqual(assessment.score, 60)
        self.assertEqual(assessment.evidence_semantic, EvidenceSemantic.CORRELATED_THREAT)

    def test_24_correlation_process_and_task_persistence(self):
        """Process launched from temp + unsigned + scheduled task triggers +20 correlation bonus."""
        now = datetime.now(timezone.utc)
        sig_engine = SignalEngine()
        corr_engine = CorrelationEngine()
        scoring_engine = ThreatScoringEngine()

        ev_proc = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="Temp unsigned process",
            source="process_monitor",
            severity=EventSeverity.LOW,
            subject=r"C:\Users\User\AppData\Local\Temp\updater.exe",
            metadata={"exe": r"C:\Users\User\AppData\Local\Temp\updater.exe", "is_signed": False}
        )
        ev_task = SecurityEvent.create(
            event_type=EventType.TASK_ADDED,
            title="Scheduled Task Added",
            description="Scheduled task persistence",
            source="task_monitor",
            severity=EventSeverity.MEDIUM,
            subject="SystemUpdater",
            metadata={"name": "SystemUpdater", "action_path": r"C:\Users\User\AppData\Local\Temp\updater.exe"}
        )

        sigs = sig_engine.extract_signals_from_event(ev_proc) + sig_engine.extract_signals_from_event(ev_task)
        clusters = corr_engine.ingest_signals(sigs, current_time=now)
        self.assertEqual(len(clusters), 1, "Process and task sharing action executable must correlate")

        assessment = scoring_engine.evaluate_cluster(clusters[0])
        self.assertTrue(any("scheduled task persistence" in r for r in assessment.reasons))
        self.assertEqual(assessment.evidence_semantic, EvidenceSemantic.CORRELATED_THREAT)

    def test_25_correlation_process_and_service_persistence(self):
        """Process launched from temp + service binpath change triggers +20 correlation bonus."""
        now = datetime.now(timezone.utc)
        sig_engine = SignalEngine()
        corr_engine = CorrelationEngine()
        scoring_engine = ThreatScoringEngine()

        ev_proc = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="Temp process",
            source="process_monitor",
            severity=EventSeverity.LOW,
            subject=r"C:\Users\User\AppData\Local\Temp\svc_payload.exe",
            metadata={"exe": r"C:\Users\User\AppData\Local\Temp\svc_payload.exe", "is_signed": False}
        )
        ev_svc = SecurityEvent.create(
            event_type=EventType.SERVICE_CHANGED,
            title="Windows Service Modified",
            description="Binary path modified",
            source="service_monitor",
            severity=EventSeverity.HIGH,
            subject="TestService",
            metadata={"name": "TestService", "binpath_changed": True},
            evidence={"new_binpath": r"C:\Users\User\AppData\Local\Temp\svc_payload.exe"}
        )

        sigs = sig_engine.extract_signals_from_event(ev_proc) + sig_engine.extract_signals_from_event(ev_svc)
        clusters = corr_engine.ingest_signals(sigs, current_time=now)
        self.assertEqual(len(clusters), 1)

        assessment = scoring_engine.evaluate_cluster(clusters[0])
        self.assertTrue(any("Windows service persistence" in r for r in assessment.reasons))

    def test_26_correlation_lockout_and_failed_logins(self):
        """Rapid failed logins + account lockout (4740) triggers +20 correlation bonus."""
        now = datetime.now(timezone.utc)
        sig_engine = SignalEngine()
        corr_engine = CorrelationEngine()
        scoring_engine = ThreatScoringEngine()

        ev_burst = SecurityEvent.create(
            event_type=EventType.REPEATED_LOGIN_FAILURES,
            title="Repeated Login Failures",
            description="5 failed logins",
            source="login_monitor",
            severity=EventSeverity.HIGH,
            subject="TargetUser",
            metadata={"account": "TargetUser", "failure_count": 5}
        )
        ev_lockout = SecurityEvent.create(
            event_type=EventType.LOGIN_FAILURE,
            title="Account Locked Out",
            description="User account TargetUser was locked out",
            source="login_monitor",
            severity=EventSeverity.MEDIUM,
            subject="TargetUser",
            metadata={"account": "TargetUser", "event_id": 4740, "is_lockout": True}
        )

        sigs = sig_engine.extract_signals_from_event(ev_burst) + sig_engine.extract_signals_from_event(ev_lockout)
        clusters = corr_engine.ingest_signals(sigs, current_time=now)
        self.assertEqual(len(clusters), 1)

        assessment = scoring_engine.evaluate_cluster(clusters[0])
        self.assertTrue(any("resulting in account lockout" in r for r in assessment.reasons))
        self.assertGreaterEqual(assessment.score, 65)

    def test_27_correlation_usb_followed_by_temp_execution(self):
        """USB insertion followed by temp execution within 10 min generates USB_LINKED_EXECUTION."""
        t0 = datetime.now(timezone.utc)
        sig_engine = SignalEngine()
        corr_engine = CorrelationEngine()

        ev_usb = SecurityEvent.create(
            event_type=EventType.USB_INSERTED,
            title="USB Inserted",
            description="External drive",
            source="usb_monitor",
            severity=EventSeverity.INFO,
            subject="Sandisk USB",
            metadata={"name": "Sandisk USB", "is_storage": True, "trusted_status": "unknown"},
            timestamp_utc=t0
        )
        ev_proc = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="Temp binary",
            source="process_monitor",
            severity=EventSeverity.LOW,
            subject=r"C:\Users\User\AppData\Local\Temp\payload.exe",
            metadata={"exe": r"C:\Users\User\AppData\Local\Temp\payload.exe", "is_signed": False},
            timestamp_utc=t0 + timedelta(seconds=120)
        )

        sigs = sig_engine.extract_signals_from_event(ev_usb) + sig_engine.extract_signals_from_event(ev_proc)
        clusters = corr_engine.ingest_signals(sigs, current_time=t0 + timedelta(seconds=120))
        proc_cluster = [c for c in clusters if c.subject_type == "process"][0]
        self.assertTrue(any(s.signal_type == "USB_LINKED_EXECUTION" for s in proc_cluster.signals))

    def test_28_correlation_out_of_order_timestamps(self):
        """Signals arriving out of chronological order safely update created/updated bounds."""
        t1 = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 10, 25, 12, 5, 0, tzinfo=timezone.utc)
        t0 = datetime(2026, 10, 25, 11, 55, 0, tzinfo=timezone.utc)

        cluster = SignalCluster(
            cluster_id="test_cluster",
            subject_type="process",
            subject_id=r"C:\test.exe",
            subject_label="test.exe",
            created_at_utc=t1,
            updated_at_utc=t1
        )
        # Add newer signal
        cluster.add_signal(SecuritySignal.create(
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id=r"C:\test.exe",
            description="temp",
            timestamp_utc=t2
        ))
        self.assertEqual(cluster.updated_at_utc, t2)

        # Add older signal (arrived out of order)
        cluster.add_signal(SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id=r"C:\test.exe",
            description="unsigned",
            timestamp_utc=t0
        ))
        self.assertEqual(cluster.created_at_utc, t0)
        self.assertEqual(cluster.updated_at_utc, t2)

    def test_29_correlation_replayed_event_deduplication(self):
        """Replayed identical signals do NOT double-count weights or inflate score."""
        scoring_engine = ThreatScoringEngine()
        sig = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="app.exe",
            description="unsigned",
            evidence_event_ids=["evt_001"]
        )
        cluster = SignalCluster(
            cluster_id="dedup_cluster",
            subject_type="process",
            subject_id="app.exe",
            subject_label="app.exe",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=[sig]
        )
        # Attempt to add exact duplicate signal (e.g. replayed event)
        dup_sig = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="app.exe",
            description="unsigned",
            evidence_event_ids=["evt_001"]
        )
        cluster.add_signal(dup_sig)
        self.assertEqual(len(cluster.signals), 1, "Duplicate replayed signal must be deduplicated")

        assessment = scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 10, "Score must not be inflated by replayed signals")

    # =========================================================================
    # DETERMINISTIC SCORING, BOUNDS & ALERTS
    # =========================================================================

    def test_30_scoring_bounds_strictly_clamped_0_to_100(self):
        """Threat scores are strictly clamped to [0, 100]."""
        scoring_engine = ThreatScoringEngine()
        signals = [
            SecuritySignal.create(SignalType.DEFENDER_SEVERE_THREAT, "HIGH", 40, "system", "host", "malware"),
            SecuritySignal.create(SignalType.DEFENDER_RTP_DISABLED, "HIGH", 25, "system", "host", "rtp off"),
            SecuritySignal.create(SignalType.DEFENDER_AV_DISABLED, "HIGH", 25, "system", "host", "av off"),
            SecuritySignal.create(SignalType.FIREWALL_DEGRADED, "LOW", 15, "system", "host", "fw off"),
            SecuritySignal.create(SignalType.REPEATED_LOGIN_FAILURES, "HIGH", 25, "system", "host", "logins"),
        ]
        cluster = SignalCluster(
            cluster_id="overflow_cluster",
            subject_type="system",
            subject_id="host",
            subject_label="Host System",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=signals
        )
        assessment = scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 100, "Score must be clamped to 100")
        self.assertEqual(assessment.level, ThreatLevel.CRITICAL)

    def test_31_scoring_confidence_degradation_on_collector_degraded(self):
        """Telemetry health warnings degrade confidence unless authoritative Defender is present."""
        scoring_engine = ThreatScoringEngine()
        signals = [
            SecuritySignal.create(SignalType.UNSIGNED_PROCESS, "LOW", 10, "process", "app.exe", "unsigned"),
            SecuritySignal.create(SignalType.TEMP_PATH_EXECUTION, "LOW", 15, "process", "app.exe", "temp"),
            SecuritySignal.create(SignalType.COLLECTOR_HEALTH_WARNING, "INFO", 5, "system", "task_monitor", "degraded"),
        ]
        cluster = SignalCluster(
            cluster_id="degraded_cluster",
            subject_type="process",
            subject_id="app.exe",
            subject_label="app.exe",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=signals
        )
        assessment = scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.confidence, ThreatConfidence.LOW, "Collector health warning must degrade confidence")

    def test_32_scoring_evidence_semantic_classification(self):
        """Authoritative Defender detection produces CONFIRMED_INCIDENT; heuristics do not."""
        scoring_engine = ThreatScoringEngine()

        # Heuristic only
        cluster_heur = SignalCluster(
            cluster_id="heur_cluster",
            subject_type="process",
            subject_id="app.exe",
            subject_label="app.exe",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=[SecuritySignal.create(SignalType.TEMP_PATH_EXECUTION, "LOW", 15, "process", "app.exe", "temp")]
        )
        ass_heur = scoring_engine.evaluate_cluster(cluster_heur)
        self.assertNotEqual(ass_heur.evidence_semantic, EvidenceSemantic.CONFIRMED_INCIDENT)

        # Authoritative Defender detection
        cluster_auth = SignalCluster(
            cluster_id="auth_cluster",
            subject_type="system",
            subject_id="host",
            subject_label="Defender Malware",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=[SecuritySignal.create(SignalType.DEFENDER_SEVERE_THREAT, "HIGH", 40, "system", "host", "malware")]
        )
        ass_auth = scoring_engine.evaluate_cluster(cluster_auth)
        self.assertEqual(ass_auth.evidence_semantic, EvidenceSemantic.CONFIRMED_INCIDENT)

    def test_33_scoring_false_positive_suppression(self):
        """Verified Microsoft binary in System32 produces zero signals."""
        signal_engine = SignalEngine()
        event = SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title="Process Started",
            description="System process",
            source="process_monitor",
            severity=EventSeverity.INFO,
            subject=r"C:\Windows\System32\svchost.exe",
            metadata={
                "name": "svchost.exe",
                "exe": r"C:\Windows\System32\svchost.exe",
                "is_signed": True,
                "publisher": "Microsoft Corporation"
            }
        )
        signals = signal_engine.extract_signals_from_event(event)
        self.assertEqual(len(signals), 0, "Known-safe signed Windows binaries must produce zero threat signals")

    def test_34_alert_lifecycle_deduplication_and_rate_limiting(self):
        """Repeated alerts within 5 min for same subject are deduplicated unless severity escalates."""
        store = ThreatStore(self.isolated_shield_dir / "rate_limit_test.db")
        alert_engine = AlertEngine(threat_store=store, enable_toast=False)

        cluster = SignalCluster(
            cluster_id="alert_rl_cluster",
            subject_type="process",
            subject_id=r"C:\malware.exe",
            subject_label="malware.exe",
            created_at_utc=datetime.now(timezone.utc),
            updated_at_utc=datetime.now(timezone.utc),
            signals=[
                SecuritySignal.create(SignalType.TEMP_PATH_EXECUTION, "LOW", 15, "process", r"C:\malware.exe", "temp"),
                SecuritySignal.create(SignalType.NEW_STARTUP_ENTRY, "LOW", 20, "startup", r"C:\malware.exe", "startup"),
                SecuritySignal.create(SignalType.UNSIGNED_PROCESS, "LOW", 10, "process", r"C:\malware.exe", "unsigned"),
            ]
        )
        scoring = ThreatScoringEngine()
        assessment_1 = scoring.evaluate_cluster(cluster) # Score ~65 (HIGH)

        # First alert created
        alert_1 = alert_engine.process_assessment(assessment_1)
        self.assertIsNotNone(alert_1)

        # Immediate second evaluation at same severity (HIGH) should be rate-limited
        alert_2 = alert_engine.process_assessment(assessment_1)
        self.assertIsNone(alert_2, "Duplicate alert at same severity must be rate-limited")

        # Third evaluation with escalated severity (CRITICAL) must bypass rate-limit
        cluster.signals.append(SecuritySignal.create(SignalType.DEFENDER_SEVERE_THREAT, "HIGH", 40, "system", r"C:\malware.exe", "defender"))
        assessment_esc = scoring.evaluate_cluster(cluster) # Score >= 80 (CRITICAL)
        alert_3 = alert_engine.process_assessment(assessment_esc)
        self.assertIsNotNone(alert_3, "Escalated severity alert must immediately bypass rate-limit")
        self.assertEqual(alert_3.level, ThreatLevel.CRITICAL)

    def test_35_alert_categories_differentiated(self):
        """Alerts properly categorized into THREAT, HEALTH_WARNING, POLICY_WARNING."""
        store = ThreatStore(self.isolated_shield_dir / "cats_test.db")
        alert_engine = AlertEngine(threat_store=store, enable_toast=False)
        scoring = ThreatScoringEngine()

        # 1. Threat alert
        cl_threat = SignalCluster("c1", "process", "bad.exe", "bad.exe", datetime.now(timezone.utc), datetime.now(timezone.utc), [
            SecuritySignal.create(SignalType.TEMP_PATH_EXECUTION, "LOW", 15, "process", "bad.exe", "temp"),
            SecuritySignal.create(SignalType.NEW_STARTUP_ENTRY, "LOW", 20, "startup", "bad.exe", "startup"),
            SecuritySignal.create(SignalType.UNSIGNED_PROCESS, "LOW", 10, "process", "bad.exe", "unsigned"),
        ])
        al_threat = alert_engine.process_assessment(scoring.evaluate_cluster(cl_threat))
        self.assertEqual(al_threat.category, AlertCategory.SECURITY_THREAT_ALERT)

        # 2. Policy warning
        cl_policy = SignalCluster("c2", "device", "USB_01", "USB_01", datetime.now(timezone.utc), datetime.now(timezone.utc), [
            SecuritySignal.create(SignalType.REVOKED_USB_CONNECTED, "MEDIUM", 20, "device", "USB_01", "revoked"),
            SecuritySignal.create(SignalType.REMOVABLE_MEDIA_EXECUTION, "LOW", 12, "process", "USB_01", "removable"),
            SecuritySignal.create(SignalType.TEMP_PATH_EXECUTION, "LOW", 15, "process", "USB_01", "temp"),
        ])
        al_policy = alert_engine.process_assessment(scoring.evaluate_cluster(cl_policy))
        self.assertEqual(al_policy.category, AlertCategory.POLICY_WARNING)


if __name__ == "__main__":
    unittest.main()
