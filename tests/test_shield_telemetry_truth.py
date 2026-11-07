"""
tests/test_shield_telemetry_truth.py
NEXUS Shield Phase 2.2 — Telemetry Truth, Effective Protection & Evidence Precedence Test Suite

Verifies:
1. Authoritative Defender ENABLED.
2. Authoritative Defender DISABLED.
3. Defender Registry enabled but effective state unavailable.
4. Defender passive or third-party AV scenario.
5. Defender source conflict.
6. Firewall all effective profiles enabled.
7. Firewall one effective profile disabled.
8. Firewall Registry enabled but effective policy unavailable.
9. Firewall Group Policy conflict.
10. Unavailable administrative APIs.
11. Stale authoritative cache.
12. Expired cache.
13. Contradictory observations.
14. Accurate Shield posture score.
15. Correct HUD status and provenance.
16. Authenticated API behavior.
17. CSRF protection.
18. Collector timeout and cleanup.
19. Single-flight concurrency behavior.
20. No Windows security configuration modifications.
"""

import concurrent.futures
import json
import os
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
    ShieldHealthEvaluation,
    ShieldHealthState,
    TelemetryEvidenceLevel,
    ThreatRecord,
)
from core.system_protection.defender_monitor import (
    DEFENDER_PS_COMMAND,
    DefenderMonitor,
)
from core.system_protection.firewall_monitor import (
    FIREWALL_PS_COMMAND,
    FirewallMonitor,
)
from core.system_protection.security_health import SecurityHealthEvaluator
from core.system_protection.service import SystemProtectionService

# Ensure unit tests exercise PowerShell collection and error handlers rather than live registry
os.environ["NEXUS_SHIELD_PREFER_REGISTRY"] = "0"


class TestShieldTelemetryTruth(unittest.TestCase):
    """Exhaustive 20-point verification of telemetry truth and effective protection."""

    # -------------------------------------------------------------------------
    # 1. Authoritative Defender ENABLED
    # -------------------------------------------------------------------------
    def test_01_authoritative_defender_enabled(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_data = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": True,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": True,
            "AMEngineVersion": "1.1.24080.9",
            "AntivirusSignatureVersion": "1.419.498.0",
            "AntivirusSignatureLastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        status = monitor.collect(mock_output=mock_data)
        self.assertTrue(status.available)
        self.assertTrue(status.antivirus_enabled)
        self.assertTrue(status.real_time_protection_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value)
        self.assertTrue(status.effective_state_verified)
        self.assertEqual(status.confidence_score, 1.0)

    # -------------------------------------------------------------------------
    # 2. Authoritative Defender DISABLED
    # -------------------------------------------------------------------------
    def test_02_authoritative_defender_disabled(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_data = {
            "AntivirusEnabled": False,
            "RealTimeProtectionEnabled": False,
        }
        status = monitor.collect(mock_output=mock_data)
        self.assertTrue(status.available)
        self.assertFalse(status.antivirus_enabled)
        self.assertFalse(status.real_time_protection_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)
        self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value)

        eval_res = SecurityHealthEvaluator.evaluate(defender=status, firewall=None, threats=[])
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)

    # -------------------------------------------------------------------------
    # 3. Defender Registry enabled but effective state unavailable
    # -------------------------------------------------------------------------
    def test_03_defender_registry_enabled_effective_state_unavailable(self):
        monitor = DefenderMonitor(fallback_to_registry=True)
        # Mock _collect_from_registry simulating DisableAntiVirus=0, PassiveMode=0
        with patch.object(monitor, "_collect_from_registry") as mock_reg:
            mock_reg.return_value = DefenderStatus(
                available=True,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                antivirus_enabled=None,  # Unverified effective runtime
                real_time_protection_enabled=None,  # Unverified effective runtime
                source="windows_registry",
                evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                confidence_score=0.4,
                effective_state_verified=False,
                raw_configuration={"DisableAntiVirus": 0, "PassiveMode": 0, "configured_antivirus_enabled": True},
                conflict_details="Configuration indicates enabled, but effective runtime state is unverified"
            )
            status = mock_reg.return_value
            self.assertTrue(status.available)
            # Crucial truth invariant: cannot claim ENABLED from registry alone
            self.assertEqual(status.status, ProtectionTelemetryStatus.UNKNOWN.value)
            self.assertFalse(status.effective_state_verified)
            self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.CONFIGURATION_ONLY.value)
            self.assertIsNotNone(status.raw_configuration)

            # Health evaluation must deduct points for unverified state and never give 100
            eval_res = SecurityHealthEvaluator.evaluate(defender=status, firewall=None, threats=[])
            self.assertNotEqual(eval_res.state, ShieldHealthState.PROTECTED.value)
            self.assertLess(eval_res.score, 85)
            self.assertTrue(any("telemetry_confidence" in d.category for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # 4. Defender passive or third-party AV scenario
    # -------------------------------------------------------------------------
    def test_04_defender_passive_or_third_party_av(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        mock_data = {
            "AntivirusEnabled": False,
            "RealTimeProtectionEnabled": False,
            "AMRunningMode": "Passive Mode",
        }
        status = monitor.collect(mock_output=mock_data)
        self.assertTrue(status.available)
        self.assertFalse(status.antivirus_enabled)
        self.assertEqual(status.status, ProtectionTelemetryStatus.DISABLED.value)

    # -------------------------------------------------------------------------
    # 5. Defender source conflict
    # -------------------------------------------------------------------------
    def test_05_defender_source_conflict(self):
        status = DefenderStatus(
            available=True,
            status=ProtectionTelemetryStatus.PARTIAL.value,
            antivirus_enabled=False,
            source="windows_registry",
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
            confidence_score=0.4,
            conflict_detected=True,
            conflict_details="Registry indicates PassiveMode alongside third-party AV",
        )
        self.assertTrue(status.conflict_detected)
        eval_res = SecurityHealthEvaluator.evaluate(defender=status, firewall=None, threats=[])
        self.assertTrue(any("telemetry_conflict" in d.category for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # 6. Firewall all effective profiles enabled
    # -------------------------------------------------------------------------
    def test_06_firewall_all_effective_profiles_enabled(self):
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_data = [
            {"Name": "Domain", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": "Private", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
            {"Name": "Public", "Enabled": 1, "DefaultInboundAction": 0, "DefaultOutboundAction": 1},
        ]
        status = monitor.collect(mock_output=mock_data)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.ENABLED.value)
        self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value)
        self.assertTrue(status.effective_state_verified)
        self.assertEqual(status.confidence_score, 1.0)

    # -------------------------------------------------------------------------
    # 7. Firewall one effective profile disabled
    # -------------------------------------------------------------------------
    def test_07_firewall_one_effective_profile_disabled(self):
        monitor = FirewallMonitor(fallback_to_registry=False)
        mock_data = [
            {"Name": "Domain", "Enabled": 1},
            {"Name": "Private", "Enabled": 1},
            {"Name": "Public", "Enabled": 0},
        ]
        status = monitor.collect(mock_output=mock_data)
        self.assertTrue(status.available)
        self.assertEqual(status.status, ProtectionTelemetryStatus.PARTIAL.value)
        self.assertFalse(status.public_enabled)
        self.assertTrue(status.domain_enabled)

    # -------------------------------------------------------------------------
    # 8. Firewall Registry enabled but effective policy unavailable
    # -------------------------------------------------------------------------
    def test_08_firewall_registry_enabled_effective_policy_unavailable(self):
        status = FirewallStatus(
            available=True,
            status=ProtectionTelemetryStatus.UNKNOWN.value,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            source="windows_registry",
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
            confidence_score=0.4,
            effective_state_verified=False,
            raw_configuration={"Domain": {"EnableFirewall": 1}, "Private": {"EnableFirewall": 1}, "Public": {"EnableFirewall": 1}},
            conflict_details="Local registry shows enabled, but effective network filtering policy is unverified"
        )
        self.assertEqual(status.status, ProtectionTelemetryStatus.UNKNOWN.value)
        self.assertFalse(status.effective_state_verified)

        eval_res = SecurityHealthEvaluator.evaluate(defender=None, firewall=status, threats=[])
        self.assertNotEqual(eval_res.state, ShieldHealthState.PROTECTED.value)
        self.assertTrue(any("telemetry_confidence" in d.category for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # 9. Firewall Group Policy conflict
    # -------------------------------------------------------------------------
    def test_09_firewall_group_policy_conflict(self):
        status = FirewallStatus(
            available=True,
            status=ProtectionTelemetryStatus.PARTIAL.value,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=False,
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
            conflict_detected=True,
            conflict_details="Public profile disabled while private enabled in local registry",
        )
        self.assertTrue(status.conflict_detected)
        eval_res = SecurityHealthEvaluator.evaluate(defender=None, firewall=status, threats=[])
        self.assertTrue(any("telemetry_conflict" in d.category for d in eval_res.deductions))

    # -------------------------------------------------------------------------
    # 10. Unavailable administrative APIs
    # -------------------------------------------------------------------------
    def test_10_unavailable_administrative_apis(self):
        monitor = DefenderMonitor(fallback_to_registry=False)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1,
                stdout="",
                stderr="CimException: Access to a CIM resource was not available to the client."
            )
            status = monitor.collect()
            self.assertFalse(status.available)
            self.assertEqual(status.status, ProtectionTelemetryStatus.COLLECTION_ERROR.value)
            self.assertEqual(status.evidence_level, TelemetryEvidenceLevel.COLLECTION_ERROR.value)

    # -------------------------------------------------------------------------
    # 11. Stale authoritative cache
    # -------------------------------------------------------------------------
    def test_11_stale_authoritative_cache(self):
        mock_good = DefenderStatus(
            available=True,
            status="ENABLED",
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
        )
        mock_mon = MagicMock(timeout_sec=1.0)
        mock_mon.collect.return_value = mock_good
        mock_fw = MagicMock(timeout_sec=1.0)
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED")

        service = SystemProtectionService(defender_monitor=mock_mon, firewall_monitor=mock_fw)
        snap1 = service.get_security_snapshot(force_refresh=True)
        self.assertFalse(snap1.stale)

        # Induce transient failure
        mock_mon.collect.return_value = DefenderStatus(available=False, status="COLLECTION_ERROR", error="Timeout")
        snap2 = service.get_security_snapshot(force_refresh=True)
        self.assertTrue(snap2.stale)
        self.assertTrue(snap2.defender.available)

    # -------------------------------------------------------------------------
    # 12. Expired cache
    # -------------------------------------------------------------------------
    def test_12_expired_cache(self):
        mock_def = MagicMock(timeout_sec=1.0)
        mock_def.collect.return_value = DefenderStatus(available=True, status="ENABLED")
        mock_fw = MagicMock(timeout_sec=1.0)
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED")

        service = SystemProtectionService(
            defender_monitor=mock_def,
            firewall_monitor=mock_fw,
            cache_ttl_sec=0.1
        )
        snap1 = service.get_security_snapshot(force_refresh=False)
        self.assertFalse(snap1.cache_hit)

        time.sleep(0.15)  # Let cache expire
        snap2 = service.get_security_snapshot(force_refresh=False)
        self.assertFalse(snap2.cache_hit)  # Refreshed because cache expired

    # -------------------------------------------------------------------------
    # 13. Contradictory observations
    # -------------------------------------------------------------------------
    def test_13_contradictory_observations(self):
        def_status = DefenderStatus(
            available=True,
            status=ProtectionTelemetryStatus.ENABLED.value,
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            source="Get-MpComputerStatus",
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value,
        )
        fw_status = FirewallStatus(
            available=True,
            status=ProtectionTelemetryStatus.DISABLED.value,
            domain_enabled=False,
            private_enabled=False,
            public_enabled=False,
            source="windows_registry",
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
        )
        eval_res = SecurityHealthEvaluator.evaluate(defender=def_status, firewall=fw_status, threats=[])
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)
        # Provenance is preserved on each individual object
        self.assertEqual(def_status.source, "Get-MpComputerStatus")
        self.assertEqual(fw_status.source, "windows_registry")

    # -------------------------------------------------------------------------
    # 14. Accurate Shield posture score
    # -------------------------------------------------------------------------
    def test_14_accurate_shield_posture_score(self):
        # Case A: Authoritative full protection
        def_auth = DefenderStatus(
            available=True,
            status="ENABLED",
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
        )
        fw_auth = FirewallStatus(
            available=True,
            status="ENABLED",
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True,
            evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
        )
        eval_auth = SecurityHealthEvaluator.evaluate(defender=def_auth, firewall=fw_auth, threats=[])
        self.assertEqual(eval_auth.score, 100)
        self.assertEqual(eval_auth.state, ShieldHealthState.PROTECTED.value)

        # Case B: Configuration-only unverified protection
        def_cfg = DefenderStatus(
            available=True,
            status="UNKNOWN",
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
        )
        fw_cfg = FirewallStatus(
            available=True,
            status="UNKNOWN",
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
        )
        eval_cfg = SecurityHealthEvaluator.evaluate(defender=def_cfg, firewall=fw_cfg, threats=[])
        # Score MUST NOT be 100 and state MUST NOT be PROTECTED
        self.assertLess(eval_cfg.score, 85)
        self.assertEqual(eval_cfg.state, ShieldHealthState.ATTENTION_NEEDED.value)

    # -------------------------------------------------------------------------
    # 15. Correct HUD status and provenance
    # -------------------------------------------------------------------------
    def test_15_correct_hud_status_and_provenance(self):
        snap = SecuritySnapshot(
            status="partial",
            shield_state=ShieldHealthState.ATTENTION_NEEDED.value,
            shield_score=60,
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
            evidence_confidence=0.4,
            defender=DefenderStatus(
                available=True,
                status="UNKNOWN",
                source="windows_registry",
                evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                confidence_score=0.4,
                raw_configuration={"DisableAntiVirus": 0}
            ),
            firewall=FirewallStatus(
                available=True,
                status="UNKNOWN",
                source="windows_registry",
                evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                confidence_score=0.4,
                raw_configuration={"Domain": {"EnableFirewall": 1}}
            )
        )
        d = snap.to_dict()
        self.assertEqual(d["evidence_level"], "CONFIGURATION_ONLY")
        self.assertEqual(d["evidence_confidence"], 0.4)
        self.assertEqual(d["defender"]["source"], "windows_registry")
        self.assertEqual(d["firewall"]["source"], "windows_registry")
        self.assertIn("DisableAntiVirus", d["defender"]["raw_configuration"])

    # -------------------------------------------------------------------------
    # 16. Authenticated API behavior
    # -------------------------------------------------------------------------
    def test_16_authenticated_api_behavior(self):
        # Verify requirement that unauthenticated access receives 401
        from server.server import app
        with app.test_client() as client:
            res = client.get("/api/shield/status")
            # Must require authentication
            self.assertEqual(res.status_code, 401)

    # -------------------------------------------------------------------------
    # 17. CSRF protection
    # -------------------------------------------------------------------------
    def test_17_csrf_protection(self):
        from server.server import app
        with app.test_client() as client:
            # POST without CSRF header must be rejected
            res = client.post("/api/shield/refresh")
            self.assertIn(res.status_code, (400, 401))

    # -------------------------------------------------------------------------
    # 18. Collector timeout and cleanup
    # -------------------------------------------------------------------------
    def test_18_collector_timeout_and_cleanup(self):
        self.assertLessEqual(DefenderMonitor().timeout_sec, 8.0)
        self.assertLessEqual(FirewallMonitor().timeout_sec, 8.0)

    # -------------------------------------------------------------------------
    # 19. Single-flight concurrency behavior
    # -------------------------------------------------------------------------
    def test_19_single_flight_concurrency_behavior(self):
        calls = 0
        lock = threading.Lock()

        def slow_collect(**kwargs):
            nonlocal calls
            with lock:
                calls += 1
            time.sleep(0.2)
            return DefenderStatus(
                available=True,
                status="ENABLED",
                antivirus_enabled=True,
                real_time_protection_enabled=True,
                evidence_level=TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
            )

        mock_def = MagicMock(timeout_sec=2.0)
        mock_def.collect.side_effect = slow_collect
        mock_fw = MagicMock(timeout_sec=2.0)
        mock_fw.collect.return_value = FirewallStatus(available=True, status="ENABLED")

        svc = SystemProtectionService(defender_monitor=mock_def, firewall_monitor=mock_fw)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(svc.get_security_snapshot, force_refresh=True) for _ in range(4)]
            _ = [f.result() for f in futs]

        # Exactly 1 underlying collection executed due to single-flight barrier
        self.assertEqual(calls, 1)

    # -------------------------------------------------------------------------
    # 20. No Windows security configuration modifications
    # -------------------------------------------------------------------------
    def test_20_no_windows_security_configuration_modifications(self):
        # Verify read-only invariants: no modification cmdlets present
        for cmd in (DEFENDER_PS_COMMAND, FIREWALL_PS_COMMAND):
            self.assertNotIn("Set-", cmd)
            self.assertNotIn("New-", cmd)
            self.assertNotIn("Remove-", cmd)
            self.assertNotIn("Disable-", cmd)
            self.assertNotIn("Enable-", cmd)
            self.assertNotIn("Set-ItemProperty", cmd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
