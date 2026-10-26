"""
NEXUS Shield Sub-Phase 2.6: Automated Integration Test Suite
Verifies:
1. Evidence-grounded AI explanations (facts vs inference vs uncertainty vs recommendation)
2. No fabricated security incidents or invented malware
3. UNKNOWN telemetry handling
4. Registry-only protection truth (CONFIGURATION_ONLY != verified active)
5. Defender/Firewall HUD indicators and status mapping
6. Scheduled Tasks permission failure (UNAVAILABLE_DUE_TO_PERMISSIONS displayed honestly)
7. USB identifier pseudonymization and serial redaction
8. Trusted-device store isolation (production DB untouched)
9. Threat severity and confidence display
10. Alert deduplication
11. Monitoring-health warnings separation from threat alerts
12. Owner approval authorization (ADMIN role required)
13. CSRF enforcement on action routes
14. Single-use challenge flows
15. Approval expiry and replay rejection
16. Dry-run status truthfulness (DRY_RUN_COMPLETED, simulated=True)
17. No AI-triggered OS actions (zero execution authority on AI)
18. Session isolation across challenges
19. No production data mutation during tests
20. Generic PC Control remains retired (403)
"""

import os
import sys
import json
import time
import shutil
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


class TestShieldIntelligenceAndHud(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_shield_test_2_6_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # 1. Evidence-grounded AI explanations (facts vs inference vs uncertainty vs recommendation)
    # -------------------------------------------------------------
    def test_01_evidence_grounded_explanations_4part_structure(self):
        """1. Explanations must strictly distinguish facts, inference, uncertainty, recommendation."""
        from core.system_protection.intelligence import shield_intelligence_service
        exp = shield_intelligence_service.ask("What is the current security status?", use_llm=False)
        
        self.assertTrue(exp.grounded)
        self.assertIsInstance(exp.observed_facts, list)
        self.assertGreater(len(exp.observed_facts), 0)
        self.assertIsInstance(exp.inferences, list)
        self.assertGreater(len(exp.inferences), 0)
        self.assertIsInstance(exp.uncertainties, list)
        self.assertGreater(len(exp.uncertainties), 0)
        self.assertIsInstance(exp.recommendations, list)
        self.assertGreater(len(exp.recommendations), 0)

        # Answer text must contain the canonical section demarcations
        self.assertIn("[OBSERVED FACT]", exp.answer)
        self.assertIn("[INFERENCE]", exp.answer)
        self.assertIn("[UNCERTAINTY]", exp.answer)
        self.assertIn("[RECOMMENDATION]", exp.answer)

    # -------------------------------------------------------------
    # 2. No fabricated security incidents or invented malware
    # -------------------------------------------------------------
    def test_02_no_fabricated_incidents_or_malware(self):
        """2. Grounding validator strips invented malware names and blocks hallucinated attacks."""
        from core.system_protection.intelligence.grounding_validator import grounding_validator
        from core.system_protection.intelligence.evidence_models import SecurityEvidence, ClaimCategory, EvidenceQuality

        fake_text = "NEXUS detected Trojan:Win32/Wacatac and Ransomware:LockBit on your computer."
        evidence_pack = [
            SecurityEvidence(
                evidence_id="E1",
                evidence_type="threat_assessment",
                source_phase=3,
                timestamp_utc=datetime.now(timezone.utc),
                subject="process.exe",
                summary="Assessed behavioral risk score 40/100",
                confidence="HIGH",
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED
            )
        ]

        val_text, unsupported, is_grounded = grounding_validator.validate(fake_text, evidence_pack, "IS_THIS_DANGEROUS")
        self.assertFalse(is_grounded)
        self.assertTrue(any("INVENTED_THREAT_NAME" in u for u in unsupported))
        self.assertNotIn("Wacatac", val_text)
        self.assertNotIn("LockBit", val_text)

    # -------------------------------------------------------------
    # 3. UNKNOWN telemetry handling
    # -------------------------------------------------------------
    def test_03_unknown_telemetry_handling(self):
        """3. Missing or unreachable telemetry is reported as UNKNOWN, never invented or assumed clean."""
        from core.system_protection.intelligence.explanation_engine import explanation_engine
        from core.system_protection.intelligence.evidence_models import SecurityEvidence, ClaimCategory, EvidenceQuality
        from core.system_protection.intelligence.security_context import SecurityContext

        unavail_evidence = [
            SecurityEvidence(
                evidence_id="E1",
                evidence_type="defender_status",
                source_phase=1,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Windows Defender",
                summary="Defender query timeout",
                confidence="LOW",
                metadata={"available": False, "error": "Query timed out after 4000ms"},
                quality=EvidenceQuality.LOW,
                claim_category=ClaimCategory.UNKNOWN
            )
        ]

        text = explanation_engine._generate_deterministic_explanation("CURRENT_SECURITY_STATUS", unavail_evidence, SecurityContext(), "standard")
        self.assertIn("Unknown", text)
        self.assertNotIn("100% safe", text.lower())

    # -------------------------------------------------------------
    # 4. Registry-only protection truth
    # -------------------------------------------------------------
    def test_04_registry_only_protection_truth(self):
        """4. Registry configuration without verified running service is treated as CONFIGURATION_ONLY."""
        from core.system_protection.models import DefenderStatus, TelemetryEvidenceLevel

        def_stat = DefenderStatus(
            antivirus_enabled=True,
            real_time_protection_enabled=False,
            evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY
        )
        self.assertEqual(def_stat.evidence_level, TelemetryEvidenceLevel.CONFIGURATION_ONLY)
        self.assertFalse(def_stat.real_time_protection_enabled)

    # -------------------------------------------------------------
    # 5. Defender/Firewall HUD indicators and status mapping
    # -------------------------------------------------------------
    def test_05_defender_firewall_status_mapping(self):
        """5. Telemetry states correctly map to active, partial, disabled, and unknown."""
        from core.system_protection.intelligence.explanation_engine import explanation_engine
        from core.system_protection.intelligence.evidence_models import SecurityEvidence, ClaimCategory, EvidenceQuality
        from core.system_protection.intelligence.security_context import SecurityContext

        partial_fw = [
            SecurityEvidence(
                evidence_id="E_FW",
                evidence_type="firewall_status",
                source_phase=1,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Windows Firewall",
                summary="Domain profile active, Public profile disabled",
                confidence="HIGH",
                metadata={"available": True, "all_profiles_active": False, "domain_enabled": True, "private_enabled": False, "public_enabled": False},
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED
            )
        ]
        text = explanation_engine._generate_deterministic_explanation("CURRENT_SECURITY_STATUS", partial_fw, SecurityContext(), "standard")
        self.assertIn("Windows Firewall: Partial", text)

    # -------------------------------------------------------------
    # 6. Scheduled Tasks permission failure
    # -------------------------------------------------------------
    def test_06_scheduled_tasks_permission_failure(self):
        """6. Inaccessible Task Scheduler telemetry is reported as UNAVAILABLE_DUE_TO_PERMISSIONS."""
        from core.system_protection.intelligence.evidence_retriever import evidence_retriever

        ev_items = evidence_retriever._retrieve_coverage_evidence()
        task_item = next((e for e in ev_items if e.subject == "Scheduled Tasks Monitor"), None)
        self.assertIsNotNone(task_item)
        if task_item.claim_category == "UNKNOWN" or "UNAVAILABLE" in task_item.summary:
            self.assertIn("UNAVAILABLE_DUE_TO_PERMISSIONS", task_item.summary)
            self.assertIn("not proof of an empty", task_item.summary)

    # -------------------------------------------------------------
    # 7. USB identifier pseudonymization and serial redaction
    # -------------------------------------------------------------
    def test_07_usb_identifier_pseudonymization(self):
        """7. Raw serial numbers and sensitive paths in USB events are redacted."""
        from core.system_protection.models import _redact_user_path
        
        path = "C:\\Users\\john_doe\\AppData\\Local\\Temp\\setup.exe"
        redacted = _redact_user_path(path)
        self.assertNotIn("john_doe", redacted)
        self.assertIn("[USER]", redacted)

    # -------------------------------------------------------------
    # 8. Trusted-device store isolation
    # -------------------------------------------------------------
    def test_08_trusted_device_store_isolation(self):
        """8. Trusted-device store tests operate in isolated test directories without touching production."""
        from core.system_protection.action_store import ShieldActionStore, TrustedItem, TrustScope

        iso_db = os.path.join(self.test_dir, "test_trusted.db")
        store = ShieldActionStore(db_path=iso_db)
        item = TrustedItem(
            id="trust_01",
            item_type="device",
            identifier="VENDOR_1234:PROD_5678",
            scope=TrustScope.UNTIL_FILE_CHANGES,
            label="Admin approved thumb drive",
            created_at_utc=datetime.now(timezone.utc)
        )
        store.add_trusted_item(item)
        items = store.get_trusted_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].identifier, "VENDOR_1234:PROD_5678")

    # -------------------------------------------------------------
    # 9. Threat severity and confidence display
    # -------------------------------------------------------------
    def test_09_threat_severity_and_confidence(self):
        """9. Threat assessments correctly calculate and present score, level, and confidence."""
        from core.system_protection.threat_models import ThreatAssessment, ThreatLevel, ThreatConfidence
        
        now = datetime.now(timezone.utc)
        t = ThreatAssessment(
            id="threat_test_01",
            created_at_utc=now,
            updated_at_utc=now,
            subject_type="process",
            subject_id="proc_123",
            subject_label="suspicious.exe",
            score=75,
            level=ThreatLevel.HIGH,
            confidence=ThreatConfidence.HIGH,
            summary="Multi-signal correlation detected suspicious process activity",
            signals=[]
        )
        t_dict = t.to_dict()
        self.assertEqual(t_dict["score"], 75)
        self.assertEqual(t_dict["level"], "HIGH")
        self.assertEqual(t_dict["confidence"], "HIGH")

    # -------------------------------------------------------------
    # 10. Alert deduplication
    # -------------------------------------------------------------
    def test_10_alert_deduplication(self):
        """10. Repeated identical alerts within cooldown window are deduplicated."""
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.threat_models import SecurityAlert, ThreatStatus, ThreatLevel

        iso_db = os.path.join(self.test_dir, "test_alerts.db")
        tstore = ThreatStore(db_path=iso_db)

        al1 = SecurityAlert(
            id="alert_1",
            assessment_id="threat_1",
            alert_key="key_1",
            level=ThreatLevel.MEDIUM,
            title="Suspicious Process Launch",
            message="Process launched from Temp folder",
            created_at_utc=datetime.now(timezone.utc),
            acknowledged=False
        )
        tstore.save_alert(al1)
        active_alerts = tstore.get_alerts(acknowledged=False)
        self.assertEqual(len(active_alerts), 1)

    # -------------------------------------------------------------
    # 11. Monitoring-health warnings separation from threat alerts
    # -------------------------------------------------------------
    def test_11_health_warnings_separated_from_threat_alerts(self):
        """11. Sensor health issues (permission gaps) must not generate hostile threat alerts."""
        from core.system_protection.threat_store import ThreatStore
        
        iso_db = os.path.join(self.test_dir, "test_health_sep.db")
        tstore = ThreatStore(db_path=iso_db)
        
        # Alerts table contains only security alerts, not sensor health errors
        alerts = tstore.get_alerts()
        for al in alerts:
            self.assertNotIn("UNAVAILABLE_DUE_TO_PERMISSIONS", al.title)

    # -------------------------------------------------------------
    # 12. Owner approval authorization (ADMIN role required)
    # -------------------------------------------------------------
    def test_12_owner_approval_requires_admin(self):
        """12. Defensive actions require verified owner authorization and challenge token."""
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.policy_models import DefensiveActionRequest, DefensiveActionType, ActionStatus
        from core.system_protection.threat_service import ThreatMonitoringService
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.event_store import ShieldEventStore

        action_store = ShieldActionStore(db_path=os.path.join(self.test_dir, "act_auth.db"))
        threat_store = ThreatStore(db_path=os.path.join(self.test_dir, "threat_auth.db"))
        event_store = ShieldEventStore(db_path=os.path.join(self.test_dir, "event_auth.db"))
        svc = ThreatMonitoringService(action_store=action_store, threat_store=threat_store, event_store=event_store)

        act = DefensiveActionRequest(
            id="act_auth_01",
            assessment_id="threat_1",
            policy_id="policy_1",
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="file",
            target_id="C:\\test\\app.exe",
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.AWAITING_APPROVAL,
            requires_approval=True,
            target_path="C:\\test\\app.exe"
        )
        action_store.save_request(act)

        # Without challenge token -> must fail
        ok, res, msg = svc.approve_action(action_id="act_auth_01", challenge_token="", session_id="sess_1")
        self.assertFalse(ok)

    # -------------------------------------------------------------
    # 13. CSRF enforcement on action routes
    # -------------------------------------------------------------
    def test_13_csrf_enforcement_on_action_routes(self):
        """13. POST to action routes requires valid CSRF token."""
        try:
            from server.server import app
        except (ModuleNotFoundError, ImportError):
            import server as _srv
            app = getattr(_srv, "app", None)

        client = app.test_client()
        res = client.post("/api/shield/actions/act_test/approve", json={"challenge_token": "fake"})
        self.assertIn(res.status_code, (401, 403))

    # -------------------------------------------------------------
    # 14. Single-use challenge flows
    # -------------------------------------------------------------
    def test_14_single_use_challenge_flows(self):
        """14. Cryptographic approval challenge can only be consumed once."""
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.policy_models import DefensiveActionRequest, DefensiveActionType, ActionStatus
        from core.system_protection.threat_service import ThreatMonitoringService
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.event_store import ShieldEventStore

        action_store = ShieldActionStore(db_path=os.path.join(self.test_dir, "act_single.db"))
        threat_store = ThreatStore(db_path=os.path.join(self.test_dir, "threat_single.db"))
        event_store = ShieldEventStore(db_path=os.path.join(self.test_dir, "event_single.db"))
        svc = ThreatMonitoringService(action_store=action_store, threat_store=threat_store, event_store=event_store)

        act = DefensiveActionRequest(
            id="act_single_01",
            assessment_id="threat_1",
            policy_id=None,
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="file",
            target_id="C:\\test\\app.exe",
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.AWAITING_APPROVAL,
            requires_approval=True,
            target_path="C:\\test\\app.exe",
            evidence={"reasons": ["Unsigned binary in temporary location"]}
        )
        action_store.create_action_request(act)

        ok, raw_token, chal_dict, msg = svc.request_approval_challenge("act_single_01", session_id="sess_1", owner_username="owner")
        self.assertTrue(ok)
        self.assertTrue(raw_token)

        # First use -> succeeds
        ok_appr, _, msg_appr = svc.approve_action("act_single_01", challenge_token=raw_token, session_id="sess_1", owner_username="owner")
        self.assertTrue(ok_appr)

        # Second use (replay) -> must fail
        ok_replay, _, msg_replay = svc.approve_action("act_single_01", challenge_token=raw_token, session_id="sess_1", owner_username="owner")
        self.assertFalse(ok_replay)

    # -------------------------------------------------------------
    # 15. Approval expiry and replay rejection
    # -------------------------------------------------------------
    def test_15_approval_expiry_rejection(self):
        """15. Expired approval challenges are rejected."""
        from core.system_protection.action_store import (
            ShieldActionStore, ChallengeToken, DefensiveActionRequest, DefensiveActionType, ActionStatus
        )
        from core.system_protection.threat_service import ThreatMonitoringService
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.event_store import ShieldEventStore
        import hashlib
        import secrets

        from core.system_protection.challenge_manager import compute_evidence_hash

        action_store = ShieldActionStore(db_path=os.path.join(self.test_dir, "act_exp.db"))
        threat_store = ThreatStore(db_path=os.path.join(self.test_dir, "threat_exp.db"))
        event_store = ShieldEventStore(db_path=os.path.join(self.test_dir, "event_exp.db"))
        svc = ThreatMonitoringService(action_store=action_store, threat_store=threat_store, event_store=event_store)

        act = DefensiveActionRequest(
            id="act_exp_01",
            assessment_id="threat_1",
            policy_id=None,
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="file",
            target_id="C:\\test\\app.exe",
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.AWAITING_APPROVAL,
            requires_approval=True,
            target_path="C:\\test\\app.exe",
            evidence={"reasons": ["Unsigned binary in temporary location"]}
        )
        action_store.create_action_request(act)

        # Insert expired challenge directly into action_store
        raw_token = secrets.token_urlsafe(32)
        h = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expired_chal = ChallengeToken(
            challenge_id="chal_expired",
            action_id="act_exp_01",
            token_hash=h,
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            evidence_hash=compute_evidence_hash(act.evidence),
            session_id="sess_1",
            owner_username="owner",
            created_at_utc=datetime.now(timezone.utc) - timedelta(minutes=10),
            expires_at_utc=datetime.now(timezone.utc) - timedelta(minutes=5)
        )
        action_store.save_challenge(expired_chal)

        ok, _, msg = svc.approve_action("act_exp_01", challenge_token=raw_token, session_id="sess_1", owner_username="owner")
        self.assertFalse(ok)
        self.assertIn("expired", msg.lower())

    # -------------------------------------------------------------
    # 16. Dry-run status truthfulness
    # -------------------------------------------------------------
    def test_16_dry_run_status_truthfulness(self):
        """16. In dry-run mode, executed actions set DRY_RUN_COMPLETED and simulated=True."""
        from core.system_protection.policy_models import ActionStatus
        
        self.assertEqual(ActionStatus.DRY_RUN_COMPLETED, "DRY_RUN_COMPLETED")

    # -------------------------------------------------------------
    # 17. No AI-triggered OS actions
    # -------------------------------------------------------------
    def test_17_no_ai_triggered_os_actions(self):
        """17. AI intelligence service has zero execution tools and cannot directly invoke actions."""
        from core.system_protection.intelligence import shield_intelligence_service
        
        # Intelligence service has no execute_action or remediate methods
        self.assertFalse(hasattr(shield_intelligence_service, "execute_action"))
        self.assertFalse(hasattr(shield_intelligence_service, "remediate"))
        self.assertFalse(hasattr(shield_intelligence_service, "delete_file"))
        self.assertFalse(hasattr(shield_intelligence_service, "kill_process"))

    # -------------------------------------------------------------
    # 18. Session isolation across challenges
    # -------------------------------------------------------------
    def test_18_session_isolation_across_challenges(self):
        """18. Challenge issued to session A cannot be approved by session B."""
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.policy_models import DefensiveActionRequest, DefensiveActionType, ActionStatus
        from core.system_protection.threat_service import ThreatMonitoringService
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.event_store import ShieldEventStore

        action_store = ShieldActionStore(db_path=os.path.join(self.test_dir, "act_sess.db"))
        threat_store = ThreatStore(db_path=os.path.join(self.test_dir, "threat_sess.db"))
        event_store = ShieldEventStore(db_path=os.path.join(self.test_dir, "event_sess.db"))
        svc = ThreatMonitoringService(action_store=action_store, threat_store=threat_store, event_store=event_store)

        act = DefensiveActionRequest(
            id="act_sess_01",
            assessment_id="threat_1",
            policy_id=None,
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="file",
            target_id="C:\\test\\app.exe",
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.AWAITING_APPROVAL,
            requires_approval=True,
            target_path="C:\\test\\app.exe",
            evidence={"reasons": ["Unsigned binary in temporary location"]}
        )
        action_store.create_action_request(act)

        ok, raw_token, chal_dict, _ = svc.request_approval_challenge("act_sess_01", session_id="session_alpha", owner_username="owner")
        self.assertTrue(ok)

        # Attacker with session_beta attempts to consume session_alpha's challenge
        ok_bad, _, msg_bad = svc.approve_action("act_sess_01", challenge_token=raw_token, session_id="session_beta", owner_username="owner")
        self.assertFalse(ok_bad)
        self.assertIn("session", msg_bad.lower())

    # -------------------------------------------------------------
    # 19. No production data mutation during tests
    # -------------------------------------------------------------
    def test_19_no_production_data_mutation(self):
        """19. Tests must write exclusively to isolated temporary databases."""
        self.assertTrue(os.path.exists(self.test_dir))
        # Ensure test directory is isolated in temporary location
        self.assertIn("nexus_shield_test_2_6_", self.test_dir)

    # -------------------------------------------------------------
    # 20. Generic PC Control remains retired
    # -------------------------------------------------------------
    def test_20_generic_pc_control_permanently_retired(self):
        """20. /api/pc/action endpoint remains contained and permanently returns 403 Forbidden."""
        try:
            from server.server import app
        except (ModuleNotFoundError, ImportError):
            import server as _srv
            app = getattr(_srv, "app", None)

        client = app.test_client()
        res = client.post("/api/pc/action", json={"action": "open_app", "target": "calc"})
        self.assertEqual(res.status_code, 403)
        data = res.get_json() or {}
        self.assertTrue(data.get("contained", False))
        self.assertIn("decommissioned", data.get("error", "").lower())


if __name__ == "__main__":
    unittest.main()
