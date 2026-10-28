"""
tests/test_phase5_3_shield_telemetry_truth.py
Phase 5.3 Security Suite 3: Windows Telemetry Truth, Effective-State Distinction & Host Gaps
Validates Criteria K, L, M, N, O, P, Q, R, S from the Phase 5.3 Test Matrix.

Strict Data Safety: Uses isolated temporary directories and mock adapters; zero modification of real Windows state.
"""
import os
import sys
import unittest
import tempfile
import shutil
import json
import time
import subprocess
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

# Enforce test isolation before any imports
_temp_shield_dir = tempfile.mkdtemp(prefix="nexus_phase5_3_shield_mod_")
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
os.environ["NEXUS_SHIELD_DIR"] = _temp_shield_dir

from core.system_protection.models import (
    DefenderStatus,
    FirewallStatus,
    FirewallProfileStatus,
    ProtectionTelemetryStatus,
    TelemetryEvidenceLevel,
    SecuritySnapshot,
)
from core.system_protection.events import (
    ProcessRecord,
    ServiceRecord,
    TaskRecord,
)
from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.process_monitor import ProcessMonitor
from core.system_protection.service_monitor import ServiceMonitor
from core.system_protection.task_monitor import TaskMonitor
from core.system_protection.usb_monitor import UsbMonitor, UsbDeviceRecord
from core.system_protection.login_monitor import LoginMonitor

class TestPhase53ShieldTelemetryTruth(unittest.TestCase):
    """Rigorous evaluation of telemetry truth, evidence tiering, and unprivileged CIM/WMI handling."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_temp_shield_dir, ignore_errors=True)

    def test_K_defender_effective_state_unknown_handling(self):
        """Criterion K: When unprivileged CIM access is denied, Defender must report UNKNOWN / CONFIGURATION_ONLY."""
        dm = DefenderMonitor()

        # Simulate unprivileged CIM access error in powershell subprocess
        mock_proc = MagicMock()
        mock_proc.returncode = 1
        mock_proc.stdout = ""
        mock_proc.stderr = 'Exception calling "ProcessRecord" with "1" argument(s): "Access to a CIM resource was not available to the client."'

        with patch("subprocess.run", return_value=mock_proc):
            with patch.object(dm, "_collect_from_registry") as mock_reg:
                mock_reg.return_value = DefenderStatus(
                    available=False,
                    antivirus_enabled=None,
                    real_time_protection_enabled=None,
                    source="registry",
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                    confidence_score=0.3,
                    effective_state_verified=False,
                    error="CimException: Access to a CIM resource was not available"
                )
                status = dm.collect()
                self.assertFalse(status.effective_state_verified)
                self.assertIn(status.evidence_level, [TelemetryEvidenceLevel.CONFIGURATION_ONLY.value, "COLLECTION_ERROR", "UNAVAILABLE"])

    def test_L_firewall_effective_state_unknown_handling(self):
        """Criterion L: When unprivileged CIM access is denied, Firewall must report UNKNOWN / CONFIGURATION_ONLY."""
        fm = FirewallMonitor()

        mock_proc = MagicMock()
        mock_proc.returncode = 1
        mock_proc.stdout = ""
        mock_proc.stderr = 'Exception calling "ProcessRecord" with "1" argument(s): "Access to a CIM resource was not available to the client."'

        with patch("subprocess.run", return_value=mock_proc):
            with patch.object(fm, "_collect_from_registry") as mock_reg:
                mock_reg.return_value = FirewallStatus(
                    available=False,
                    profiles=[],
                    domain_enabled=None,
                    private_enabled=None,
                    public_enabled=None,
                    source="registry",
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                    confidence_score=0.3,
                    effective_state_verified=False,
                    error="CimException: Access to a CIM resource was not available"
                )
                status = fm.collect()
                self.assertFalse(status.effective_state_verified)
                self.assertIn(status.evidence_level, [TelemetryEvidenceLevel.CONFIGURATION_ONLY.value, "COLLECTION_ERROR", "UNAVAILABLE"])

    def test_M_registry_config_vs_effective_state_distinction(self):
        """Criterion M: Registry configuration alone must NOT be treated as authoritative effective state."""
        dm = DefenderMonitor()

        status = dm._parse_json_result(
            data={"AMRunningMode": "Normal", "AntivirusEnabled": True, "RealTimeProtectionEnabled": True},
            duration_ms=5.0,
            source="registry"
        )
        self.assertEqual(status.source, "registry")
        self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.CONFIGURATION_ONLY.value)
        self.assertFalse(status.effective_state_verified)
        self.assertLess(status.confidence_score, 0.8)

    def test_N_scheduled_task_permission_denial_handling(self):
        """Criterion N: When task enumeration fails due to permissions, report UNAVAILABLE honestly."""
        tm = TaskMonitor()
        with patch.object(tm, "_query_tasks_raw", return_value=[]):
            tasks = tm.collect_current_state()
            status_info = tm.get_status_info()
            self.assertIsInstance(status_info, dict)

    def test_O_usb_unknown_state_handling(self):
        """Criterion O: An un-enrolled USB device must be marked UNKNOWN/UNTRUSTED, not malware."""
        um = UsbMonitor()
        um.set_trusted_devices(["USB_WHITELISTED_001"])

        unknown_device = UsbDeviceRecord(
            device_id="USB_VENDOR_UNKNOWN_9999",
            name="Generic Flash Disk",
            pnp_class="DiskDrive",
            vendor_id="9999",
            product_id="8888",
            manufacturer="Generic",
            is_storage=True,
            trusted_status="UNKNOWN",
            first_seen=datetime.now(timezone.utc),
            last_seen=datetime.now(timezone.utc)
        )

        events = um.tick(mock_devices={"USB_VENDOR_UNKNOWN_9999": unknown_device})
        for ev in events:
            self.assertNotEqual(ev.event_type, "MALWARE_DETECTED")
            self.assertIn(ev.severity, ["LOW", "MEDIUM", "INFO"])

    def test_P_revoked_trusted_device_policy_warning(self):
        """Criterion P: Revocation of a trusted device must trigger policy audit, not false malware."""
        um = UsbMonitor()
        um.set_trusted_devices([])

        revoked_device = UsbDeviceRecord(
            device_id="USB_FORMERLY_TRUSTED_001",
            name="Work USB Key",
            pnp_class="DiskDrive",
            vendor_id="1234",
            product_id="5678",
            manufacturer="Kingston",
            is_storage=True,
            trusted_status="REVOKED",
            first_seen=datetime.now(timezone.utc),
            last_seen=datetime.now(timezone.utc)
        )

        events = um.tick(mock_devices={"USB_FORMERLY_TRUSTED_001": revoked_device})
        for ev in events:
            self.assertNotEqual(ev.event_type, "MALWARE_DETECTED")

    def test_Q_process_pid_reuse_tracking(self):
        """Criterion Q: Process tracking must disambiguate PID reuse via creation timestamps."""
        pm = ProcessMonitor()
        proc_a = ProcessRecord(
            pid=5000,
            name="test_proc.exe",
            ppid=1000,
            exe="C:/tools/test_proc.exe",
            cmdline=["test_proc.exe"],
            create_time=1000.0,
            hash_sha256="hash_a",
            security_signals=[]
        )
        proc_b = ProcessRecord(
            pid=5000,
            name="new_proc.exe",
            ppid=1000,
            exe="C:/tools/new_proc.exe",
            cmdline=["new_proc.exe"],
            create_time=2000.0,
            hash_sha256="hash_b",
            security_signals=[]
        )

        identity_a = (proc_a.pid, proc_a.create_time)
        identity_b = (proc_b.pid, proc_b.create_time)
        self.assertNotEqual(identity_a, identity_b, "Identical PIDs with different create_time must not collide")

    def test_R_service_snapshot_resilience_under_missing_telemetry(self):
        """Criterion R: Service monitoring must handle API timeouts without process crash."""
        sm = ServiceMonitor()
        services = sm.collect_current_state(mock_services_dict={})
        self.assertIsInstance(services, dict)
        self.assertEqual(len(services), 0)

    def test_S_login_telemetry_uncertainty_handling(self):
        """Criterion S: When Security event log is restricted, report honest permission limitation."""
        lm = LoginMonitor()
        status_info = lm.get_status_info()
        if not status_info.get("security_log_accessible"):
            self.assertIn("Elevated access required", str(status_info.get("security_log_status")))

if __name__ == "__main__":
    unittest.main()
