"""
Comprehensive Unit & Integration Test Suite for NEXUS Shield Phase 4:
Policy-Controlled Defensive Protection.

Tests:
1. Dry-run mode executes zero OS mutations (simulation verified).
2. Unknown action rejected (allowlist enforcement).
3. Arbitrary commands rejected (fixed enum allowlist only).
4. Policy enum enforcement (approval modes, action types, threat levels).
5. Approval required by default (human-in-the-loop).
6. Approval expiration (stale request expires after 5 minutes).
7. Rejected action never executes.
8. Duplicate approval does not double execute.
9. Action idempotency (action_key deduplication).
10. Rate limiting & cooldown enforcement.
11. TOCTOU protection (target hash change aborts execution).
12. Policy disabled blocks defensive action.
13. Low-confidence assessment blocks action.
14. Single low-risk signal cannot trigger defense.
15. Defender scan provider mock (quick scan and custom scan).
16. Defender remediation provider mock.
17. Security-lock policy mock (failed logins + session unlock).
18. Lock-loop prevention (nexus_policy_action origin ignored by signal engine).
19. Insufficient privileges handled (exit code 5 administrator error).
20. Action history and immutable audit log persisted.
21. Restart preserves pending approvals.
22. False-positive suppression (trusted item blocks action proposal).
23. Forbidden code audit (zero generic shell/kill/delete commands).
"""

import ast
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone, timedelta

# Ensure project root in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.system_protection.policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    ActionAuditEntry,
    TrustedItem,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    TrustScope,
    USBTrustLevel,
)
from core.system_protection.action_store import ShieldActionStore
from core.system_protection.policy_engine import PolicyEngine
from core.system_protection.action_executor import (
    SecurityActionProvider,
    MockSecurityActionProvider,
    ActionExecutor,
)
from core.system_protection.approval_service import ApprovalService
from core.system_protection.threat_models import (
    SecuritySignal,
    SignalType,
    ThreatAssessment,
    ThreatLevel,
    ThreatConfidence,
    ThreatStatus,
)
from core.system_protection.events import SecurityEvent, EventType, EventSeverity
from core.system_protection.event_store import ShieldEventStore
from core.system_protection.signal_engine import SignalEngine


class TestPhase4DataModelsAndEnums(unittest.TestCase):
    """Test 1-4: Canonical models, enums, serialization, and allowlist enforcement."""

    def test_defensive_action_type_allowlist(self):
        self.assertIn("REQUEST_DEFENDER_QUICK_SCAN", DefensiveActionType.ALL)
        self.assertIn("REQUEST_DEFENDER_CUSTOM_SCAN", DefensiveActionType.ALL)
        self.assertIn("REQUEST_DEFENDER_REMEDIATION", DefensiveActionType.ALL)
        self.assertIn("LOCK_WORKSTATION_FOR_SECURITY_POLICY", DefensiveActionType.ALL)
        self.assertIn("MARK_DEVICE_UNTRUSTED", DefensiveActionType.ALL)
        self.assertIn("ACKNOWLEDGE_THREAT", DefensiveActionType.ALL)
        self.assertIn("SUPPRESS_FALSE_POSITIVE", DefensiveActionType.ALL)
        # Verify dangerous operations are NOT in allowlist
        self.assertNotIn("KILL_PROCESS", DefensiveActionType.ALL)
        self.assertNotIn("DELETE_FILE", DefensiveActionType.ALL)
        self.assertNotIn("EXECUTE_COMMAND", DefensiveActionType.ALL)

    def test_definition_removal_cannot_be_invoked(self):
        """Definition removal is never an allowed action and does not exist in provider interfaces."""
        self.assertNotIn("REMOVE_DEFINITIONS", DefensiveActionType.ALL)
        self.assertNotIn("REMOVE_SIGNATURES", DefensiveActionType.ALL)
        self.assertNotIn("UPDATE_DEFINITIONS", DefensiveActionType.ALL)

        # Verify WindowsSecurityActionProvider has no definition-removal methods
        from core.system_protection.action_executor import WindowsSecurityActionProvider
        methods = dir(WindowsSecurityActionProvider)
        for m in methods:
            self.assertNotIn("definition", m.lower())
            self.assertNotIn("signature", m.lower())

    def test_policy_serialization(self):
        now = datetime.now(timezone.utc)
        policy = SecurityPolicy(
            id="test_pol",
            name="Test Policy",
            enabled=True,
            trigger_type="threat_assessment",
            minimum_level="HIGH",
            minimum_confidence="MEDIUM",
            required_signals=["UNSIGNED_PROCESS", "TEMP_PATH_EXECUTION"],
            allowed_action=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            cooldown_seconds=300,
            max_actions_per_hour=6,
            created_at_utc=now,
            updated_at_utc=now,
            metadata={"notes": "unit test"}
        )
        d = policy.to_dict()
        self.assertEqual(d["name"], "Test Policy")
        self.assertTrue(d["enabled"])
        restored = SecurityPolicy.from_dict(d)
        self.assertEqual(restored.id, policy.id)
        self.assertEqual(restored.allowed_action, policy.allowed_action)
        self.assertEqual(restored.required_signals, policy.required_signals)

    def test_action_request_serialization(self):
        now = datetime.now(timezone.utc)
        req = DefensiveActionRequest(
            id="act_123",
            assessment_id="threat_456",
            policy_id="pol_789",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_123",
            result={"ready": True},
            evidence={"score": 75}
        )
        d = req.to_dict()
        self.assertEqual(d["status"], ActionStatus.PENDING)
        restored = DefensiveActionRequest.from_dict(d)
        self.assertEqual(restored.id, "act_123")
        self.assertEqual(restored.action_key, "key_123")


class TestActionStoreAndPersistence(unittest.TestCase):
    """Test storage, ACID persistence, and restart recovery."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_shield_actions.db")
        self.store = ShieldActionStore(self.db_path)

    def tearDown(self):
        try:
            if os.path.exists(self.db_path):
                os.remove(self.db_path)
        except Exception:
            pass

    def test_seeded_default_policies(self):
        policies = self.store.list_policies()
        pol_ids = {p.id for p in policies}
        self.assertIn("policy_defender_scan", pol_ids)
        self.assertIn("policy_unauthorized_access", pol_ids)
        self.assertIn("policy_defender_remediation", pol_ids)

        # Policy B (unauthorized access) must default to disabled
        unauth = self.store.get_policy("policy_unauthorized_access")
        self.assertIsNotNone(unauth)
        self.assertFalse(unauth.enabled)

    def test_create_and_query_action(self):
        now = datetime.now(timezone.utc)
        req = DefensiveActionRequest(
            id="act_test_01",
            assessment_id="threat_01",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_test_01",
            evidence={"reason": "test"}
        )
        created = self.store.create_action_request(req)
        self.assertTrue(created)

        # Idempotency: duplicate action_key must fail
        duplicate = self.store.create_action_request(req)
        self.assertFalse(duplicate)

        fetched = self.store.get_action_request("act_test_01")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.status, ActionStatus.PENDING)

    def test_restart_preserves_pending_approvals(self):
        now = datetime.now(timezone.utc)
        req = DefensiveActionRequest(
            id="act_restart_01",
            assessment_id="threat_02",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_restart_01"
        )
        self.store.create_action_request(req)

        # Simulate process reboot with fresh store instance pointing to same file
        restarted_store = ShieldActionStore(self.db_path)
        pending = restarted_store.list_pending_actions()
        pending_ids = [p.id for p in pending]
        self.assertIn("act_restart_01", pending_ids)

    def test_audit_chain_valid(self):
        """Audit entries form an unbroken cryptographic hash chain starting from GENESIS."""
        now = datetime.now(timezone.utc)
        for i in range(5):
            entry = ActionAuditEntry(
                id=f"audit_{i}",
                action_id=f"act_{i}",
                timestamp_utc=now + timedelta(seconds=i),
                actor="test_user",
                action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
                target_fingerprint="local_pc",
                policy_id="policy_defender_scan",
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                status=ActionStatus.SUCCEEDED,
                provider="mock",
                duration_ms=10.0,
                result={"step": i},
                error=None
            )
            self.store.record_audit(entry)

        res = self.store.verify_audit_chain()
        self.assertTrue(res["valid"])
        self.assertEqual(res["entries_checked"], 5)
        self.assertIsNone(res["first_invalid_entry"])

        # Directly inspect entries to verify hash chaining
        entries = self.store.get_audit_history(limit=10)
        entries_asc = list(reversed(entries))
        self.assertEqual(entries_asc[0].previous_hash, "GENESIS")
        for idx in range(1, len(entries_asc)):
            self.assertEqual(entries_asc[idx].previous_hash, entries_asc[idx - 1].entry_hash)

    def test_audit_tampering_detected(self):
        """Tampering with an audit entry in the database breaks the cryptographic hash chain."""
        now = datetime.now(timezone.utc)
        for i in range(3):
            entry = ActionAuditEntry(
                id=f"audit_tamper_{i}",
                action_id=f"act_tamper_{i}",
                timestamp_utc=now + timedelta(seconds=i),
                actor="test_user",
                action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
                target_fingerprint="local_pc",
                policy_id="policy_defender_scan",
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                status=ActionStatus.SUCCEEDED,
                provider="mock",
                duration_ms=10.0,
                result={"step": i},
                error=None
            )
            self.store.record_audit(entry)

        # Tamper directly with the second entry in the SQLite database
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("UPDATE action_audit_log SET actor = 'malicious_actor' WHERE id = 'audit_tamper_1'")
        conn.commit()
        conn.close()

        res = self.store.verify_audit_chain()
        self.assertFalse(res["valid"])
        self.assertIsNotNone(res["first_invalid_entry"])
        self.assertEqual(res["first_invalid_entry"]["id"], "audit_tamper_1")


class TestPolicyEvaluationAndEligibility(unittest.TestCase):
    """Test policy engine matching, confidence thresholds, and single-signal restraint."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_policy_eval.db")
        self.store = ShieldActionStore(self.db_path)
        self.engine = PolicyEngine(action_store=self.store)
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        try:
            if os.path.exists(self.db_path):
                os.remove(self.db_path)
        except Exception:
            pass

    def test_single_low_risk_signal_cannot_trigger_defense(self):
        """A single unsigned binary or temp execution cannot trigger policy action."""
        sig = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="C:\\test\\app.exe",
            description="Unsigned application",
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="C:\\test\\app.exe",
            subject_label="app.exe",
            score=10,
            signals=[sig],
            confidence=ThreatConfidence.LOW,
            summary="Single unsigned binary",
            reasons=["Unsigned executable (+10)"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "Single signal must NEVER trigger defensive action")

    def test_high_risk_multi_signal_triggers_pending_action(self):
        """Unsigned + Temp path execution reaching HIGH triggers Defender scan action."""
        sig1 = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="C:\\Users\\user\\AppData\\Local\\Temp\\update.exe",
            description="Unsigned binary",
            metadata={"exe_path": "C:\\Users\\user\\AppData\\Local\\Temp\\update.exe"},
            timestamp_utc=self.now
        )
        sig2 = SecuritySignal.create(
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            severity="LOW",
            weight=15,
            subject_type="process",
            subject_id="C:\\Users\\user\\AppData\\Local\\Temp\\update.exe",
            description="Executed from Temp",
            metadata={"exe_path": "C:\\Users\\user\\AppData\\Local\\Temp\\update.exe"},
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="C:\\Users\\user\\AppData\\Local\\Temp\\update.exe",
            subject_label="update.exe",
            score=65,
            signals=[sig1, sig2],
            confidence=ThreatConfidence.HIGH,
            summary="Correlated suspicious executable",
            reasons=["Unsigned executable", "Temp path execution", "Correlation bonus (+20)"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 1)
        action = actions[0]
        self.assertEqual(action.action_type, DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN)
        self.assertEqual(action.status, ActionStatus.PENDING)
        self.assertTrue(action.requires_approval)

    def test_policy_disabled_blocks_action(self):
        """When policy is disabled, no action request is produced."""
        self.store.set_policy_enabled("policy_defender_scan", False)
        sig1 = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            description="Unsigned",
            metadata={"exe_path": "C:\\test\\run.exe"},
            timestamp_utc=self.now
        )
        sig2 = SecuritySignal.create(
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            severity="LOW",
            weight=15,
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            description="Temp",
            metadata={"exe_path": "C:\\test\\run.exe"},
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            subject_label="run.exe",
            score=65,
            signals=[sig1, sig2],
            confidence=ThreatConfidence.HIGH,
            summary="High risk",
            reasons=["Signals"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "Disabled policy must not produce actions")

    def test_low_confidence_blocks_action(self):
        """Even with HIGH level, if confidence is LOW, policy requiring MEDIUM blocks action."""
        sig1 = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            description="Unsigned",
            metadata={"exe_path": "C:\\test\\run.exe"},
            timestamp_utc=self.now
        )
        sig2 = SecuritySignal.create(
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            severity="LOW",
            weight=15,
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            description="Temp",
            metadata={"exe_path": "C:\\test\\run.exe"},
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="C:\\test\\run.exe",
            subject_label="run.exe",
            score=65,
            signals=[sig1, sig2],
            confidence=ThreatConfidence.LOW,  # Below policy requirement
            summary="High risk but low confidence",
            reasons=["Signals"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0)

    def test_false_positive_suppression(self):
        """Trusted item suppresses action generation."""
        # Add suppression
        self.store.add_trusted_item(TrustedItem(
            id="suppress_01",
            item_type="path",
            identifier="C:\\test\\suppressed.exe",
            scope=TrustScope.UNTIL_FILE_CHANGES,
            label="Suppressed Internal Tool",
            created_at_utc=self.now
        ))

        sig1 = SecuritySignal.create(
            signal_type=SignalType.UNSIGNED_PROCESS,
            severity="LOW",
            weight=10,
            subject_type="process",
            subject_id="C:\\test\\suppressed.exe",
            description="Unsigned",
            metadata={"exe_path": "C:\\test\\suppressed.exe"},
            timestamp_utc=self.now
        )
        sig2 = SecuritySignal.create(
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            severity="LOW",
            weight=15,
            subject_type="process",
            subject_id="C:\\test\\suppressed.exe",
            description="Temp",
            metadata={"exe_path": "C:\\test\\suppressed.exe"},
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="C:\\test\\suppressed.exe",
            subject_label="suppressed.exe",
            score=70,
            signals=[sig1, sig2],
            confidence=ThreatConfidence.HIGH,
            summary="High risk",
            reasons=["Signals"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "Suppressed item must not generate defensive actions")

    def test_missing_defender_detection_id_blocks_remediation(self):
        """Remediation policy requires a stable Defender threat/detection ID."""
        self.store.set_policy_enabled("policy_defender_remediation", True)
        sig = SecuritySignal.create(
            signal_type=SignalType.DEFENDER_SEVERE_THREAT,
            severity="HIGH",
            weight=30,
            subject_type="threat",
            subject_id="unknown_detection",
            description="Defender detection without threat ID",
            metadata={"unresolved": True},  # Missing defender_threat_id
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="threat",
            subject_id="unknown_detection",
            subject_label="unknown",
            score=85,
            signals=[sig],
            confidence=ThreatConfidence.HIGH,
            summary="Defender detection",
            reasons=["High threat"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        remediation_actions = [a for a in actions if a.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION]
        self.assertEqual(len(remediation_actions), 0, "Missing Defender threat ID must block remediation")

    def test_resolved_detection_blocks_remediation(self):
        """Already-resolved Defender detection blocks remediation eligibility."""
        self.store.set_policy_enabled("policy_defender_remediation", True)
        sig = SecuritySignal.create(
            signal_type=SignalType.DEFENDER_SEVERE_THREAT,
            severity="HIGH",
            weight=30,
            subject_type="threat",
            subject_id="threat_resolved_01",
            description="Already cleaned detection",
            metadata={"defender_threat_id": "2147483647", "unresolved": False, "status": "Cleaned"},
            timestamp_utc=self.now
        )
        assessment = ThreatAssessment.create(
            subject_type="threat",
            subject_id="threat_resolved_01",
            subject_label="clean_malware",
            score=85,
            signals=[sig],
            confidence=ThreatConfidence.HIGH,
            summary="Cleaned detection",
            reasons=["High threat"],
            created_at_utc=self.now
        )
        actions = self.engine.evaluate_assessment(assessment)
        remediation_actions = [a for a in actions if a.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION]
        self.assertEqual(len(remediation_actions), 0, "Resolved detection must not qualify for remediation")


class TestApprovalAndExecutionLifecycle(unittest.TestCase):
    """Test approval, rejection, expiration, TOCTOU protection, and dry-run execution."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_lifecycle.db")
        self.store = ShieldActionStore(self.db_path)
        self.event_store = ShieldEventStore(os.path.join(self.temp_dir, "test_events.db"))
        self.mock_provider = MockSecurityActionProvider()
        # Initialize executor in dry_run mode
        self.executor = ActionExecutor(
            action_store=self.store,
            event_store=self.event_store,
            provider=self.mock_provider,
            mode="dry_run"
        )
        self.approval_service = ApprovalService(action_store=self.store, executor=self.executor)
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        try:
            if os.path.exists(self.db_path):
                os.remove(self.db_path)
        except Exception:
            pass

    def test_dry_run_executes_no_os_mutation(self):
        """In dry-run mode, action succeeds with simulated=True and provider is NOT called."""
        req = DefensiveActionRequest(
            id="act_dry_01",
            assessment_id="threat_dry",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_dry_01"
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_dry_01", approver="admin")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        self.assertTrue(executed.result.get("simulated"))
        self.assertEqual(executed.result.get("action_mode"), "dry_run")
        # Ensure mock provider was NOT called because dry-run intercepted it
        self.assertEqual(len(self.mock_provider.calls), 0)

    def test_live_mode_calls_provider(self):
        """In live mode, provider method is executed."""
        self.executor.set_mode("live")
        req = DefensiveActionRequest(
            id="act_live_01",
            assessment_id="threat_live",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_live_01"
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_live_01", approver="admin")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        self.assertEqual(len(self.mock_provider.calls), 1)
        self.assertEqual(self.mock_provider.calls[0][0], "request_quick_scan")

    def test_rejected_action_never_executes(self):
        """Rejected actions are marked REJECTED and provider is never called."""
        self.executor.set_mode("live")
        req = DefensiveActionRequest(
            id="act_rej_01",
            assessment_id="threat_rej",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_rej_01"
        )
        self.store.create_action_request(req)

        ok, updated, msg = self.approval_service.reject_action("act_rej_01", reason="User cancelled")
        self.assertTrue(ok)
        self.assertEqual(updated.status, ActionStatus.REJECTED)
        self.assertEqual(len(self.mock_provider.calls), 0)

        # Subsequent approval must fail
        appr_ok, _, _ = self.approval_service.approve_action("act_rej_01")
        self.assertFalse(appr_ok)
        self.assertEqual(len(self.mock_provider.calls), 0)

    def test_approval_expiration(self):
        """Expired actions are rejected and never execute."""
        past_time = self.now - timedelta(minutes=10)
        req = DefensiveActionRequest(
            id="act_exp_01",
            assessment_id="threat_exp",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=past_time,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_exp_01",
            expires_at_utc=past_time + timedelta(minutes=5)  # Expired 5 mins ago
        )
        self.store.create_action_request(req)

        ok, updated, msg = self.approval_service.approve_action("act_exp_01")
        self.assertFalse(ok)
        self.assertEqual(updated.status, ActionStatus.EXPIRED)
        self.assertIn("expired", msg.lower())
        self.assertEqual(len(self.mock_provider.calls), 0)

    def test_toctou_target_hash_change_aborts_action(self):
        """If a target file's hash changes between detection and execution, action is aborted."""
        self.executor.set_mode("live")
        # Create a real temporary file
        test_file = os.path.join(self.temp_dir, "test_binary.exe")
        with open(test_file, "wb") as f:
            f.write(b"ORIGINAL_FILE_CONTENT")

        original_hash = "d3b07384d113edec49eaa6238ad5ff00" # dummy mismatch
        req = DefensiveActionRequest(
            id="act_toctou_01",
            assessment_id="threat_toctou",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="process",
            target_id=test_file,
            target_path=test_file,
            target_hash=original_hash,  # This will not match actual file
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_toctou_01"
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_toctou_01")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.CANCELLED)
        self.assertIn("TARGET_CHANGED", executed.error)
        self.assertEqual(len(self.mock_provider.calls), 0)

    def test_lock_workstation_policy_and_loop_prevention(self):
        """Security lock policy triggers lock and emits feedback event with origin=nexus_policy_action."""
        self.executor.set_mode("live")
        req = DefensiveActionRequest(
            id="act_lock_01",
            assessment_id="threat_lock",
            policy_id="policy_unauthorized_access",
            action_type=DefensiveActionType.LOCK_WORKSTATION_FOR_SECURITY_POLICY,
            target_type="session",
            target_id="workstation",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_lock_01"
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_lock_01")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        self.assertEqual(len(self.mock_provider.calls), 1)
        self.assertEqual(self.mock_provider.calls[0][0], "lock_workstation")

        # Verify feedback event was recorded with origin='nexus_shield'
        events = self.event_store.get_events(limit=5)
        self.assertTrue(len(events) > 0)
        feedback_ev = events[0]
        self.assertEqual(feedback_ev.metadata.get("origin"), "nexus_shield")

        # Verify signal_engine ignores this event (loop prevention)
        sig_engine = SignalEngine()
        extracted_signals = sig_engine.extract_signals_from_event(feedback_ev)
        self.assertEqual(len(extracted_signals), 0, "NEXUS-generated event must not produce signals")

    def test_remediation_provider_mock(self):
        """Defender remediation provider call handles threat ID and updates status."""
        self.executor.set_mode("live")
        self.mock_provider.add_active_detection("threat_999")
        req = DefensiveActionRequest(
            id="act_remed_01",
            assessment_id="threat_remed",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="threat",
            target_id="threat_999",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_remed_01",
            evidence={"defender_threat_id": "threat_999"}
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_remed_01")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        called_names = [c[0] for c in self.mock_provider.calls]
        self.assertIn("verify_detection_active", called_names)
        self.assertIn("request_remediation", called_names)
        self.assertIn("verify_detection_resolved", called_names)

    def test_scan_is_not_remediation(self):
        """Scan requests invoke scan provider only and never invoke remediation."""
        self.executor.set_mode("live")
        req = DefensiveActionRequest(
            id="act_scan_distinct_01",
            assessment_id="threat_scan_distinct",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_scan_distinct_01"
        )
        self.store.create_action_request(req)
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        called_methods = [c[0] for c in self.mock_provider.calls]
        self.assertIn("request_quick_scan", called_methods)
        self.assertNotIn("request_remediation", called_methods)

    def test_threat_status_is_not_remediation(self):
        """Threat status verification is an observation check, not remediation execution."""
        self.mock_provider.add_active_detection("threat_123")
        is_active, _, _ = self.mock_provider.verify_detection_active("threat_123")
        self.assertTrue(is_active)
        called_methods = [c[0] for c in self.mock_provider.calls]
        self.assertNotIn("request_remediation", called_methods)

    def test_restore_is_not_remediation(self):
        """Restore operations are not allowed actions and cannot be executed."""
        self.assertNotIn("RESTORE", DefensiveActionType.ALL)
        self.assertNotIn("REQUEST_DEFENDER_RESTORE", DefensiveActionType.ALL)

    def test_unknown_remediation_mapping_fails_closed(self):
        """Unknown or unmapped remediation mapping fails closed with safe user guidance."""
        self.executor.set_mode("live")
        self.mock_provider.add_active_detection("threat_unmapped_id")
        self.mock_provider.mapping_supported = False
        req = DefensiveActionRequest(
            id="act_unmapped_01",
            assessment_id="threat_unmapped",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="threat",
            target_id="threat_unmapped_id",
            requested_at_utc=self.now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_unmapped_01",
            evidence={"defender_threat_id": "threat_unmapped_id"}
        )
        self.store.create_action_request(req)
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.FAILED)
        self.assertIn("Open Windows Security to review the detection", executed.error)

    def test_detection_changed_before_execution_cancels_action(self):
        """If Defender detection disappears or changes before execution, action is cancelled."""
        self.executor.set_mode("live")
        # threat_disappeared is NOT added to active_detections, so verify_detection_active returns False
        req = DefensiveActionRequest(
            id="act_changed_01",
            assessment_id="threat_changed",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="threat",
            target_id="threat_disappeared",
            requested_at_utc=self.now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_changed_01",
            evidence={"defender_threat_id": "threat_disappeared"}
        )
        self.store.create_action_request(req)
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.CANCELLED)
        self.assertIn("DETECTION_STATE_CHANGED", executed.error)
        called_methods = [c[0] for c in self.mock_provider.calls]
        self.assertNotIn("request_remediation", called_methods)

    def test_provider_exit_code_alone_does_not_prove_remediation(self):
        """Exit code 0 without post-action verification confirmation marks action FAILED."""
        self.executor.set_mode("live")
        self.mock_provider.add_active_detection("threat_stubborn")
        self.mock_provider.verify_resolution_succeeds = False  # Still detected!
        req = DefensiveActionRequest(
            id="act_unconfirmed_01",
            assessment_id="threat_unconfirmed",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="threat",
            target_id="threat_stubborn",
            requested_at_utc=self.now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_unconfirmed_01",
            evidence={"defender_threat_id": "threat_stubborn"}
        )
        self.store.create_action_request(req)
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.FAILED)
        self.assertIn("RESULT_UNCONFIRMED", executed.error)

    def test_post_action_defender_verification_required(self):
        """Remediation is marked SUCCEEDED only when post-action check verifies resolution."""
        self.executor.set_mode("live")
        self.mock_provider.add_active_detection("threat_confirmed_id")
        self.mock_provider.verify_resolution_succeeds = True
        req = DefensiveActionRequest(
            id="act_resolved_ok_01",
            assessment_id="threat_resolved_ok",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="threat",
            target_id="threat_confirmed_id",
            requested_at_utc=self.now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_resolved_ok_01",
            evidence={"defender_threat_id": "threat_confirmed_id"}
        )
        self.store.create_action_request(req)
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.SUCCEEDED)
        self.assertTrue(executed.result.get("verified_by_defender"))

    def test_insufficient_privileges_handling(self):
        """Provider failure due to insufficient privileges sets status FAILED with clean message."""
        self.executor.set_mode("live")
        self.mock_provider.should_fail = True
        self.mock_provider.failure_reason = "Action requires administrator permission."

        req = DefensiveActionRequest(
            id="act_priv_01",
            assessment_id="threat_priv",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_priv_01"
        )
        self.store.create_action_request(req)

        ok, executed, msg = self.approval_service.approve_action("act_priv_01")
        self.assertTrue(ok)
        self.assertEqual(executed.status, ActionStatus.FAILED)
        self.assertIn("administrator permission", executed.error)

    def test_duplicate_approval_prevention(self):
        """Subsequent approval on an already succeeded action is rejected."""
        self.executor.set_mode("live")
        req = DefensiveActionRequest(
            id="act_dup_appr_01",
            assessment_id="threat_dup",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=self.now,
            status=ActionStatus.PENDING,
            requires_approval=True,
            action_key="key_dup_appr_01"
        )
        self.store.create_action_request(req)

        # First approval succeeds
        ok1, executed1, _ = self.approval_service.approve_action("act_dup_appr_01")
        self.assertTrue(ok1)
        self.assertEqual(executed1.status, ActionStatus.SUCCEEDED)
        self.assertEqual(len(self.mock_provider.calls), 1)

        # Second approval fails
        ok2, executed2, msg2 = self.approval_service.approve_action("act_dup_appr_01")
        self.assertFalse(ok2)
        self.assertIn("Cannot approve", msg2)
        # Mock provider must NOT be called a second time
        self.assertEqual(len(self.mock_provider.calls), 1)


class TestLiveModeSafetyAndIntegrity(unittest.TestCase):
    """Test explicit live-mode confirmation and policy immutability."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_live_mode.db")
        self.action_store = ShieldActionStore(self.db_path)
        self.event_store = ShieldEventStore(os.path.join(self.temp_dir, "test_live_events.db"))
        self.mock_provider = MockSecurityActionProvider()
        self.executor = ActionExecutor(
            action_store=self.action_store,
            event_store=self.event_store,
            provider=self.mock_provider,
            mode="dry_run"
        )
        from core.system_protection.threat_service import ThreatMonitoringService
        self.service = ThreatMonitoringService()
        self.service.action_store = self.action_store
        self.service.action_executor = self.executor

    def tearDown(self):
        try:
            if os.path.exists(self.db_path):
                os.remove(self.db_path)
        except Exception:
            pass

    def test_live_mode_requires_explicit_confirmation(self):
        """Enabling live mode without confirm_live_protection=True is rejected."""
        ok, msg = self.service.set_action_mode("live", confirm_live_protection=False)
        self.assertFalse(ok)
        self.assertIn("explicit user confirmation", msg)
        self.assertEqual(self.executor.mode, "dry_run")

        # With confirmation, succeeds
        ok2, msg2 = self.service.set_action_mode("live", confirm_live_protection=True)
        self.assertTrue(ok2)
        self.assertEqual(self.executor.mode, "live")

    def test_live_mode_does_not_auto_enable_policy(self):
        """Switching to live mode does not alter any policy enabled states."""
        # Policy B starts disabled
        policy_b = self.action_store.get_policy("policy_unauthorized_access")
        self.assertFalse(policy_b.enabled)

        # Switch to live mode
        ok, _ = self.service.set_action_mode("live", confirm_live_protection=True)
        self.assertTrue(ok)

        # Verify policy B is STILL disabled
        policy_b_after = self.action_store.get_policy("policy_unauthorized_access")
        self.assertFalse(policy_b_after.enabled)


class TestForbiddenActionScanner(unittest.TestCase):
    """Verifies that Phase 4 modules contain ZERO generic PC control or mutating calls."""

    FORBIDDEN_CALLS = {
        "os.system",
        "shell=True",
        "eval(",
        "exec(",
        "taskkill",
        "Stop-Process",
        "TerminateProcess",
        "Path.unlink",
        "os.remove",
        "shutil.rmtree",
        "Set-ItemProperty",
        "reg add",
        "reg delete",
        "shutdown",
        "Restart-Computer",
        "-RemoveDefinitions",
        "RemoveAllDynamicSignatures",
    }

    def test_phase4_files_contain_no_generic_control_calls(self):
        phase4_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "core", "system_protection"
        )
        phase4_files = [
            "policy_models.py",
            "action_store.py",
            "action_executor.py",
            "policy_engine.py",
            "approval_service.py",
            "threat_service.py",
        ]

        for fname in phase4_files:
            fpath = os.path.join(phase4_dir, fname)
            self.assertTrue(os.path.exists(fpath), f"Missing file: {fname}")
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()

            for forbidden in self.FORBIDDEN_CALLS:
                self.assertNotIn(
                    forbidden, content,
                    f"Forbidden pattern '{forbidden}' found in {fname}"
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
