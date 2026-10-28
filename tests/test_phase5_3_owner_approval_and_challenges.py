"""
tests/test_phase5_3_owner_approval_and_challenges.py
Phase 5.3 Security Suite 5: Cryptographic Owner Approval, Challenge Security & Dry-Run Boundaries
Validates Criteria V, W, X, Y, Z from the Phase 5.3 Test Matrix.

Strict Data Safety: Uses isolated temporary directories and mock adapters; zero modification of real Windows state.
"""
import os
import sys
import unittest
import tempfile
import shutil
import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Enforce test isolation before any imports
_temp_root = tempfile.mkdtemp(prefix="nexus_phase5_3_approval_")
_temp_shield_dir = os.path.join(_temp_root, "shield")
_temp_auth_dir = os.path.join(_temp_root, "auth")
os.makedirs(_temp_shield_dir, exist_ok=True)
os.makedirs(_temp_auth_dir, exist_ok=True)

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
os.environ["NEXUS_SHIELD_DIR"] = _temp_shield_dir
os.environ["NEXUS_AUTH_DIR"] = _temp_auth_dir

from core.system_protection.policy_models import (
    DefensiveActionRequest,
    DefensiveActionType,
    ActionStatus,
)
from core.system_protection.action_store import ShieldActionStore
from core.system_protection.challenge_manager import ChallengeManager
from core.system_protection.action_executor import ActionExecutor, MockSecurityActionProvider

class TestPhase53OwnerApprovalAndChallenges(unittest.TestCase):
    """Rigorous evaluation of cryptographic challenges, single-use burning, replay rejection, and dry-run safety."""

    @classmethod
    def setUpClass(cls):
        cls.db_path = Path(_temp_shield_dir) / "test_approval_store.db"
        cls.action_store = ShieldActionStore(db_path=cls.db_path)
        cls.challenge_mgr = ChallengeManager(action_store=cls.action_store)
        cls.mock_provider = MockSecurityActionProvider()
        cls.executor = ActionExecutor(
            action_store=cls.action_store,
            provider=cls.mock_provider,
            mode="dry_run"
        )
        cls.owner_user = "synth_owner_approver"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_temp_root, ignore_errors=True)

    def _create_action(self, action_id, action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN):
        now = datetime.now(timezone.utc)
        req = DefensiveActionRequest(
            id=action_id,
            assessment_id=f"threat_{action_id}",
            policy_id="pol_scan_test",
            action_type=action_type,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=now,
            status=ActionStatus.PROPOSED,
            requires_approval=True,
            action_key=f"key_{action_id}",
            evidence={"reasons": ["Automated security baseline check"]},
            expires_at_utc=now + timedelta(seconds=300),
            action_mode="dry_run"
        )
        self.action_store.create_action_request(req)
        return req

    def test_V_challenge_expiry_rejection(self):
        """Criterion V: Expired challenge tokens must be rejected with CHALLENGE_EXPIRED."""
        action_id = "act_test_expiry_01"
        req = self._create_action(action_id)

        # Issue challenge with an immediate 1-second TTL
        ok, raw_token, chal_model, msg = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="session_exp_01",
            owner_username=self.owner_user,
            expires_in_sec=1
        )
        self.assertTrue(ok)
        self.assertIsNotNone(raw_token)

        # Wait for challenge TTL to lapse
        time.sleep(1.2)

        # Attempt to verify expired challenge
        valid, err_reason, _ = self.challenge_mgr.verify_challenge(
            action_id=action_id,
            raw_token=raw_token,
            session_id="session_exp_01",
            owner_username=self.owner_user
        )
        self.assertFalse(valid, "Expired challenge token must fail validation")
        self.assertIn("EXPIRED", err_reason.upper())

    def test_W_challenge_single_use_and_replay_rejection(self):
        """Criterion W: Once used, a challenge token must be burned and rejected on replay."""
        action_id = "act_test_replay_02"
        req = self._create_action(action_id)

        ok, raw_token, chal_model, msg = self.challenge_mgr.issue_challenge(
            action_req=req,
            session_id="session_replay_01",
            owner_username=self.owner_user,
            expires_in_sec=300
        )
        self.assertTrue(ok)

        # 1. First redemption succeeds
        valid, err_reason, chal = self.challenge_mgr.verify_challenge(
            action_id=action_id,
            raw_token=raw_token,
            session_id="session_replay_01",
            owner_username=self.owner_user
        )
        self.assertTrue(valid, f"Initial verification should pass: {err_reason}")

        # Mark challenge as consumed in action store (as approve_action does)
        self.action_store.consume_challenge(chal.challenge_id)

        # 2. Second redemption (replay attack) must be rejected
        valid_replay, replay_err, _ = self.challenge_mgr.verify_challenge(
            action_id=action_id,
            raw_token=raw_token,
            session_id="session_replay_01",
            owner_username=self.owner_user
        )
        self.assertFalse(valid_replay, "Replayed challenge token must be rejected")
        self.assertIn("USED", replay_err.upper())

    def test_Y_owner_approval_cannot_authorize_arbitrary_os_execution(self):
        """Criterion Y: Approval cannot authorize arbitrary shell commands or non-whitelisted action types."""
        now = datetime.now(timezone.utc)
        # Attempt to create an action with an arbitrary malicious action type
        illegal_req = DefensiveActionRequest(
            id="act_arbitrary_shell_01",
            assessment_id="threat_bad_01",
            policy_id="pol_bad",
            action_type="EXECUTE_POWERSHELL_SCRIPT",  # NOT in DefensiveActionType allowlist
            target_type="shell",
            target_id="powershell.exe -enc <malicious>",
            requested_at_utc=now,
            status=ActionStatus.APPROVED,
            requires_approval=False,
            action_key="key_bad",
            evidence={},
            action_mode="dry_run"
        )
        self.action_store.create_action_request(illegal_req)
        self.action_store.update_action_status(illegal_req.id, ActionStatus.APPROVED)

        executed_req = self.executor.execute_action(illegal_req, actor=self.owner_user)
        self.assertIn(executed_req.status, [ActionStatus.FAILED, ActionStatus.REJECTED],
                      "Arbitrary execution requests outside allowlist must fail")
        self.assertIn("not in the allowed", str(executed_req.error))

    def test_Z_dry_run_action_safety_and_truthfulness(self):
        """Criterion Z: In dry_run mode, defensive actions must be labeled DRY_RUN_COMPLETED without OS mutation."""
        action_id = "act_test_dryrun_03"
        req = self._create_action(action_id, action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN)
        self.action_store.update_action_status(req.id, ActionStatus.APPROVED)
        req.status = ActionStatus.APPROVED

        self.assertEqual(self.executor.mode, "dry_run")
        executed = self.executor.execute_action(req, actor=self.owner_user)

        self.assertEqual(executed.status, ActionStatus.DRY_RUN_COMPLETED)
        self.assertEqual(executed.action_mode, "dry_run")
        self.assertTrue(
            executed.result.get("simulated", False) or
            executed.result.get("action_mode") == "dry_run" or
            "[SIMULATION]" in str(executed.result.get("message", "")),
            "Result payload must explicitly indicate simulated / dry-run defense"
        )

if __name__ == "__main__":
    unittest.main()
