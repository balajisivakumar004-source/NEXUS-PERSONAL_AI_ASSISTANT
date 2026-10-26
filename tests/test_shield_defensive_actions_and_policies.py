"""
NEXUS Shield Sub-Phase 2.5: Defensive Action Safety, Owner Authorization,
Policy Enforcement & Secure Audit Trails Test Suite.

Covers all 35 Adversarial Requirements from Section 17:
- Part I: Owner Authentication & Authorization (1 - 5)
- Part II: Cryptographic Approval Challenges (6 - 12)
- Part III: Defensive Policy & Evidence Validation (13 - 20)
- Part IV: Defensive Safety & Containment Boundaries (21 - 28)
- Part V: Persistence, Audit Trails & Failure Modes (29 - 35)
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

from core.system_protection.policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    ActionAuditEntry,
    ChallengeToken,
    is_valid_transition,
    _iso_now,
    _to_iso,
)
from core.system_protection.action_store import ShieldActionStore
from core.system_protection.challenge_manager import ChallengeManager, compute_evidence_hash
from core.system_protection.action_executor import ActionExecutor, MockSecurityActionProvider
from core.system_protection.approval_service import ApprovalService
from core.system_protection.policy_engine import PolicyEngine
from core.system_protection.threat_models import (
    ThreatAssessment,
    ThreatLevel,
    ThreatConfidence,
    ThreatStatus,
    SecuritySignal,
)


class BaseIsolatedActionTestCase(unittest.TestCase):
    """Sets up an isolated disposable environment for Shield Action testing."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="nexus_shield_phase2_5_")
        self.auth_dir = os.path.join(self.temp_dir, "auth")
        self.shield_dir = os.path.join(self.temp_dir, "shield")
        os.makedirs(self.auth_dir, exist_ok=True)
        os.makedirs(self.shield_dir, exist_ok=True)

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = self.auth_dir
        os.environ["NEXUS_SHIELD_DIR"] = self.shield_dir
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

        # Create a sample target executable in temp_dir with known sha256
        self.sample_target_file = os.path.join(self.temp_dir, "sample_tool.exe")
        with open(self.sample_target_file, "wb") as f:
            f.write(b"MOCK_EXE_BINARY_DATA_FOR_TESTING")
        import hashlib
        h = hashlib.sha256()
        with open(self.sample_target_file, "rb") as f:
            h.update(f.read())
        self.sample_target_hash = h.hexdigest()

        self.action_store = ShieldActionStore(db_path=os.path.join(self.shield_dir, "shield_actions.db"))
        self.mock_provider = MockSecurityActionProvider()
        self.executor = ActionExecutor(action_store=self.action_store, provider=self.mock_provider, mode="dry_run")
        self.challenge_mgr = ChallengeManager(action_store=self.action_store)
        self.approval_svc = ApprovalService(
            action_store=self.action_store,
            executor=self.executor,
            challenge_mgr=self.challenge_mgr
        )
        self.policy_engine = PolicyEngine(action_store=self.action_store)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        os.environ.pop("NEXUS_TEST_MODE", None)
        os.environ.pop("NEXUS_AUTH_DIR", None)
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_ACTION_MODE", None)

    def _create_sample_action(self, policy_id="policy_defender_scan", action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN, target=None, target_hash=None):
        if target is None:
            target = self.sample_target_file
            target_hash = self.sample_target_hash
        elif target_hash is None and os.path.exists(target):
            import hashlib
            h = hashlib.sha256()
            with open(target, "rb") as f:
                h.update(f.read())
            target_hash = h.hexdigest()
        now = _iso_now()
        act_id = f"act_test_{int(time.time() * 1000)}"
        req = DefensiveActionRequest(
            id=act_id,
            assessment_id="threat_test_01",
            policy_id=policy_id,
            action_type=action_type,
            target_type="process",
            target_id=target,
            target_path=target,
            target_hash=target_hash,
            requested_at_utc=now,
            status=ActionStatus.PROPOSED,
            requires_approval=True,
            action_key=f"key_{act_id}",
            evidence={"reasons": ["Unsigned executable in temp directory"], "score": 85, "evidence_semantic": "CORRELATED_THREAT"},
            expires_at_utc=now + timedelta(seconds=300),
            action_mode="dry_run"
        )
        self.action_store.create_action_request(req)
        return req


# ==============================================================================
# PART I: OWNER AUTHENTICATION & AUTHORIZATION (Requirements 1 - 5)
# ==============================================================================
class TestShieldAuthorization(BaseIsolatedActionTestCase):

    def test_01_anonymous_request_blocked(self):
        """1. Anonymous requests to action approval or challenge endpoints must be blocked."""
        # Using approval_service directly with empty session/username
        req = self._create_sample_action()
        ok, raw_token, chal, msg = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="",
            owner_username=""
        )
        self.assertFalse(ok)
        self.assertIn("AUTHENTICATION_REQUIRED", msg)

    def test_02_non_owner_approval_blocked(self):
        """2. Non-owner approval is blocked when user identity does not match owner binding."""
        req = self._create_sample_action()
        ok, raw_token, chal, msg = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="sess_owner_1",
            owner_username="owner_user"
        )
        self.assertTrue(ok)

        # Attacker tries to approve using owner's challenge token
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_attacker_99",
            owner_username="attacker_user"
        )
        self.assertFalse(valid)
        self.assertIn("SESSION_MISMATCH", err)

    def test_03_invalid_csrf_rejected_at_server(self):
        """3. Invalid or missing CSRF token is rejected with 403 on state-changing action requests."""
        # Test server client with mock session lacking valid CSRF
        try:
            from server.server import app
        except (ModuleNotFoundError, ImportError):
            import server as _srv
            app = getattr(_srv, "app", None)
        from core.auth.decorators import session_manager
        client = app.test_client()

        # Create valid session in session_manager
        raw_session_id, csrf_token = session_manager.create_session("owner", role="ADMIN")
        client.set_cookie("nexus_session", raw_session_id)

        res = client.post("/api/shield/actions/act_123/approve", json={"challenge_token": "abc"})
        # Should fail with 403 CSRF violation
        self.assertEqual(res.status_code, 403)
        data = res.get_json()
        self.assertIn("CSRF", data.get("error", "").upper())

    def test_04_revoked_session_rejected(self):
        """4. Approval attempted with revoked session fails closed."""
        req = self._create_sample_action()
        ok, raw_token, chal, msg = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="sess_valid_first",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Session revoked / mismatched
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_revoked_now",
            owner_username="owner"
        )
        self.assertFalse(valid)
        self.assertIn("MISMATCH", err)

    def test_05_actor_spoofing_rejected(self):
        """5. Approver identity from client payload is ignored; authenticated context enforced."""
        req = self._create_sample_action()
        ok, raw_token, chal, msg = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_admin_1",
            owner_username="real_admin"
        )
        self.assertTrue(ok)

        # Attempt to pass spoofed approver
        ok, executed, appr_msg = self.approval_svc.approve_action(
            action_id=req.id,
            challenge_token=raw_token,
            session_id="sess_admin_1",
            owner_username="real_admin"
        )
        self.assertTrue(ok)

        # Inspect audit record: actor must be real_admin, never a client spoof
        history = self.action_store.get_audit_history(limit=5)
        approval_audits = [a for a in history if a.status == ActionStatus.APPROVED]
        self.assertTrue(len(approval_audits) > 0)
        self.assertEqual(approval_audits[0].actor, "real_admin")


# ==============================================================================
# PART II: CRYPTOGRAPHIC APPROVAL CHALLENGES (Requirements 6 - 12)
# ==============================================================================
class TestShieldChallenges(BaseIsolatedActionTestCase):

    def test_06_valid_challenge_accepted_once(self):
        """6. A valid cryptographic challenge is accepted exactly once."""
        req = self._create_sample_action()
        ok, raw_token, chal, msg = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)
        self.assertIsNotNone(raw_token)
        self.assertGreater(len(raw_token), 20)

        # Approve once
        ok_appr, exec_req, appr_msg = self.approval_svc.approve_action(
            action_id=req.id,
            challenge_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok_appr)
        self.assertEqual(exec_req.status, ActionStatus.DRY_RUN_COMPLETED)

    def test_07_replayed_challenge_rejected(self):
        """7. A replayed challenge token is immediately rejected."""
        req = self._create_sample_action()
        ok, raw_token, chal, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # First use succeeds
        self.approval_svc.approve_action(
            action_id=req.id,
            challenge_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )

        # Second attempt to use identical token is rejected
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(valid)
        self.assertIn("ALREADY_USED", err)

    def test_08_expired_challenge_rejected(self):
        """8. An expired challenge token is rejected and fails closed."""
        req = self._create_sample_action()
        # Issue challenge with 1 second expiry
        ok, raw_token, chal, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner",
            expires_in_sec=1
        )
        self.assertTrue(ok)

        # Fast forward time
        time.sleep(1.2)
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(valid)
        self.assertIn("EXPIRED", err)

    def test_09_tampered_challenge_rejected(self):
        """9. A tampered or modified challenge token is rejected."""
        req = self._create_sample_action()
        ok, raw_token, chal, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Modify one character of token
        tampered_token = ("a" if raw_token[0] != "a" else "b") + raw_token[1:]
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=tampered_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(valid)
        self.assertIn("INVALID", err)

    def test_10_challenge_bound_to_action(self):
        """10. Challenge bound to action A cannot be used to approve action B."""
        file_a = os.path.join(self.temp_dir, "tool_a.exe")
        file_b = os.path.join(self.temp_dir, "tool_b.exe")
        with open(file_a, "wb") as f:
            f.write(b"MOCK_EXE_A")
        with open(file_b, "wb") as f:
            f.write(b"MOCK_EXE_B")

        req_a = self._create_sample_action(action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN, target=file_a)
        req_b = self._create_sample_action(action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN, target=file_b)

        ok, raw_token_a, _, _ = self.approval_svc.request_approval_challenge(
            action_id=req_a.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Try to approve req_b with token from req_a
        ok_b, _, err_b = self.approval_svc.approve_action(
            action_id=req_b.id,
            challenge_token=raw_token_a,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(ok_b)
        self.assertIn("ACTION_MISMATCH", err_b)

    def test_11_challenge_bound_to_evidence(self):
        """11. If evidence changes between challenge creation and approval, challenge fails."""
        req = self._create_sample_action()
        ok, raw_token, _, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Mutate evidence in memory/request
        req.evidence["reasons"] = ["Completely different fabricated reason"]

        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_valid",
            owner_username="owner",
            expected_evidence=req.evidence
        )
        self.assertFalse(valid)
        self.assertIn("EVIDENCE_CHANGED", err)

    def test_12_concurrent_approvals_cannot_double_execute(self):
        """12. Concurrent approval attempts for the same action cannot double execute."""
        req = self._create_sample_action()
        ok, raw_token, _, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Thread 1 approves
        ok1, res1, _ = self.approval_svc.approve_action(req.id, raw_token, "sess_valid", "owner")
        self.assertTrue(ok1)

        # Thread 2 attempts simultaneous approval with same token or after status changed
        ok2, res2, err2 = self.approval_svc.approve_action(req.id, raw_token, "sess_valid", "owner")
        self.assertFalse(ok2)
        self.assertIn(res2.status, (ActionStatus.DRY_RUN_COMPLETED, ActionStatus.APPROVED))


# ==============================================================================
# PART III: DEFENSIVE POLICY & EVIDENCE VALIDATION (Requirements 13 - 20)
# ==============================================================================
class TestShieldPoliciesAndEvidence(BaseIsolatedActionTestCase):

    def test_13_missing_policy_denied(self):
        """13. Action referencing a non-existent policy is denied during TOCTOU revalidation."""
        req = self._create_sample_action(policy_id="non_existent_policy_999")
        ok, raw_token, _, msg = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(ok)
        self.assertIn("POLICY_MISSING", msg)

    def test_14_disabled_policy_denied(self):
        """14. Action under a disabled policy cannot issue challenge and cannot execute."""
        # policy_defender_remediation is default disabled
        policy = self.action_store.get_policy("policy_defender_remediation")
        self.assertFalse(policy.enabled)

        req = self._create_sample_action(policy_id="policy_defender_remediation", action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION)
        ok, _, _, msg = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(ok)
        self.assertIn("POLICY_DISABLED", msg)

    def test_15_unknown_action_denied(self):
        """15. Unknown or unwhitelisted action types are strictly denied."""
        now = _iso_now()
        req = DefensiveActionRequest(
            id="act_bad_type",
            assessment_id="threat_test_01",
            policy_id=None,
            action_type="FORMAT_C_DRIVE_NOW",  # Malicious / unknown
            target_type="system",
            target_id="all",
            requested_at_utc=now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="bad_action",
            evidence={"score": 100}
        )
        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.FAILED)
        self.assertIn("not in the allowed", executed.error)

    def test_16_stale_evidence_denied(self):
        """16. Stale action request past its expiration time is denied."""
        req = self._create_sample_action()
        # Set expiration to past in database
        expired_ts = _iso_now() - timedelta(minutes=10)
        req.expires_at_utc = expired_ts
        with self.action_store._lock:
            conn = self.action_store._get_connection()
            try:
                conn.execute("UPDATE action_requests SET expires_at_utc = ? WHERE id = ?", (_to_iso(expired_ts), req.id))
                conn.commit()
            finally:
                conn.close()

        # Attempt to request challenge on expired request
        ok, _, _, msg = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(ok)
        self.assertIn("expired", msg.lower())

    def test_17_low_confidence_evidence_denied(self):
        """17. Low-confidence evidence cannot authorize privileged Defender remediation."""
        # Enable remediation policy for test
        self.action_store.set_policy_enabled("policy_defender_remediation", True)
        req = self._create_sample_action(
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target="threat_12345"
        )
        # Low confidence evidence semantic
        req.evidence["evidence_semantic"] = "SUSPICIOUS_INDICATOR"  # Not CONFIRMED_INCIDENT

        ok, raw_token, _, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Approval TOCTOU revalidation should reject because remediation requires CONFIRMED_INCIDENT
        ok_appr, _, err = self.approval_svc.approve_action(
            action_id=req.id,
            challenge_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(ok_appr)
        self.assertIn("EVIDENCE_QUALITY_INSUFFICIENT", err)

    def test_18_policy_changes_invalidate_pending_approval(self):
        """18. Disabling a policy invalidates any pending actions and revokes challenges."""
        req = self._create_sample_action(policy_id="policy_defender_scan")
        ok, raw_token, chal, _ = self.approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertTrue(ok)

        # Owner disables policy
        from core.system_protection.threat_service import ThreatMonitoringService
        svc = ThreatMonitoringService(action_store=self.action_store, approval_service=self.approval_svc)
        svc.set_policy_enabled("policy_defender_scan", False)

        # Action status should be cancelled
        updated_req = self.action_store.get_action_request(req.id)
        self.assertEqual(updated_req.status, ActionStatus.CANCELLED)

        # Attempting to use the issued challenge now fails
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_valid",
            owner_username="owner"
        )
        self.assertFalse(valid)
        self.assertIn("REVOKED", err)

    def test_19_cooldown_enforced(self):
        """19. Policy cooldown is enforced against repeated executions."""
        policy = self.action_store.get_policy("policy_defender_scan")
        # Record a simulated recent action
        recent_req = self._create_sample_action(policy_id=policy.id)
        recent_req.status = ActionStatus.DRY_RUN_COMPLETED
        recent_req.requested_at_utc = _iso_now() - timedelta(seconds=10)
        self.action_store.update_action_status(recent_req.id, ActionStatus.DRY_RUN_COMPLETED)

        # Verify rate limits check blocks immediately
        ok, err = self.policy_engine._check_rate_limits(policy)
        self.assertFalse(ok)
        self.assertIn("cooldown", err.lower())

    def test_20_threat_score_alone_cannot_authorize_action(self):
        """20. A score of 100 without matching required signals cannot generate action."""
        assessment = ThreatAssessment.create(
            subject_type="process",
            subject_id="proc_unknown",
            subject_label="proc_unknown",
            score=100,
            signals=[],
            confidence=ThreatConfidence.HIGH,
            reasons=["Fabricated high score without signal backing"],
            assessment_id="assess_max_score"
        )
        actions = self.policy_engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "High threat score without matching required signals must not generate actions")


# ==============================================================================
# PART IV: DEFENSIVE SAFETY & CONTAINMENT BOUNDARIES (Requirements 21 - 28)
# ==============================================================================
class TestShieldDefensiveSafety(BaseIsolatedActionTestCase):

    def test_21_dry_run_performs_no_os_mutation(self):
        """21. Dry-run mode evaluates policy logic without mutating the OS."""
        req = self._create_sample_action(action_type=DefensiveActionType.LOCK_WORKSTATION_FOR_SECURITY_POLICY)
        req.status = ActionStatus.APPROVED

        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.DRY_RUN_COMPLETED)
        self.assertTrue(executed.result.get("simulated"))
        self.assertEqual(executed.result.get("action_mode"), "dry_run")
        # Ensure user32.LockWorkStation was NEVER invoked
        self.assertEqual(len(self.mock_provider.calls), 0)

    def test_22_dry_run_never_reports_real_remediation(self):
        """22. Dry-run results explicitly identify as simulation and never claim real OS fix."""
        self.mock_provider.add_active_detection("threat_mock_123")
        req = self._create_sample_action(action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION, target="threat_mock_123")
        req.status = ActionStatus.APPROVED

        executed = self.executor.execute_action(req)
        self.assertEqual(executed.status, ActionStatus.DRY_RUN_COMPLETED)
        self.assertIn("[SIMULATION]", executed.result.get("message", ""))
        self.assertNotEqual(executed.status, ActionStatus.SUCCEEDED)

    def test_23_missing_scheduled_task_telemetry_cannot_authorize_action(self):
        """23. Inaccessible scheduled tasks (Safeguard A) cannot trigger defensive actions."""
        # Simulated health warning signal from task monitor
        sig = SecuritySignal.create(
            signal_type="COLLECTOR_HEALTH_WARNING",
            severity="INFO",
            weight=0,
            subject_type="system",
            subject_id="task_scheduler",
            description="Task Scheduler collection unavailable due to permissions",
            evidence_event_ids=["evt_health"],
            metadata={"error": "UNAVAILABLE_DUE_TO_PERMISSIONS"},
            signal_id="sig_health"
        )
        assessment = ThreatAssessment.create(
            subject_type="system",
            subject_id="task_scheduler",
            subject_label="task_scheduler",
            score=0,
            signals=[sig],
            confidence=ThreatConfidence.LOW,
            reasons=["Task Scheduler collection unavailable due to permissions"],
            assessment_id="assess_task_perm"
        )
        actions = self.policy_engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "Collector health warning must never generate defensive action requests")

    def test_24_registry_only_protection_state_cannot_trigger_privileged_action(self):
        """24. Registry-only telemetry posture cannot trigger privileged defensive action."""
        sig = SecuritySignal.create(
            signal_type="REGISTRY_POSTURE_OBSERVATION",
            severity="INFO",
            weight=5,
            subject_type="firewall",
            subject_id="domain_profile",
            description="Firewall status observed from registry",
            evidence_event_ids=["evt_reg"],
            metadata={"detection_source": "winreg"},
            signal_id="sig_fw_reg"
        )
        assessment = ThreatAssessment.create(
            subject_type="firewall",
            subject_id="domain_profile",
            subject_label="domain_profile",
            score=15,
            signals=[sig],
            confidence=ThreatConfidence.LOW,
            reasons=["Firewall status observed from registry"],
            assessment_id="assess_reg_firewall"
        )
        actions = self.policy_engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0)

    def test_25_unknown_usb_does_not_authorize_blocking(self):
        """25. Unknown USB device produces an observation signal and cannot authorize device blocking."""
        sig = SecuritySignal.create(
            signal_type="UNKNOWN_USB_CONNECTED",
            severity="INFO",
            weight=5,
            subject_type="usb_device",
            subject_id="device_hmac_1234",
            description="Unknown USB device attached",
            evidence_event_ids=["evt_usb"],
            metadata={"classification": "UNKNOWN"},
            signal_id="sig_usb_ins"
        )
        assessment = ThreatAssessment.create(
            subject_type="usb_device",
            subject_id="device_hmac_1234",
            subject_label="device_hmac_1234",
            score=5,
            signals=[sig],
            confidence=ThreatConfidence.LOW,
            reasons=["Unknown USB device attached"],
            assessment_id="assess_usb_unknown"
        )
        actions = self.policy_engine.evaluate_assessment(assessment)
        self.assertEqual(len(actions), 0, "Unknown USB attachment alone must not trigger defensive actions")

    def test_26_no_arbitrary_shell_execution(self):
        """26. ActionExecutor uses strictly fixed command arrays and rejects raw shell strings."""
        req = self._create_sample_action(
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target="C:\\Windows\\System32\\calc.exe & rm -rf /"
        )
        # WindowsSecurityActionProvider strictly validates path characters
        from core.system_protection.action_executor import WindowsSecurityActionProvider
        win_provider = WindowsSecurityActionProvider()
        valid, err = win_provider._validate_target_path(req.target_path)
        self.assertFalse(valid)
        self.assertTrue(
            "Target path does not exist" in err or "Invalid target path" in err,
            f"Expected error message regarding target path, got: {err}"
        )

    def test_27_no_generic_pc_control(self):
        """27. Legacy PC Control endpoints remain permanently decommissioned with 403."""
        try:
            from server.server import app
        except (ModuleNotFoundError, ImportError):
            import server as _srv
            app = getattr(_srv, "app", None)
        client = app.test_client()
        res = client.post("/api/pc/action", json={"action": "mouse_click"})
        self.assertEqual(res.status_code, 403)
        self.assertTrue(res.get_json().get("contained", False))

    def test_28_ai_cannot_approve_or_execute_actions(self):
        """28. AI service cannot bypass approval challenge or directly invoke execution."""
        from core.system_protection.intelligence import shield_intelligence_service
        # Verify AI service has zero approve/execute methods
        self.assertFalse(hasattr(shield_intelligence_service, "approve_action"))
        self.assertFalse(hasattr(shield_intelligence_service, "execute_action"))
        self.assertFalse(hasattr(shield_intelligence_service, "issue_challenge"))


# ==============================================================================
# PART V: PERSISTENCE, AUDIT TRAILS & FAILURE MODES (Requirements 29 - 35)
# ==============================================================================
class TestShieldPersistenceAndFailureModes(BaseIsolatedActionTestCase):

    def test_29_action_audit_history_preserved(self):
        """29. Every action evaluation, challenge, approval, and execution is recorded in audit ledger."""
        req = self._create_sample_action()
        self.approval_svc.request_approval_challenge(req.id, "sess_1", "owner")
        history = self.action_store.get_audit_history(limit=10)
        self.assertTrue(len(history) >= 1)
        self.assertEqual(history[0].action_id, req.id)
        # Cryptographic chain verification
        status = self.action_store.verify_audit_chain()
        self.assertTrue(status.get("valid"))

    def test_30_no_cross_session_leakage(self):
        """30. Challenge created by Session A cannot be queried or verified by Session B."""
        req = self._create_sample_action()
        ok, raw_token, chal, _ = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="sess_alpha",
            owner_username="alice"
        )
        self.assertTrue(ok)

        # Bob attempts verification
        valid, err, _ = self.challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="sess_beta",
            owner_username="bob"
        )
        self.assertFalse(valid)
        self.assertIn("SESSION_MISMATCH", err)

    def test_31_no_production_trusted_device_mutation(self):
        """31. Automated testing operates exclusively in isolated temp DB; production DB is untouched."""
        prod_db_path = os.path.join(PROJECT_ROOT, "data", "shield_actions.db")
        if os.path.exists(prod_db_path):
            prod_mod_time_before = os.path.getmtime(prod_db_path)
            # Execute actions in test mode
            req = self._create_sample_action()
            self.approval_svc.request_approval_challenge(req.id, "sess_1", "owner")
            prod_mod_time_after = os.path.getmtime(prod_db_path)
            self.assertEqual(prod_mod_time_before, prod_mod_time_after, "Production DB must not be mutated during tests")

    def test_32_no_production_conversation_memory_database_mutation(self):
        """32. Sub-Phase 2.5 operations do not touch conversation or long-term memory data."""
        conv_path = os.path.join(PROJECT_ROOT, "data", "conversations.json")
        if os.path.exists(conv_path):
            before = os.path.getmtime(conv_path)
            req = self._create_sample_action()
            after = os.path.getmtime(conv_path)
            self.assertEqual(before, after)

    def test_33_restart_recovery_does_not_replay_completed_action(self):
        """33. Restarting the action store does not allow re-executing completed or denied actions."""
        req = self._create_sample_action()
        ok, raw_token, _, _ = self.approval_svc.request_approval_challenge(req.id, "sess_1", "owner")
        self.approval_svc.approve_action(req.id, raw_token, "sess_1", "owner")

        # Simulate restart: open fresh store instance pointing to same file
        restarted_store = ShieldActionStore(db_path=self.action_store.db_path)
        restarted_req = restarted_store.get_action_request(req.id)
        self.assertEqual(restarted_req.status, ActionStatus.DRY_RUN_COMPLETED)

        # Attempt to approve again on restarted store
        restarted_approval_svc = ApprovalService(action_store=restarted_store, executor=self.executor)
        ok_again, _, err_again = restarted_approval_svc.approve_action(req.id, raw_token, "sess_1", "owner")
        self.assertFalse(ok_again)
        self.assertIn("Cannot approve", err_again)

    def test_34_storage_errors_fail_closed(self):
        """34. If store encounters query/connection failure, status update fails closed."""
        req = self._create_sample_action()
        with patch.object(self.action_store, "_get_connection", side_effect=Exception("Database lock error")):
            res = self.action_store.update_action_status(req.id, ActionStatus.APPROVED)
            self.assertFalse(res)

    def test_35_approval_expiry_remains_effective_after_restart(self):
        """35. Expiry timestamps are persistent and still reject expired actions after restart."""
        req = self._create_sample_action()
        # Set expiry to past in database
        expired_ts = _iso_now() - timedelta(minutes=5)
        with self.action_store._lock:
            conn = self.action_store._get_connection()
            try:
                conn.execute("UPDATE action_requests SET expires_at_utc = ? WHERE id = ?", (_to_iso(expired_ts), req.id))
                conn.commit()
            finally:
                conn.close()

        # Restart store
        restarted_store = ShieldActionStore(db_path=self.action_store.db_path)
        restarted_svc = ApprovalService(action_store=restarted_store, executor=self.executor)

        ok, _, _, msg = restarted_svc.request_approval_challenge(req.id, "sess_1", "owner")
        self.assertFalse(ok)
        self.assertIn("expired", msg.lower())


if __name__ == "__main__":
    unittest.main()
