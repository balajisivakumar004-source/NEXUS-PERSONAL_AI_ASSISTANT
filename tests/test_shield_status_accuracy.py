"""
NEXUS Shield — Security Status Accuracy & Telemetry Integrity Test Suite

Tests accurate Windows security telemetry collection, parsing, health evaluation,
and explainability across:
1. All protection enabled
2. Antivirus disabled
3. Real-time protection disabled
4. One firewall profile disabled
5. Missing PowerShell data
6. Permission denied / non-zero exit code
7. Malformed PowerShell output / JSON parse error
8. Stale cached responses and timeouts
"""

import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import subprocess

from core.system_protection.models import (
    DefenderStatus,
    FirewallStatus,
    FirewallProfileStatus,
    ProtectionTelemetryStatus,
    ShieldHealthState,
    ShieldHealthEvaluation,
    SecuritySnapshot,
)
from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.security_health import SecurityHealthEvaluator
from core.system_protection.service import SystemProtectionService
from core.system_protection.intelligence.evidence_retriever import EvidenceRetriever
from core.system_protection.intelligence.explanation_engine import ExplanationEngine
from core.system_protection.intelligence.security_context import SecurityContext

# Ensure unit tests exercise PowerShell collection and error handlers rather than live registry
os.environ["NEXUS_SHIELD_PREFER_REGISTRY"] = "0"


class TestShieldStatusAccuracy(unittest.TestCase):
    """Unit tests for Windows security status accuracy bug fix."""

    # -------------------------------------------------------------------------
    # SCENARIO 1: ALL PROTECTION ENABLED
    # -------------------------------------------------------------------------
    def test_01_all_protection_enabled(self):
        """When all Defender and Firewall components are active, status is ENABLED and score is 100."""
        def_monitor = DefenderMonitor()
        mock_def = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": True,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": True,
            "IoavProtectionEnabled": True,
            "IsTamperProtected": True,
            "AMEngineVersion": "1.1.26090.9",
            "AntivirusSignatureVersion": "1.461.145.0",
            "AntivirusSignatureLastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        def_status = def_monitor.collect(mock_output=mock_def)
        self.assertTrue(def_status.available)
        self.assertTrue(def_status.antivirus_enabled)
        self.assertTrue(def_status.real_time_protection_enabled)
        self.assertEqual(def_status.status, ProtectionTelemetryStatus.ENABLED.value)

        fw_monitor = FirewallMonitor()
        mock_fw = [
            {"Name": "Domain", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 0},
            {"Name": "Private", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 0},
            {"Name": "Public", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 0},
        ]
        fw_status = fw_monitor.collect(mock_output=mock_fw)
        self.assertTrue(fw_status.available)
        self.assertTrue(fw_status.all_profiles_active)
        self.assertEqual(fw_status.status, ProtectionTelemetryStatus.ENABLED.value)

        eval_res = SecurityHealthEvaluator.evaluate(defender=def_status, firewall=fw_status, threats=[])
        self.assertEqual(eval_res.state, ShieldHealthState.PROTECTED.value)
        self.assertEqual(eval_res.score, 100)
        self.assertEqual(len(eval_res.deductions), 0)

    # -------------------------------------------------------------------------
    # SCENARIO 2: ANTIVIRUS DISABLED
    # -------------------------------------------------------------------------
    def test_02_antivirus_disabled(self):
        """When Antivirus engine is explicitly disabled, status is DISABLED and health drops to AT_RISK."""
        def_monitor = DefenderMonitor()
        mock_def = {
            "AntivirusEnabled": False,
            "RealTimeProtectionEnabled": True,
        }
        def_status = def_monitor.collect(mock_output=mock_def)
        self.assertTrue(def_status.available)
        self.assertFalse(def_status.antivirus_enabled)
        self.assertEqual(def_status.status, ProtectionTelemetryStatus.DISABLED.value)

        eval_res = SecurityHealthEvaluator.evaluate(defender=def_status, firewall=None, threats=[])
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any("antivirus" in d.category for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # SCENARIO 3: REAL-TIME PROTECTION DISABLED
    # -------------------------------------------------------------------------
    def test_03_real_time_protection_disabled(self):
        """When Real-Time Protection is explicitly False, status is DISABLED and health drops to AT_RISK."""
        def_monitor = DefenderMonitor()
        mock_def = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": False,
        }
        def_status = def_monitor.collect(mock_output=mock_def)
        self.assertTrue(def_status.available)
        self.assertFalse(def_status.real_time_protection_enabled)
        self.assertEqual(def_status.status, ProtectionTelemetryStatus.DISABLED.value)

        eval_res = SecurityHealthEvaluator.evaluate(defender=def_status, firewall=None, threats=[])
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any(d.reason == "Real-time protection is disabled" for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # SCENARIO 4: ONE FIREWALL PROFILE DISABLED
    # -------------------------------------------------------------------------
    def test_04_one_firewall_profile_disabled(self):
        """When Public firewall profile is False, status is PARTIAL and deduction is itemized."""
        fw_monitor = FirewallMonitor()
        mock_fw = [
            {"Name": "Domain", "Enabled": 1},
            {"Name": "Private", "Enabled": 1},
            {"Name": "Public", "Enabled": 0},
        ]
        fw_status = fw_monitor.collect(mock_output=mock_fw)
        self.assertTrue(fw_status.available)
        self.assertFalse(fw_status.all_profiles_active)
        self.assertTrue(fw_status.any_profile_active)
        self.assertEqual(fw_status.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertFalse(fw_status.public_enabled)
        self.assertTrue(fw_status.private_enabled)
        self.assertTrue(fw_status.domain_enabled)

        eval_res = SecurityHealthEvaluator.evaluate(defender=None, firewall=fw_status, threats=[])
        self.assertTrue(any("Public network firewall is disabled" in d.reason for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # SCENARIO 5: MISSING POWERSHELL DATA
    # -------------------------------------------------------------------------
    def test_05_missing_powershell_data(self):
        """When PowerShell cmdlet returns empty output, status is UNKNOWN rather than claiming disabled."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"], returncode=0, stdout="", stderr=""
            )
            def_monitor = DefenderMonitor()
            status = def_monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.UNKNOWN.value)
            self.assertIsNone(status.antivirus_enabled)
            self.assertIsNone(status.real_time_protection_enabled)
            self.assertIn("empty output", status.error.lower())

            fw_monitor = FirewallMonitor()
            fw_status = fw_monitor.collect()
            self.assertFalse(fw_status.available)
            self.assertEqual(fw_status.status, ProtectionTelemetryStatus.UNKNOWN.value)
            self.assertIsNone(fw_status.domain_enabled)

    # -------------------------------------------------------------------------
    # SCENARIO 6: PERMISSION DENIED / NON-ZERO EXIT CODE
    # -------------------------------------------------------------------------
    def test_06_permission_denied_non_zero_exit(self):
        """When PowerShell query fails with Access Denied or exit code != 0, status is COLLECTION_ERROR."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=1,
                stdout="",
                stderr="Get-MpComputerStatus : Access is denied. (Exception from HRESULT: 0x80070005)"
            )
            def_monitor = DefenderMonitor()
            status = def_monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("Access is denied", status.error)

            # Health evaluation does not deduct under "antivirus" as if protection was turned off
            eval_res = SecurityHealthEvaluator.evaluate(defender=status, firewall=None, threats=[])
            self.assertTrue(any(d.category == "telemetry" for d in eval_res.deductions))
            self.assertFalse(any(d.reason == "Real-time protection is disabled" for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # SCENARIO 7: MALFORMED POWERSHELL OUTPUT / JSON PARSE ERROR
    # -------------------------------------------------------------------------
    def test_07_malformed_powershell_output(self):
        """When PowerShell returns corrupt or non-JSON output, status is COLLECTION_ERROR."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["powershell"],
                returncode=0,
                stdout="CLIXML <Objs Version='1.1.0.1'>corrupted stream...",
                stderr=""
            )
            def_monitor = DefenderMonitor()
            status = def_monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("Defender error", status.error)

    # -------------------------------------------------------------------------
    # SCENARIO 8: TIMEOUT AND CACHE FALLBACK
    # -------------------------------------------------------------------------
    def test_08_timeout_and_stale_cache_fallback(self):
        """Subprocess timeout sets COLLECTION_ERROR without claiming protection is disabled."""
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="powershell", timeout=15.0)):
            def_monitor = DefenderMonitor(timeout_sec=15.0)
            status = def_monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("timed out after 15.0s", status.error)

            fw_monitor = FirewallMonitor(timeout_sec=15.0)
            fw_status = fw_monitor.collect()
            self.assertFalse(fw_status.available)
            self.assertEqual(fw_status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)

        # Test SystemProtectionService caching and fallback
        mock_good_def = DefenderStatus(
            available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True
        )
        mock_good_fw = FirewallStatus(
            available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True
        )

        mock_def_mon = MagicMock()
        mock_def_mon.timeout_sec = 1.0
        mock_def_mon.collect.return_value = mock_good_def

        mock_fw_mon = MagicMock()
        mock_fw_mon.timeout_sec = 1.0
        mock_fw_mon.collect.return_value = mock_good_fw

        mock_threat_mon = MagicMock()
        mock_threat_mon.timeout_sec = 1.0
        mock_threat_mon.collect.return_value = []

        service = SystemProtectionService(
            defender_monitor=mock_def_mon,
            firewall_monitor=mock_fw_mon,
            threat_history=mock_threat_mon
        )

        # 1. First query succeeds and caches good telemetry
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap1.status, "success")
        self.assertFalse(snap1.stale)
        self.assertEqual(snap1.shield_score, 100)

        # 2. Subsequent transient failure in Defender triggers last-good fallback
        mock_def_mon.collect.return_value = DefenderStatus(
            available=False, status="COLLECTION_ERROR", error="Query timed out"
        )
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.stale)
        self.assertTrue(snap2.defender.available)
        self.assertEqual(snap2.defender.antivirus_enabled, True)

    # -------------------------------------------------------------------------
    # SCENARIO 9: AI EXPLANATION ENGINE & EVIDENCE RETRIEVER ACCURACY
    # -------------------------------------------------------------------------
    def test_09_explanation_engine_accuracy(self):
        """Verify ExplanationEngine reports Active rather than Inactive/Degraded when telemetry is healthy."""
        mock_def = DefenderStatus(
            available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True
        )
        mock_fw = FirewallStatus(
            available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True
        )

        mock_service = MagicMock()
        mock_service.get_security_snapshot.return_value = SecuritySnapshot(
            status="success",
            shield_state="PROTECTED",
            shield_score=100,
            defender=mock_def,
            firewall=mock_fw,
            recent_threats=[]
        )

        retriever = EvidenceRetriever(protection_service=mock_service)
        engine = ExplanationEngine(retriever=retriever)

        ctx = SecurityContext()
        explanation = engine.explain("What is the current security status?", context=ctx)
        ans = explanation.answer

        self.assertIn("Windows Defender Antivirus: Active", ans)
        self.assertIn("Real-Time Protection: Active", ans)
        self.assertIn("Windows Firewall: Active", ans)
        self.assertNotIn("Inactive/Degraded", ans)
        self.assertNotIn("Disabled", ans)
        self.assertNotIn("Degraded", ans)

    def test_10_explanation_engine_reports_unknown_on_telemetry_failure(self):
        """When telemetry query times out, explanation engine reports Unknown, never Disabled."""
        mock_def = DefenderStatus(
            available=False, status="COLLECTION_ERROR", error="Defender query timed out after 15.0s"
        )
        mock_fw = FirewallStatus(
            available=False, status="COLLECTION_ERROR", error="Firewall query timed out after 15.0s"
        )

        mock_service = MagicMock()
        mock_service.get_security_snapshot.return_value = SecuritySnapshot(
            status="error",
            shield_state="UNKNOWN",
            shield_score=0,
            defender=mock_def,
            firewall=mock_fw,
            recent_threats=[]
        )

        retriever = EvidenceRetriever(protection_service=mock_service)
        engine = ExplanationEngine(retriever=retriever)

        ctx = SecurityContext()
        explanation = engine.explain("What is the current security status?", context=ctx)
        ans = explanation.answer

        self.assertIn("Unknown", ans)
        self.assertNotIn("Real-Time Protection: Disabled", ans)
        self.assertNotIn("Windows Defender Antivirus: Inactive/Degraded", ans)


if __name__ == "__main__":
    unittest.main(verbosity=2)
