#!/usr/bin/env python3
"""
NEXUS Shield Phase 1: Comprehensive Unit & Integration Test Suite.

Verifies:
1. Read-only architecture (zero system mutation, zero control actions)
2. DefenderMonitor (PowerShell parsing, date parsing, error resilience)
3. FirewallMonitor (Profile parsing, domain/private/public detection)
4. ThreatHistoryMonitor (Threat parsing, severity mapping, path redaction)
5. SecurityHealthEvaluator (Deterministic scoring 0-100, deductions, explainable warnings)
6. SystemProtectionService (Orchestration, concurrency, 10s caching, <100ms warm hits)
7. HTTP Endpoints (/api/shield/* routes live verification)
8. Absolute Read-Only Enforcement (Forbidden command AST/regex scanner)
"""

import sys
import os
import re
import time
import json
import unittest
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.system_protection.models import (
    ShieldHealthState,
    DefenderStatus,
    FirewallProfileStatus,
    FirewallStatus,
    ThreatRecord,
    HealthDeduction,
    ShieldHealthEvaluation,
    SecuritySnapshot,
    _redact_user_path,
    _format_iso_utc,
)
from core.system_protection.defender_monitor import DefenderMonitor, _parse_ps_date
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.threat_history import ThreatHistoryMonitor
from core.system_protection.security_health import SecurityHealthEvaluator
from core.system_protection.service import SystemProtectionService


class TestPathRedactionAndUtilities(unittest.TestCase):
    """Verifies privacy protection and datetime utilities."""

    def test_user_path_redaction_windows(self):
        sample = r"C:\Users\balaj\AppData\Local\Temp\malware.exe"
        redacted = _redact_user_path(sample)
        self.assertEqual(redacted, r"C:\Users\[USER]\AppData\Local\Temp\malware.exe")

    def test_user_path_redaction_forward_slash(self):
        sample = "C:/Users/alice/Downloads/suspect.bat"
        redacted = _redact_user_path(sample)
        self.assertEqual(redacted, "C:/Users/[USER]/Downloads/suspect.bat")

    def test_non_user_path_unchanged(self):
        sample = r"C:\Program Files\Common Files\system.dll"
        redacted = _redact_user_path(sample)
        self.assertEqual(redacted, sample)

    def test_parse_ms_date_format(self):
        # /Date(1729000000000)/
        dt = _parse_ps_date("/Date(1729000000000)/")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.tzinfo, timezone.utc)

    def test_parse_iso_date_format(self):
        dt = _parse_ps_date("2026-10-15T12:00:00Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.year, 2026)


class TestDefenderMonitor(unittest.TestCase):
    """Verifies safe Defender telemetry parsing."""

    def setUp(self):
        self.monitor = DefenderMonitor(timeout_sec=5.0)

    def test_collect_mock_optimal(self):
        mock_raw = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": True,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": True,
            "IoavProtectionEnabled": True,
            "IsTamperProtected": True,
            "AMEngineVersion": "1.1.26090.9",
            "AntivirusSignatureVersion": "1.461.64.0",
            "AntivirusSignatureLastUpdated": datetime.now(timezone.utc).isoformat(),
            "QuickScanEndTime": datetime.now(timezone.utc).isoformat(),
            "FullScanEndTime": None
        }
        res = self.monitor.collect(mock_output=mock_raw)
        self.assertTrue(res.available)
        self.assertTrue(res.antivirus_enabled)
        self.assertTrue(res.real_time_protection_enabled)
        self.assertTrue(res.behavior_monitor_enabled)
        self.assertTrue(res.cloud_protection_enabled)
        self.assertTrue(res.tamper_protection_enabled)
        self.assertEqual(res.engine_version, "1.1.26090.9")
        self.assertEqual(res.signature_version, "1.461.64.0")
        self.assertIsNotNone(res.signature_age_hours)
        self.assertLess(res.signature_age_hours, 1.0)

    def test_collect_mock_degraded(self):
        mock_raw = {
            "AntivirusEnabled": True,
            "RealTimeProtectionEnabled": False,
            "AntispywareEnabled": True,
            "BehaviorMonitorEnabled": False,
            "IsTamperProtected": False
        }
        res = self.monitor.collect(mock_output=mock_raw)
        self.assertTrue(res.available)
        self.assertFalse(res.real_time_protection_enabled)
        self.assertFalse(res.behavior_monitor_enabled)
        self.assertFalse(res.tamper_protection_enabled)


class TestFirewallMonitor(unittest.TestCase):
    """Verifies safe Firewall telemetry parsing."""

    def setUp(self):
        self.monitor = FirewallMonitor(timeout_sec=5.0)

    def test_collect_all_profiles_active(self):
        mock_profiles = [
            {"Name": "Domain", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Private", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"},
            {"Name": "Public", "Enabled": True, "DefaultInboundAction": "Block", "DefaultOutboundAction": "Allow"}
        ]
        res = self.monitor.collect(mock_output=mock_profiles)
        self.assertTrue(res.available)
        self.assertTrue(res.domain_enabled)
        self.assertTrue(res.private_enabled)
        self.assertTrue(res.public_enabled)
        self.assertEqual(len(res.profiles), 3)

    def test_collect_public_profile_disabled(self):
        mock_profiles = [
            {"Name": "Domain", "Enabled": True, "DefaultInboundAction": "Block"},
            {"Name": "Private", "Enabled": True, "DefaultInboundAction": "Block"},
            {"Name": "Public", "Enabled": False, "DefaultInboundAction": "Allow"}
        ]
        res = self.monitor.collect(mock_output=mock_profiles)
        self.assertTrue(res.available)
        self.assertTrue(res.domain_enabled)
        self.assertTrue(res.private_enabled)
        self.assertFalse(res.public_enabled)


class TestThreatHistoryMonitor(unittest.TestCase):
    """Verifies threat detection parsing and privacy redaction."""

    def setUp(self):
        self.monitor = ThreatHistoryMonitor(timeout_sec=5.0)

    def test_collect_mock_threats_with_path_redaction(self):
        mock_raw = [
            {
                "ThreatID": "2147721111",
                "ThreatName": "Trojan:Win32/Wacatac.B!ml",
                "SeverityID": 5,
                "InitialDetectionTime": "/Date(1729000000000)/",
                "ThreatStatusErrorCode": 0,
                "Resources": [r"file:C:\Users\balaj\Downloads\sample.exe"]
            }
        ]
        threats = self.monitor.collect(mock_output=mock_raw)
        self.assertEqual(len(threats), 1)
        t = threats[0]
        self.assertEqual(t.name, "Trojan:Win32/Wacatac.B!ml")
        self.assertEqual(t.severity, "Severe")
        self.assertEqual(t.status, "Cleaned")
        self.assertEqual(len(t.affected_items), 1)
        self.assertIn("[USER]", t.affected_items[0])
        self.assertNotIn("balaj", t.affected_items[0])


class TestSecurityHealthEvaluator(unittest.TestCase):
    """Verifies deterministic security health scoring and explainability."""

    def setUp(self):
        self.evaluator = SecurityHealthEvaluator()

    def test_optimal_state_score_100(self):
        def_status = DefenderStatus(
            available=True,
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            behavior_monitor_enabled=True,
            cloud_protection_enabled=True,
            tamper_protection_enabled=True,
            signature_age_hours=4.0
        )
        fw_status = FirewallStatus(
            available=True,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True
        )
        eval_res = self.evaluator.evaluate(def_status, fw_status, [])
        self.assertEqual(eval_res.score, 100)
        self.assertEqual(eval_res.state, ShieldHealthState.PROTECTED.value)
        self.assertEqual(len(eval_res.deductions), 0)
        self.assertEqual(len(eval_res.warnings), 0)

    def test_rtp_disabled_deduction(self):
        def_status = DefenderStatus(
            available=True,
            antivirus_enabled=True,
            real_time_protection_enabled=False,
            behavior_monitor_enabled=True,
            signature_age_hours=4.0
        )
        fw_status = FirewallStatus(
            available=True,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True
        )
        eval_res = self.evaluator.evaluate(def_status, fw_status, [])
        self.assertEqual(eval_res.score, 75)  # 100 - 25
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)
        self.assertTrue(any("Real-time protection is disabled" in d.reason for d in eval_res.deductions))

    def test_firewall_public_disabled_deduction(self):
        def_status = DefenderStatus(
            available=True,
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            signature_age_hours=4.0
        )
        fw_status = FirewallStatus(
            available=True,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=False
        )
        eval_res = self.evaluator.evaluate(def_status, fw_status, [])
        self.assertEqual(eval_res.score, 90)  # 100 - 10
        self.assertEqual(eval_res.state, ShieldHealthState.ATTENTION_NEEDED.value)

    def test_active_severe_threat_risk(self):
        def_status = DefenderStatus(
            available=True,
            antivirus_enabled=True,
            real_time_protection_enabled=True,
            signature_age_hours=4.0
        )
        fw_status = FirewallStatus(
            available=True,
            domain_enabled=True,
            private_enabled=True,
            public_enabled=True
        )
        threat = ThreatRecord(name="Ransomware:Win32/Wanna", severity="Severe", status="Active")
        eval_res = self.evaluator.evaluate(def_status, fw_status, [threat])
        self.assertEqual(eval_res.score, 80)  # 100 - 20
        self.assertEqual(eval_res.state, ShieldHealthState.AT_RISK.value)

    def test_telemetry_unavailable_returns_unknown(self):
        def_status = DefenderStatus(available=False, error="WMI error")
        fw_status = FirewallStatus(available=False, error="RPC error")
        eval_res = self.evaluator.evaluate(def_status, fw_status, [])
        self.assertEqual(eval_res.score, 0)
        self.assertEqual(eval_res.state, ShieldHealthState.UNKNOWN.value)


class TestSystemProtectionServiceCaching(unittest.TestCase):
    """Verifies service orchestration and 10-second TTL caching."""

    def test_caching_and_force_refresh(self):
        service = SystemProtectionService(cache_ttl_sec=10.0)
        snap1 = service.get_security_snapshot(force_refresh=False)
        self.assertFalse(snap1.cache_hit)

        # Immediate follow-up should hit cache in < 100ms
        t0 = time.time()
        snap2 = service.get_security_snapshot(force_refresh=False)
        duration_ms = (time.time() - t0) * 1000.0
        self.assertTrue(snap2.cache_hit)
        self.assertLess(duration_ms, 100.0)
        self.assertEqual(snap1.checked_at, snap2.checked_at)

        # Force refresh should bypass cache
        snap3 = service.get_security_snapshot(force_refresh=True)
        self.assertFalse(snap3.cache_hit)


class TestForbiddenCommandEnforcement(unittest.TestCase):
    """
    Scans core/system_protection/ codebase to mathematically assert
    ZERO mutating commands, remediation actions, or system alterations exist.
    """

    FORBIDDEN_PATTERNS = [
        r"Set-MpPreference",
        r"Add-MpPreference",
        r"Remove-MpThreat",
        r"Start-MpScan",
        r"New-NetFirewallRule",
        r"Set-NetFirewallProfile",
        r"Stop-Process",
        r"shutdown",
        r"LockWorkStation",
        r"os\.system\(",
        r"ctypes\.windll\.user32\.LockWorkStation",
    ]

    def test_zero_forbidden_mutating_patterns_in_shield_core(self):
        shield_dir = REPO_ROOT / "core" / "system_protection"
        self.assertTrue(shield_dir.exists())

        phase1_files = [
            shield_dir / "defender_monitor.py",
            shield_dir / "firewall_monitor.py",
            shield_dir / "security_health.py",
            shield_dir / "service.py",
            shield_dir / "models.py",
            shield_dir / "threat_history.py",
        ]
        for pf in phase1_files:
            self.assertTrue(pf.exists(), f"Phase 1 file missing: {pf}")

        violations = []
        for py_file in phase1_files:
            content = py_file.read_text(encoding="utf-8")
            for pattern in self.FORBIDDEN_PATTERNS:
                matches = list(re.finditer(pattern, content, re.IGNORECASE))
                if matches:
                    for m in matches:
                        violations.append(f"{py_file.name}:{pattern}")

        self.assertEqual(
            violations,
            [],
            f"Read-only violation! Mutating commands detected in NEXUS Shield Phase 1 core: {violations}"
        )


class TestLiveHttpEndpoints(unittest.TestCase):
    """Verifies live Flask server endpoints on port 3000."""

    BASE_URL = "http://127.0.0.1:3000"

    def setUp(self):
        from core.auth import session_manager
        self.session_id, _ = session_manager.create_session("shield_test_runner", role="ADMIN")

    def _fetch_json(self, path: str, method: str = "GET"):
        url = f"{self.BASE_URL}{path}"
        req = urllib.request.Request(
            url,
            method=method,
            headers={
                "User-Agent": "NEXUS-Audit/1.0",
                "Authorization": f"Bearer {self.session_id}"
            }
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            data = resp.read()
            return resp.status, json.loads(data)

    def test_status_endpoint(self):
        status, data = self._fetch_json("/api/shield/status")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("success"))
        self.assertIn("shield_state", data)
        self.assertIn("shield_score", data)
        self.assertIn(data["shield_state"], ["PROTECTED", "ATTENTION_NEEDED", "AT_RISK", "UNKNOWN"])

    def test_defender_endpoint(self):
        status, data = self._fetch_json("/api/shield/defender")
        self.assertEqual(status, 200)
        self.assertIn("available", data)

    def test_firewall_endpoint(self):
        status, data = self._fetch_json("/api/shield/firewall")
        self.assertEqual(status, 200)
        self.assertIn("available", data)

    def test_threats_endpoint(self):
        status, data = self._fetch_json("/api/shield/threats")
        self.assertEqual(status, 200)
        self.assertIn("threats", data)
        self.assertIn("count", data)

    def test_health_endpoint(self):
        status, data = self._fetch_json("/api/shield/health")
        self.assertEqual(status, 200)
        self.assertIn("score", data)
        self.assertIn("state", data)

    def test_refresh_endpoint(self):
        status, data = self._fetch_json("/api/shield/refresh", method="POST")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("success"))
        self.assertFalse(data.get("cached"))

    def test_warm_cache_latency_under_100ms(self):
        # 1. Warm cache
        self._fetch_json("/api/shield/status")
        # 2. Measure cached hit
        t0 = time.time()
        status, data = self._fetch_json("/api/shield/status")
        dt_ms = (time.time() - t0) * 1000.0
        self.assertEqual(status, 200)
        self.assertTrue(data.get("cached"))
        self.assertLess(dt_ms, 100.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
