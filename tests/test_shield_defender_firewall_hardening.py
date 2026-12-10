"""
NEXUS Shield — Phase 2.2 Defender & Firewall Telemetry Reliability, Status Accuracy,
Performance Hardening, and Concurrency Verification Test Suite.

Exhaustive isolated test coverage across:
- 10 Windows Defender test scenarios
- 10 Windows Firewall test scenarios
- 8 Concurrency, Security, Single-Flight, and Lifecycle test scenarios
"""

import concurrent.futures
import json
import os
import subprocess
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from core.system_protection.models import (
    DefenderStatus,
    FirewallProfileStatus,
    FirewallStatus,
    ProtectionTelemetryStatus,
    SecuritySnapshot,
    ShieldHealthState,
)
from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.threat_history import ThreatHistoryMonitor
from core.system_protection.service import SystemProtectionService

# Ensure unit tests exercise PowerShell collection and error handlers rather than live registry
os.environ["NEXUS_SHIELD_PREFER_REGISTRY"] = "0"


class TestDefenderTelemetryHardening(unittest.TestCase):
    """Exhaustive testing of Defender telemetry parsing, errors, and recovery."""

    def test_def_01_fully_enabled_status(self):
        """1. Fully enabled status: Defender AV and RTP enabled maps to ENABLED."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_payload = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": True,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": True,
            "IoavProtectionEnabled": True,
            "IsTamperProtected": True,
            "AMEngineVersion": "1.1.26090.9",
            "AntivirusSignatureVersion": "1.461.181.0",
            "AntivirusSignatureLastUpdated": datetime.now(timezone.utc).isoformat(),
            "QuickScanEndTime": datetime.now(timezone.utc).isoformat(),
            "FullScanEndTime": None
        }
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertTrue(status.antivirus_enabled)
        self.assertTrue(status.real_time_protection_enabled)
        self.assertEqual(status.engine_version, "1.1.26090.9")
        self.assertIsNotNone(status.collected_at)
        self.assertFalse(status.definitions_outdated)

    def test_def_02_real_time_protection_disabled(self):
        """2. Real-time protection disabled: AV True but RTP False maps to DISABLED."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_payload = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": False,
            "AntispywareEnabled": True
        }
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertTrue(status.antivirus_enabled)
        self.assertFalse(status.real_time_protection_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)

    def test_def_03_missing_powershell_module(self):
        """3. Missing PowerShell module: CommandNotFoundException maps to COLLECTION_ERROR, not DISABLED."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="The term 'Get-MpComputerStatus' is not recognized as the name of a cmdlet."
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("not recognized", status.error)
            self.assertNotEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)

    def test_def_04_access_denied(self):
        """4. Access denied: HRESULT 0x80070005 maps to COLLECTION_ERROR, never claiming DISABLED."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="Get-MpComputerStatus : Access is denied. (Exception from HRESULT: 0x80070005)"
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("Access is denied", status.error)

    def test_def_05_timeout(self):
        """5. Timeout: Subprocess timeout maps to COLLECTION_ERROR with duration tracked."""
        monitor = DefenderMonitor(timeout_sec=2.0, fallback_to_registry=False)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="powershell", timeout=2.0)):
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("timed out after 2.0s", status.error)

    def test_def_06_malformed_data(self):
        """6. Malformed data: Non-JSON / corrupt stream maps to COLLECTION_ERROR."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=0,
                stdout="<<XML MALFORMED STREAM>>>",
                stderr=""
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("Defender error", status.error)

    def test_def_07_missing_fields(self):
        """7. Missing fields: Partial dictionary handles None values safely without crashing."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_payload = {
            "AntivirusEnabled": None,
            "RealTimeProtectionEnabled": None
        }
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertIsNone(status.antivirus_enabled)
        self.assertIsNone(status.real_time_protection_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.UNKNOWN.value)

    def test_def_08_stale_cache_behavior(self):
        """8. Stale cache: Transient failure uses last good snapshot flagged as stale."""
        mock_good = DefenderStatus(
            available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True
        )
        mock_mon = MagicMock()
        mock_mon.timeout_sec = 1.0
        mock_mon.collect.return_value = mock_good

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED")

        service = SystemProtectionService(defender_monitor=mock_mon, firewall_monitor=mock_fw)
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertFalse(snap1.stale)

        # Induce transient failure
        mock_mon.collect.return_value = DefenderStatus(available=False, status="COLLECTION_ERROR", error="Timeout")
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.stale)
        self.assertTrue(snap2.defender.available)

    def test_def_09_another_antivirus_active(self):
        """9. Another AV active: PassiveMode / Antivirus disabled correctly captured as DISABLED."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_payload = {
            "AntivirusEnabled": False,
            "RealTimeProtectionEnabled": False,
            "AMRunningMode": "Passive Mode",
            "AntivirusSignatureVersion": "1.461.181.0"
        }
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertFalse(status.antivirus_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)

    def test_def_10_collector_recovery_after_failure(self):
        """10. Collector recovery: Service transitions from error back to healthy upon successful query."""
        mock_mon = MagicMock()
        mock_mon.timeout_sec = 1.0
        mock_mon.collect.return_value = DefenderStatus(available=False, status="COLLECTION_ERROR", error="Failed")

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        mock_fw.collect.return_value = FirewallStatus(available=False, status="COLLECTION_ERROR")

        service = SystemProtectionService(defender_monitor=mock_mon, firewall_monitor=mock_fw)
        snap_fail = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap_fail.status, "error")

        # Recover
        mock_mon.collect.return_value = DefenderStatus(available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True)
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True)
        snap_rec = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap_rec.status, "success")
        self.assertEqual(snap_rec.shield_state, ShieldHealthState.PROTECTED.value)


class TestFirewallTelemetryHardening(unittest.TestCase):
    """Exhaustive testing of Firewall profile parsing, independent profiles, and recovery."""

    def test_fw_01_all_profiles_enabled(self):
        """1. All profiles enabled: Domain, Private, Public enabled maps to ENABLED."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_payload = [
            {"Name": "Domain", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": "Private", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": "Public", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
        ]
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertTrue(status.domain_enabled)
        self.assertTrue(status.private_enabled)
        self.assertTrue(status.public_enabled)
        self.assertTrue(status.all_profiles_active)

    def test_fw_02_one_profile_disabled(self):
        """2. One profile disabled: Public disabled while others enabled maps to PARTIAL, never DISABLED."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_payload = [
            {"Name": "Domain", "Enabled": 1},
            {"Name": "Private", "Enabled": 1},
            {"Name": "Public", "Enabled": 0},
        ]
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertTrue(status.domain_enabled)
        self.assertTrue(status.private_enabled)
        self.assertFalse(status.public_enabled)
        self.assertFalse(status.all_profiles_active)
        self.assertTrue(status.any_profile_active)

    def test_fw_03_one_profile_unknown(self):
        """3. One profile unknown: Missing profile information preserves known states honestly."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_payload = [
            {"Name": "Domain", "Enabled": 1},
            {"Name": "Private", "Enabled": 1},
        ]
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertTrue(status.domain_enabled)
        self.assertTrue(status.private_enabled)
        self.assertIsNone(status.public_enabled)

    def test_fw_04_all_profiles_disabled(self):
        """4. All profiles disabled: Explicitly maps to DISABLED only when all three are False."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_payload = [
            {"Name": "Domain", "Enabled": 0},
            {"Name": "Private", "Enabled": 0},
            {"Name": "Public", "Enabled": 0},
        ]
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)
        self.assertFalse(status.any_profile_active)

    def test_fw_05_partial_response(self):
        """5. Partial response: Single dictionary rather than list parsed safely without exception."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_payload = {"Name": "Private", "Enabled": 1}
        status = monitor.collect(mock_output=mock_payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertTrue(status.private_enabled)

    def test_fw_06_access_denied(self):
        """6. Access denied: PowerShell non-zero exit maps to COLLECTION_ERROR, never DISABLED."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="Get-NetFirewallProfile : Access is denied."
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("Access is denied", status.error)

    def test_fw_07_timeout(self):
        """7. Timeout: Subprocess timeout maps to COLLECTION_ERROR."""
        monitor = FirewallMonitor(timeout_sec=2.0, fallback_to_registry=False)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="powershell", timeout=2.0)):
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("timed out after 2.0s", status.error)

    def test_fw_08_malformed_profile_data(self):
        """8. Malformed data: Non-JSON stream maps to COLLECTION_ERROR without crashing."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=0,
                stdout="INVALID JSON {}{}",
                stderr=""
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)

    def test_fw_09_stale_cache_fallback(self):
        """9. Stale cache: Transient failure uses last good firewall telemetry flagged stale."""
        mock_good_fw = FirewallStatus(
            available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True
        )
        mock_fw_mon = MagicMock()
        mock_fw_mon.timeout_sec = 1.0
        mock_fw_mon.collect.return_value = mock_good_fw

        mock_def_mon = MagicMock()
        mock_def_mon.timeout_sec = 1.0
        mock_def_mon.collect.return_value = DefenderStatus(available=True, status="ENABLED")

        service = SystemProtectionService(defender_monitor=mock_def_mon, firewall_monitor=mock_fw_mon)
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertFalse(snap1.stale)

        mock_fw_mon.collect.return_value = FirewallStatus(available=False, status="COLLECTION_ERROR")
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.stale)
        self.assertTrue(snap2.firewall.available)

    def test_fw_10_collector_recovery(self):
        """10. Collector recovery: Recovers to full status when valid telemetry returns."""
        mock_fw_mon = MagicMock()
        mock_fw_mon.timeout_sec = 1.0
        mock_fw_mon.collect.return_value = FirewallStatus(available=False, status="COLLECTION_ERROR")

        mock_def_mon = MagicMock()
        mock_def_mon.timeout_sec = 1.0
        mock_def_mon.collect.return_value = DefenderStatus(available=True, status="ENABLED")

        service = SystemProtectionService(defender_monitor=mock_def_mon, firewall_monitor=mock_fw_mon)
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap1.status, "partial")

        # Recover
        mock_fw_mon.collect.return_value = FirewallStatus(
            available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True
        )
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap2.status, "success")
        self.assertTrue(snap2.firewall.available)


class TestConcurrencyAndSecurityControls(unittest.TestCase):
    """Exhaustive testing of single-flight coordination, caching, security boundaries, and lifecycle."""

    def test_conc_01_single_flight_stampede_protection(self):
        """1. Single-flight: Multiple concurrent refresh calls execute only ONE underlying collection."""
        call_count = 0
        call_lock = threading.Lock()

        def slow_def_collect(**kwargs):
            nonlocal call_count
            with call_lock:
                call_count += 1
            time.sleep(0.6)
            return DefenderStatus(available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True)

        mock_def = MagicMock()
        mock_def.timeout_sec = 2.0
        mock_def.collect.side_effect = slow_def_collect

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 2.0
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True)

        mock_th = MagicMock()
        mock_th.timeout_sec = 2.0
        mock_th.collect.return_value = []

        service = SystemProtectionService(defender_monitor=mock_def, firewall_monitor=mock_fw, threat_history=mock_th)

        # Launch 5 concurrent threads requesting force_refresh simultaneously
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(service.get_security_snapshot, force_refresh=True) for _ in range(5)]
            results = [f.result() for f in futures]

        self.assertEqual(len(results), 5)
        for res in results:
            self.assertEqual(res.status, "success")
            self.assertTrue(res.defender.available)

        # Due to single-flight coordination, underlying collector should have been called only once!
        self.assertEqual(call_count, 1)

    def test_conc_02_bounded_refresh_requests(self):
        """2. Bounded refresh: Rapid repeated calls disclose cache and age without subprocess spawning."""
        mock_def = MagicMock()
        mock_def.timeout_sec = 1.0
        mock_def.collect.return_value = DefenderStatus(available=True, status="ENABLED")

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED")

        service = SystemProtectionService(
            defender_monitor=mock_def,
            firewall_monitor=mock_fw,
            min_refresh_interval_sec=2.0
        )

        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertFalse(snap1.cache_hit)

        # Immediate follow-up force_refresh returns cached with rate_limited flag
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.cache_hit)
        self.assertTrue(snap2.timings_ms.get("rate_limited", False))

    def test_conc_03_telemetry_timestamps_and_provenance(self):
        """3. Provenance: Results contain collected_at, data source, and cache age seconds."""
        mock_def = DefenderStatus(
            available=True,
            status="ENABLED",
            source="windows_registry",
            collected_at="2026-10-25T12:00:00Z"
        )
        mock_fw = FirewallStatus(
            available=True,
            status="ENABLED",
            source="windows_registry",
            collected_at="2026-10-25T12:00:00Z"
        )
        mock_def_mon = MagicMock(timeout_sec=1.0)
        mock_def_mon.collect.return_value = mock_def
        mock_fw_mon = MagicMock(timeout_sec=1.0)
        mock_fw_mon.collect.return_value = mock_fw

        service = SystemProtectionService(defender_monitor=mock_def_mon, firewall_monitor=mock_fw_mon)
        snap = service.get_security_snapshot(force_refresh=True)

        d_dict = snap.defender.to_dict()
        fw_dict = snap.firewall.to_dict()

        self.assertEqual(d_dict["source"], "windows_registry")
        self.assertEqual(d_dict["collected_at"], "2026-10-25T12:00:00Z")
        self.assertEqual(fw_dict["source"], "windows_registry")
        self.assertEqual(fw_dict["collected_at"], "2026-10-25T12:00:00Z")

    def test_conc_04_no_arbitrary_shell_injection(self):
        """4. Security: PowerShell commands are static constant strings with zero string formatting."""
        from core.system_protection.defender_monitor import DEFENDER_PS_COMMAND
        from core.system_protection.firewall_monitor import FIREWALL_PS_COMMAND
        from core.system_protection.threat_history import THREAT_PS_COMMAND

        for cmd in (DEFENDER_PS_COMMAND, FIREWALL_PS_COMMAND, THREAT_PS_COMMAND):
            self.assertNotIn("%", cmd)
            self.assertNotIn("{}", cmd)
            self.assertNotIn("$args", cmd)
            self.assertNotIn("Invoke-Expression", cmd)
            self.assertNotIn("iex", cmd.lower())

    def test_conc_05_resilient_registry_fallback_flag(self):
        """5. Fallback channel: Testing fallback_to_registry=True when PowerShell fails."""
        monitor = DefenderMonitor(fallback_to_registry=True)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="CimException: Access to a CIM resource was not available"
            )
            # When fallback is enabled and we mock the internal _collect_from_registry
            with patch.object(monitor, "_collect_from_registry") as mock_reg:
                mock_reg.return_value = DefenderStatus(
                    available=True, status="ENABLED", source="windows_registry"
                )
                res = monitor.collect()
                self.assertTrue(res.available)
                self.assertEqual(res.source, "windows_registry")
                mock_reg.assert_called_once()

    def test_def_powershell_json_array_unwrap(self):
        """Defender hardening: unwrap array output from PowerShell ConvertTo-Json."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=0,
                stdout='[{"AntivirusEnabled": true, "RealTimeProtectionEnabled": true, "AMEngineVersion": "1.1.24000.1"}]',
                stderr=""
            )
            status = monitor.collect()
            self.assertTrue(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
            self.assertTrue(status.antivirus_enabled)
            self.assertEqual(status.engine_version, "1.1.24000.1")

    def test_def_powershell_bom_and_noise_extraction(self):
        """Defender hardening: strips UTF-8 BOM and extracts JSON from noisy PowerShell stdout."""
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=0,
                stdout='\ufeffVERBOSE: Connecting to WMI provider...\n{"AntivirusEnabled": true, "RealTimeProtectionEnabled": true}\nVERBOSE: Done.',
                stderr=""
            )
            status = monitor.collect()
            self.assertTrue(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)

    def test_def_adaptive_cim_backoff(self):
        """Defender hardening: adaptive CIM error backoff prevents repeated doomed subprocess calls."""
        monitor = DefenderMonitor(fallback_to_registry=True, cim_backoff_sec=60.0)
        with patch("subprocess.run") as mock_run, patch.object(monitor, "_collect_from_registry") as mock_reg:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="CimException: Access to a CIM resource was not available to the client. (0x80070005)"
            )
            mock_reg.return_value = DefenderStatus(available=True, status="UNKNOWN", source="windows_registry")

            # First call: triggers subprocess, detects CIM error, records backoff timestamp
            res1 = monitor.collect()
            self.assertEqual(mock_run.call_count, 1)
            self.assertEqual(mock_reg.call_count, 1)

            # Second call: within backoff window, immediately invokes registry fallback without subprocess.run
            res2 = monitor.collect()
            self.assertEqual(mock_run.call_count, 1)  # Subprocess was NOT called again!
            self.assertEqual(mock_reg.call_count, 2)

            # Third call with force_live=True: bypasses backoff and re-probes subprocess
            res3 = monitor.collect(force_live=True)
            self.assertEqual(mock_run.call_count, 2)
            self.assertEqual(mock_reg.call_count, 3)

    def test_fw_powershell_numeric_profile_enums_and_actions(self):
        """Firewall hardening: maps numeric profile IDs (1, 2, 4) and integer action codes."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        payload = [
            {"Name": 1, "Enabled": True, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": 2, "Enabled": True, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": 4, "Enabled": True, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
        ]
        status = monitor.collect(mock_output=payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertEqual(len(status.profiles), 3)
        self.assertEqual(status.profiles[0].profile, "Domain")
        self.assertEqual(status.profiles[0].default_inbound_action, "Block")
        self.assertEqual(status.profiles[0].default_outbound_action, "Allow")
        self.assertEqual(status.profiles[1].profile, "Private")
        self.assertEqual(status.profiles[2].profile, "Public")

    def test_fw_powershell_case_variants(self):
        """Firewall hardening: normalizes lowercase strings for profiles and actions."""
        monitor = FirewallMonitor(fallback_to_registry=False)
        payload = [
            {"Name": "domain", "Enabled": True, "DefaultInboundAction": "block", "DefaultOutboundAction": "allow"},
            {"Name": "private", "Enabled": True, "DefaultInboundAction": "block", "DefaultOutboundAction": "allow"},
            {"Name": "public", "Enabled": True, "DefaultInboundAction": "block", "DefaultOutboundAction": "allow"},
        ]
        status = monitor.collect(mock_output=payload)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertEqual(status.profiles[0].profile, "Domain")
        self.assertEqual(status.profiles[0].default_inbound_action, "Block")
        self.assertEqual(status.profiles[0].default_outbound_action, "Allow")

    def test_fw_adaptive_cim_backoff(self):
        """Firewall hardening: adaptive CIM backoff prevents repeated doomed subprocess calls."""
        monitor = FirewallMonitor(fallback_to_registry=True, cim_backoff_sec=60.0)
        with patch("subprocess.run") as mock_run, patch.object(monitor, "_collect_from_registry") as mock_reg:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="CimException: Access to a CIM resource was not available to the client."
            )
            mock_reg.return_value = FirewallStatus(available=True, status="UNKNOWN", source="windows_registry")

            # First call: triggers subprocess, detects CIM error, records backoff timestamp
            res1 = monitor.collect()
            self.assertEqual(mock_run.call_count, 1)
            self.assertEqual(mock_reg.call_count, 1)

            # Second call: within backoff window, directly uses registry fallback
            res2 = monitor.collect()
            self.assertEqual(mock_run.call_count, 1)
            self.assertEqual(mock_reg.call_count, 2)

            # Third call with force_live=True: re-probes subprocess
            res3 = monitor.collect(force_live=True)
            self.assertEqual(mock_run.call_count, 2)
            self.assertEqual(mock_reg.call_count, 3)

    def test_threat_adaptive_cim_backoff(self):
        """Threat history hardening: adaptive CIM backoff returns empty list without subprocess call."""
        monitor = ThreatHistoryMonitor(cim_backoff_sec=60.0)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="Get-MpThreatDetection : Access is denied. (Exception from HRESULT: 0x80070005)"
            )
            # First call invokes subprocess and sets backoff
            res1 = monitor.collect()
            self.assertEqual(res1, [])
            self.assertEqual(mock_run.call_count, 1)

            # Second call within backoff skips subprocess entirely
            res2 = monitor.collect()
            self.assertEqual(res2, [])
            self.assertEqual(mock_run.call_count, 1)

            # Third call with force_live=True re-probes subprocess
            res3 = monitor.collect(force_live=True)
            self.assertEqual(res3, [])
            self.assertEqual(mock_run.call_count, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
