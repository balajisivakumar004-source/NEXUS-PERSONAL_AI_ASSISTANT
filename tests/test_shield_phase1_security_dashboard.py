"""
tests/test_shield_phase1_security_dashboard.py
NEXUS — Phase 1 Implementation Acceptance & Read-Only Monitoring Test Suite

Comprehensive automated test suite covering all Phase 1 requirements:
1. Normalized data model validation (DefenderStatus, FirewallStatus, ShieldHealthEvaluation, SecuritySnapshot)
2. Collector behavior under simulated success and failure (mocking PowerShell output and exceptions)
3. Missing permissions (CIM/WMI access denied) and unsupported platform handling
4. Timeout handling and stale cache behavior
5. Partial collection failure (e.g., Defender succeeds but Firewall times out)
6. Health assessment deterministic scoring logic (testing every deduction and boundary condition)
7. API endpoint responses (status codes, JSON schemas, read-only behavior)
8. Authentication enforcement (rejecting unauthorized requests when auth is enabled / fail-closed)
9. Dashboard data contract validation (ensuring frontend receives expected structures)
10. Prohibited system modification scanner (verifying no mutating commands exist in Phase 1 monitoring modules)
"""

import ast
import concurrent.futures
import json
import os
import sys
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
    HealthDeduction,
    ProtectionTelemetryStatus,
    SecuritySnapshot,
    ShieldHealthEvaluation,
    ShieldHealthState,
    TelemetryEvidenceLevel,
    ThreatRecord,
)
from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.threat_history import ThreatHistoryMonitor
from core.system_protection.security_health import SecurityHealthEvaluator
from core.system_protection.service import SystemProtectionService


# Ensure unit tests exercise PowerShell collection and error handlers rather than live registry
os.environ["NEXUS_SHIELD_PREFER_REGISTRY"] = "0"


# =============================================================================
# 1. NORMALIZED DATA MODEL VALIDATION
# =============================================================================
class TestNormalizedDataModels(unittest.TestCase):
    """Verifies that all normalized data models have proper fields, defaults, and serialization."""

    def test_01_defender_status_defaults_and_serialization(self):
        ds = DefenderStatus()
        self.assertFalse(ds.available)
        self.assertEqual(ds.status, "UNKNOWN")
        self.assertIsNone(ds.antivirus_enabled)
        self.assertIsNone(ds.real_time_protection_enabled)
        self.assertEqual(ds.evidence_level, TelemetryEvidenceLevel.UNAVAILABLE.value)

        d = ds.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["available"], False)
        self.assertEqual(d["status"], "UNKNOWN")
        self.assertIn("antivirus_enabled", d)
        self.assertIn("real_time_protection_enabled", d)
        self.assertIn("signature_version", d)
        self.assertIn("signature_updated_at", d)
        self.assertIn("signature_age_hours", d)

    def test_02_firewall_status_defaults_and_serialization(self):
        fws = FirewallStatus()
        self.assertFalse(fws.available)
        self.assertEqual(fws.status, "UNKNOWN")
        self.assertIsNone(fws.domain_enabled)
        self.assertIsNone(fws.private_enabled)
        self.assertIsNone(fws.public_enabled)

        d = fws.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["available"], False)
        self.assertIn("domain_enabled", d)
        self.assertIn("private_enabled", d)
        self.assertIn("public_enabled", d)
        self.assertIn("profiles", d)

    def test_03_threat_record_serialization(self):
        tr = ThreatRecord(
            threat_id="T101",
            name="Trojan:Win32/Test",
            severity="High",
            status="Active",
            detected_at=datetime.now(timezone.utc),
            affected_items=["C:\\Users\\test_user\\Downloads\\test.exe"],
        )
        d = tr.to_dict()
        self.assertEqual(d["threat_id"], "T101")
        self.assertEqual(d["name"], "Trojan:Win32/Test")
        self.assertEqual(d["severity"], "High")
        self.assertEqual(d["status"], "Active")
        # Ensure path redaction occurred
        self.assertIn("[USER]", d["affected_items"][0])

    def test_04_health_evaluation_and_snapshot_serialization(self):
        eval_obj = ShieldHealthEvaluation(
            score=85,
            state="ATTENTION_NEEDED",
            deductions=[HealthDeduction(reason="Public firewall disabled", points=15, category="firewall")],
            warnings=[{"issue": "Public firewall disabled"}],
            evaluated_at="2026-11-21T00:00:00Z",
        )
        snap = SecuritySnapshot(
            status="success",
            shield_state="ATTENTION_NEEDED",
            shield_score=85,
            health_evaluation=eval_obj,
            checked_at="2026-11-21T00:00:00Z",
        )
        sd = snap.to_dict()
        self.assertEqual(sd["status"], "success")
        self.assertEqual(sd["shield_score"], 85)
        self.assertEqual(sd["shield_state"], "ATTENTION_NEEDED")
        self.assertEqual(sd["health_evaluation"]["score"], 85)
        self.assertEqual(len(sd["health_evaluation"]["deductions"]), 1)


# =============================================================================
# 2. COLLECTOR SIMULATED SUCCESS AND FAILURE
# =============================================================================
class TestCollectorSimulatedSuccessAndFailure(unittest.TestCase):
    """Verifies Defender, Firewall, and Threat collectors with simulated PowerShell output."""

    def test_01_defender_collector_success(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_data = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": True,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": True,
            "IoavProtectionEnabled": True,
            "IsTamperProtected": True,
            "AMEngineVersion": "1.1.26090.9",
            "AntivirusSignatureVersion": "1.461.181.0",
            "AntivirusSignatureLastUpdated": "2026-11-21T00:00:00Z",
            "QuickScanEndTime": "2026-11-21T00:00:00Z",
        }
        res = monitor.collect(mock_output=mock_data)
        self.assertTrue(res.available)
        self.assertEqual(res.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertTrue(res.antivirus_enabled)
        self.assertTrue(res.real_time_protection_enabled)
        self.assertEqual(res.engine_version, "1.1.26090.9")

    def test_02_defender_collector_disabled_protection(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_data = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": False,
            "AntispywareEnabled": True,
        }
        res = monitor.collect(mock_output=mock_data)
        self.assertTrue(res.available)
        self.assertEqual(res.status, ProtectionTelemetryStatus.DISABLED.value)
        self.assertFalse(res.real_time_protection_enabled)

    def test_03_defender_collector_failure_handling(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stderr="WMI query failed", stdout="")
            res = monitor.collect()
            self.assertFalse(res.available)
            self.assertIn(res.status, (ProtectionTelemetryStatus.COLLECTION_ERROR.value, ProtectionTelemetryStatus.UNKNOWN.value))

    def test_04_firewall_collector_success(self):
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_profiles = [
            {"Name": "Domain", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Private", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Public", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
        ]
        res = monitor.collect(mock_output=mock_profiles)
        self.assertTrue(res.available)
        self.assertEqual(res.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertTrue(res.domain_enabled)
        self.assertTrue(res.private_enabled)
        self.assertTrue(res.public_enabled)

    def test_05_firewall_collector_partial_profiles(self):
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_profiles = [
            {"Name": "Domain", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Private", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Public", "Enabled": False, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
        ]
        res = monitor.collect(mock_output=mock_profiles)
        self.assertTrue(res.available)
        self.assertEqual(res.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertTrue(res.domain_enabled)
        self.assertTrue(res.private_enabled)
        self.assertFalse(res.public_enabled)


# =============================================================================
# 3. MISSING PERMISSIONS AND UNSUPPORTED PLATFORMS
# =============================================================================
class TestMissingPermissionsAndPlatforms(unittest.TestCase):
    """Verifies safe degradation on access denied, CIM exceptions, and non-Windows hosts."""

    def test_01_cim_access_denied_safe_degradation(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1,
                stderr="CimException: Access to a CIM resource was not available to the client.",
                stdout=""
            )
            res = monitor.collect()
            self.assertFalse(res.available)
            self.assertIn("CimException", res.error or "")

    def test_02_non_windows_platform_simulation(self):
        with patch("sys.platform", "linux"):
            monitor = DefenderMonitor(fallback_to_registry=False)
            res = monitor.collect()
            self.assertFalse(res.available)
            self.assertEqual(res.status, ProtectionTelemetryStatus.UNKNOWN.value)
            self.assertIn("Windows", res.error or "")

            fw_monitor = FirewallMonitor(fallback_to_registry=False)
            fw_res = fw_monitor.collect()
            self.assertFalse(fw_res.available)
            self.assertEqual(fw_res.status, ProtectionTelemetryStatus.UNKNOWN.value)


# =============================================================================
# 4. TIMEOUT HANDLING AND STALE CACHE BEHAVIOR
# =============================================================================
class TestTimeoutAndCacheBehavior(unittest.TestCase):
    """Verifies timeout handling, stale cache fallback, and single-flight deduplication."""

    def test_01_collector_timeout_graceful_handling(self):
        monitor = DefenderMonitor(timeout_sec=0.1, fallback_to_registry=False)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="powershell", timeout=0.1)):
            res = monitor.collect()
            self.assertFalse(res.available)
            self.assertEqual(res.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertIn("timed out", res.error.lower())

    def test_02_stale_cache_fallback_on_transient_error(self):
        mock_def = MagicMock()
        mock_def.timeout_sec = 1.0
        good_def = DefenderStatus(available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True)
        bad_def = DefenderStatus(available=False, status="TIMEOUT", error="Command timed out")

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        good_fw = FirewallStatus(available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True)

        mock_th = MagicMock()
        mock_th.timeout_sec = 1.0
        mock_th.collect.return_value = []

        service = SystemProtectionService(
            defender_monitor=mock_def,
            firewall_monitor=mock_fw,
            threat_history=mock_th,
            cache_ttl_sec=0.1,
            max_stale_sec=10.0,
        )

        # First collection: success
        mock_def.collect.return_value = good_def
        mock_fw.collect.return_value = good_fw
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertEqual(snap1.status, "success")
        self.assertFalse(snap1.stale)

        # Wait past TTL so cache expires
        time.sleep(0.15)

        # Second collection: Defender fails, but service falls back to last known good telemetry
        mock_def.collect.return_value = bad_def
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.defender.available)
        self.assertTrue(snap2.stale)

    def test_03_single_flight_stampede_protection(self):
        call_count = 0
        call_lock = threading.Lock()

        def slow_collect():
            nonlocal call_count
            with call_lock:
                call_count += 1
            time.sleep(0.3)
            return DefenderStatus(available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True)

        mock_def = MagicMock()
        mock_def.timeout_sec = 2.0
        mock_def.collect.side_effect = slow_collect

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 2.0
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True)

        mock_th = MagicMock()
        mock_th.timeout_sec = 2.0
        mock_th.collect.return_value = []

        service = SystemProtectionService(defender_monitor=mock_def, firewall_monitor=mock_fw, threat_history=mock_th)

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(service.get_security_snapshot, force_refresh=True) for _ in range(5)]
            results = [f.result() for f in futures]

        self.assertEqual(len(results), 5)
        self.assertEqual(call_count, 1)


# =============================================================================
# 5. PARTIAL COLLECTION FAILURE
# =============================================================================
class TestPartialCollectionFailure(unittest.TestCase):
    """Verifies that when one monitor fails, partial status is returned with available data."""

    def test_01_defender_ok_firewall_fails(self):
        mock_def = MagicMock()
        mock_def.timeout_sec = 1.0
        mock_def.collect.return_value = DefenderStatus(available=True, status="ENABLED", antivirus_enabled=True, real_time_protection_enabled=True)

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        mock_fw.collect.return_value = FirewallStatus(available=False, status="TIMEOUT", error="Firewall query timed out")

        mock_th = MagicMock()
        mock_th.timeout_sec = 1.0
        mock_th.collect.return_value = []

        service = SystemProtectionService(defender_monitor=mock_def, firewall_monitor=mock_fw, threat_history=mock_th)
        snap = service.get_security_snapshot(force_refresh=True)

        self.assertEqual(snap.status, "partial")
        self.assertTrue(snap.defender.available)
        self.assertFalse(snap.firewall.available)
        self.assertIn("Firewall", snap.error)

    def test_02_defender_fails_firewall_ok(self):
        mock_def = MagicMock()
        mock_def.timeout_sec = 1.0
        mock_def.collect.return_value = DefenderStatus(available=False, status="COLLECTION_ERROR", error="Access Denied")

        mock_fw = MagicMock()
        mock_fw.timeout_sec = 1.0
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED", domain_enabled=True, private_enabled=True, public_enabled=True)

        mock_th = MagicMock()
        mock_th.timeout_sec = 1.0
        mock_th.collect.return_value = []

        service = SystemProtectionService(defender_monitor=mock_def, firewall_monitor=mock_fw, threat_history=mock_th)
        snap = service.get_security_snapshot(force_refresh=True)

        self.assertEqual(snap.status, "partial")
        self.assertFalse(snap.defender.available)
        self.assertTrue(snap.firewall.available)
        self.assertIn("Defender", snap.error)


# =============================================================================
# 6. DETERMINISTIC HEALTH ASSESSMENT SCORING
# =============================================================================
class TestDeterministicHealthAssessment(unittest.TestCase):
    """Verifies 0-100 scoring, transparent deductions, and status categories."""

    def test_01_all_protection_enabled_score_100(self):
        def_s = DefenderStatus(
            available=True,
            status="ENABLED",
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            signature_age_hours=2.0,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        fw_s = FirewallStatus(
            available=True,
            status="ENABLED",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        evaluation = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s, threats=[])
        self.assertEqual(evaluation.score, 100)
        self.assertEqual(evaluation.state, ShieldHealthState.PROTECTED.value)
        self.assertEqual(len(evaluation.deductions), 0)

    def test_02_real_time_protection_disabled_deduction(self):
        def_s = DefenderStatus(
            available=True,
            status="DEGRADED",
            antivirus_enabled=True,
            real_time_protection_enabled=False,
            signature_age_hours=2.0,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        fw_s = FirewallStatus(
            available=True,
            status="ENABLED",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        evaluation = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s, threats=[])
        self.assertEqual(evaluation.score, 75)
        self.assertEqual(evaluation.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any("Real-time protection" in d.reason for d in evaluation.deductions))

    def test_03_antivirus_disabled_deduction(self):
        def_s = DefenderStatus(
            available=True,
            status="DEGRADED",
            antivirus_enabled=False,
            real_time_protection_enabled=True,
            signature_age_hours=2.0,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        fw_s = FirewallStatus(
            available=True,
            status="ENABLED",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        evaluation = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s, threats=[])
        self.assertEqual(evaluation.score, 80)
        self.assertEqual(evaluation.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any("Antivirus engine is disabled" in d.reason for d in evaluation.deductions))

    def test_04_firewall_profile_disabled_deductions(self):
        def_s = DefenderStatus(
            available=True,
            status="ENABLED",
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            signature_age_hours=2.0,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        # Public profile disabled: -10
        fw_s_1 = FirewallStatus(
            available=True,
            status="PARTIAL",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=False,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        eval1 = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s_1, threats=[])
        self.assertEqual(eval1.score, 90)
        self.assertEqual(eval1.state, ShieldHealthState.ATTENTION_NEEDED.value)

        # Both Public and Private disabled: -20, and marks AT_RISK
        fw_s_all = FirewallStatus(
            available=True,
            status="DISABLED",
            domain_enabled=False,
            private_enabled=False,
            public_enabled=False,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        eval_all = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s_all, threats=[])
        self.assertEqual(eval_all.score, 80)
        self.assertEqual(eval_all.state, ShieldHealthState.AT_RISK.value)

    def test_05_active_threats_deduction(self):
        def_s = DefenderStatus(
            available=True,
            status="ENABLED",
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            signature_age_hours=2.0,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        fw_s = FirewallStatus(
            available=True,
            status="ENABLED",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        active_threat = ThreatRecord(
            threat_id="T01",
            name="Trojan:Win32/Sample",
            severity="Severe",
            status="Active",
        )
        evaluation = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s, threats=[active_threat])
        self.assertEqual(evaluation.score, 80)
        self.assertEqual(evaluation.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any("unresolved high/severe threat" in d.reason for d in evaluation.deductions))

    def test_06_score_bounded_between_0_and_100(self):
        def_s = DefenderStatus(
            available=True,
            status="DISABLED",
            antivirus_enabled=False,
            real_time_protection_enabled=False,
            signature_age_hours=500.0,
        )
        fw_s = FirewallStatus(
            available=True,
            status="DISABLED",
            domain_enabled=False,
            private_enabled=False,
            public_enabled=False,
        )
        threats = [ThreatRecord(threat_id=f"T{i}", name=f"T{i}", severity="Severe", status="Active") for i in range(10)]
        evaluation = SecurityHealthEvaluator.evaluate(defender=def_s, firewall=fw_s, threats=threats)
        self.assertGreaterEqual(evaluation.score, 0)
        self.assertLessEqual(evaluation.score, 100)
        self.assertEqual(evaluation.state, ShieldHealthState.AT_RISK.value)


# =============================================================================
# 7. READ-ONLY API ENDPOINTS (FLASK TEST CLIENT)
# =============================================================================
class TestReadOnlyApiEndpoints(unittest.TestCase):
    """Verifies that all Phase 1 endpoints return valid schemas and reject unauthorized methods."""

    @classmethod
    def setUpClass(cls):
        from server.server import app
        from core.auth import DEV_PRINCIPAL
        app.testing = True
        cls.client = app.test_client()
        cls.csrf_headers = {
            "X-CSRF-Token": DEV_PRINCIPAL["csrf_token"],
            "Origin": "http://127.0.0.1:5000",
        }

    def test_01_get_shield_status(self):
        res = self.client.get('/api/shield/status')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("status", data)
        self.assertIn("health_evaluation", data)
        self.assertIn("defender", data)
        self.assertIn("firewall", data)

    def test_02_get_shield_defender(self):
        res = self.client.get('/api/shield/defender')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("available", data)
        self.assertIn("status", data)

    def test_03_get_shield_firewall(self):
        res = self.client.get('/api/shield/firewall')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("available", data)
        self.assertIn("status", data)

    def test_04_get_shield_threats(self):
        res = self.client.get('/api/shield/threats')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data.get("success"))
        self.assertIn("threats", data)

    def test_05_get_shield_health(self):
        res = self.client.get('/api/shield/health')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("score", data)
        self.assertIn("state", data)
        self.assertIn("deductions", data)

    def test_06_post_shield_refresh(self):
        res = self.client.post('/api/shield/refresh', headers=self.csrf_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("status", data)

    def test_07_disallowed_http_methods(self):
        # Status endpoint only allows GET
        res_post = self.client.post('/api/shield/status', headers=self.csrf_headers)
        self.assertEqual(res_post.status_code, 405)

        res_del = self.client.delete('/api/shield/status', headers=self.csrf_headers)
        self.assertEqual(res_del.status_code, 405)

        # Defender endpoint only allows GET
        res_put = self.client.put('/api/shield/defender', headers=self.csrf_headers)
        self.assertEqual(res_put.status_code, 405)

        # Firewall endpoint only allows GET
        res_del_fw = self.client.delete('/api/shield/firewall', headers=self.csrf_headers)
        self.assertEqual(res_del_fw.status_code, 405)


# =============================================================================
# 8. AUTHENTICATION ENFORCEMENT & DEV BYPASS SAFEGUARDS
# =============================================================================
class TestAuthenticationEnforcement(unittest.TestCase):
    """Verifies that endpoints enforce authentication and fail-closed in production."""

    @classmethod
    def setUpClass(cls):
        from server.server import app
        app.testing = True
        cls.client = app.test_client()

    def test_01_auth_bypass_disabled_rejects_unauthenticated(self):
        """When NEXUS_LOCAL_DEV_AUTH_BYPASS is 'false', unauthenticated requests receive 401."""
        with patch.dict(os.environ, {"NEXUS_LOCAL_DEV_AUTH_BYPASS": "false"}):
            res = self.client.get('/api/shield/status')
            self.assertEqual(res.status_code, 401)
            data = res.get_json()
            self.assertFalse(data.get("success"))
            self.assertEqual(data.get("code"), 401)

    def test_02_production_mode_rejects_dev_bypass(self):
        """When NEXUS_ENV is 'production', dev auth bypass is strictly blocked (fail-closed)."""
        with patch.dict(os.environ, {"NEXUS_ENV": "production", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            res = self.client.get('/api/shield/status')
            self.assertEqual(res.status_code, 401)


# =============================================================================
# 9. DASHBOARD DATA CONTRACT VALIDATION
# =============================================================================
class TestDashboardDataContract(unittest.TestCase):
    """Verifies data structure matches the frontend HUD contract."""

    @classmethod
    def setUpClass(cls):
        from server.server import app
        app.testing = True
        cls.client = app.test_client()

    def test_01_dashboard_data_contract_completeness(self):
        res = self.client.get('/api/shield/status')
        self.assertEqual(res.status_code, 200)
        body = res.get_json()

        # HUD checks top-level keys
        self.assertIn("status", body)
        self.assertIn("defender", body)
        self.assertIn("firewall", body)
        self.assertIn("health_evaluation", body)

        # Defender contract
        def_data = body["defender"]
        self.assertIn("available", def_data)
        self.assertIn("status", def_data)
        self.assertIn("antivirus_enabled", def_data)
        self.assertIn("real_time_protection_enabled", def_data)

        # Firewall contract
        fw_data = body["firewall"]
        self.assertIn("available", fw_data)
        self.assertIn("status", fw_data)
        self.assertIn("domain_enabled", fw_data)
        self.assertIn("private_enabled", fw_data)
        self.assertIn("public_enabled", fw_data)

        # Health contract
        health = body["health_evaluation"]
        self.assertIn("score", health)
        self.assertIn("state", health)
        self.assertIn("deductions", health)
        self.assertIn("warnings", health)
        self.assertIsInstance(health["score"], (int, float))
        self.assertIsInstance(health["deductions"], list)
        self.assertIsInstance(health["warnings"], list)


# =============================================================================
# 10. PROHIBITED SYSTEM MODIFICATION SCANNER
# =============================================================================
class TestProhibitedSystemModificationScanner(unittest.TestCase):
    """
    Scans Phase 1 monitoring modules in core/system_protection to prove that NO system-modifying
    commands or mutations can be executed by the monitoring subsystem.
    """

    PROHIBITED_CMDS = [
        "set-mppreference",
        "remove-mppreference",
        "add-mppreference",
        "start-mpscan",
        "update-mpsignature",
        "netsh advfirewall set",
        "netsh advfirewall firewall add",
        "netsh advfirewall firewall delete",
        "set-netfirewallprofile",
        "set-netfirewallrule",
        "new-netfirewallrule",
        "remove-netfirewallrule",
        "disable-netfirewallrule",
        "stop-service",
        "set-service",
        "remove-item",
        "stop-process",
        "taskkill",
    ]

    PHASE_1_FILES = [
        "defender_monitor.py",
        "firewall_monitor.py",
        "threat_history.py",
        "security_health.py",
        "service.py",
        "models.py",
    ]

    def test_01_verify_no_prohibited_powershell_commands(self):
        base_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "system_protection")
        violations = []

        for fname in self.PHASE_1_FILES:
            fpath = os.path.join(base_dir, fname)
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read().lower()
                    for prohibited in self.PROHIBITED_CMDS:
                        if prohibited in content:
                            violations.append((fname, prohibited))

        self.assertEqual(
            violations,
            [],
            f"Found prohibited mutating commands in Phase 1 modules: {violations}"
        )

    def test_02_verify_no_write_mode_registry_access(self):
        base_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "system_protection")
        prohibited_winreg = ["KEY_SET_VALUE", "KEY_WRITE", "KEY_ALL_ACCESS", "SetValueEx", "DeleteValue", "DeleteKey"]
        violations = []

        for fname in self.PHASE_1_FILES:
            fpath = os.path.join(base_dir, fname)
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                    for p in prohibited_winreg:
                        if p in content:
                            violations.append((fname, p))

        self.assertEqual(
            violations,
            [],
            f"Found prohibited registry write calls in Phase 1 modules: {violations}"
        )


if __name__ == "__main__":
    unittest.main()
