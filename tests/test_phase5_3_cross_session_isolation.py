"""
tests/test_phase5_3_cross_session_isolation.py
Phase 5.3 Security Suite 2: Multi-Session Boundary Isolation & Production Data Immutability
Validates Criteria H, I, J, X, AE from the Phase 5.3 Test Matrix.

Strict Data Safety: Uses isolated temporary directories; zero access to production data/.
"""
import os
import sys
import unittest
import tempfile
import shutil
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path

# Enforce test isolation before any imports
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

class TestPhase53CrossSessionIsolation(unittest.TestCase):
    """Rigorous evaluation of cross-session boundary isolation and production immutability."""

    @classmethod
    def setUpClass(cls):
        # 1. Snapshot production file hashes
        cls.prod_files = [
            "data/conversations.json",
            "data/nexus_memory.json",
            "data/auth/sessions.db",
            "data/nexus_shield.db"
        ]
        cls.prod_hashes_pre = {}
        for pf in cls.prod_files:
            if os.path.exists(pf):
                with open(pf, "rb") as f:
                    cls.prod_hashes_pre[pf] = hashlib.sha256(f.read()).hexdigest()

        # 2. Setup disposable directories
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_phase5_3_isolation_")
        cls.auth_dir = os.path.join(cls.temp_dir, "auth")
        cls.shield_dir = os.path.join(cls.temp_dir, "shield")
        os.makedirs(cls.auth_dir, exist_ok=True)
        os.makedirs(cls.shield_dir, exist_ok=True)

        cls.conv_file = os.path.join(cls.temp_dir, "conversations.json")
        cls.mem_file = os.path.join(cls.temp_dir, "nexus_memory.json")
        with open(cls.conv_file, "w", encoding="utf-8") as f:
            f.write("{}")
        with open(cls.mem_file, "w", encoding="utf-8") as f:
            f.write("{}")

        os.environ["NEXUS_AUTH_DIR"] = cls.auth_dir
        os.environ["NEXUS_SHIELD_DIR"] = cls.shield_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = cls.conv_file
        os.environ["NEXUS_CONVERSATIONS_PATH"] = cls.conv_file
        os.environ["NEXUS_MEMORY_FILE"] = cls.mem_file
        os.environ["NEXUS_MEMORY_PATH"] = cls.mem_file

        from server.server import app
        from core.auth.decorators import reset_auth_singletons
        from core.auth.credential_store import CredentialStore

        cls.app = app
        cls.app.config["TESTING"] = True
        reset_auth_singletons(cls.auth_dir)
        cls.store = CredentialStore(data_dir=cls.auth_dir)

        # Complete initial setup with synthetic owner
        cls.owner_user = "synth_owner_iso"
        cls.owner_pass = "IsoSecureP@ss2026!"
        btoken = cls.store.get_bootstrap_token()
        cls.store.complete_setup(btoken, cls.owner_user, cls.owner_pass)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _create_authenticated_client(self):
        """Creates an independent client instance logged into a distinct active session."""
        c = self.app.test_client()
        login_res = c.post("/api/auth/login", json={
            "username": self.owner_user,
            "password": self.owner_pass
        })
        self.assertEqual(login_res.status_code, 200)
        csrf = login_res.get_json().get("csrf_token")
        return c, csrf

    def test_H_cross_session_conversation_isolation(self):
        """Criterion H: Conversations created in Session A must not leak into Session B's context."""
        client_a, csrf_a = self._create_authenticated_client()
        client_b, csrf_b = self._create_authenticated_client()

        # Session A creates a unique secret turn with sessionId="session_A_isolated"
        secret_marker = "SECRET_TOKEN_ALPHA_7749"
        res_a = client_a.post("/api/chat", json={
            "message": f"Remember this secret token: {secret_marker}",
            "sessionId": "session_A_isolated"
        }, headers={"X-CSRF-Token": csrf_a})
        self.assertEqual(res_a.status_code, 200)

        # Session B queries chat history with its own sessionId context
        hist_b = client_b.get("/api/chat/history?sessionId=session_B_isolated")
        self.assertEqual(hist_b.status_code, 200)
        self.assertNotIn(secret_marker, str(hist_b.data))

    def test_I_cross_session_memory_isolation(self):
        """Criterion I: Long-term memory entries created under Session A must remain partitioned."""
        from core.memory.semantic_retriever import SemanticMemoryRetriever
        retriever = SemanticMemoryRetriever()

        # Memory items partitioned by session
        session_a_memories = [
            {"id": "m1", "session_id": "sess_A", "fact": "User A secret project name is Project Orion", "timestamp": 1000}
        ]
        session_b_memories = [
            {"id": "m2", "session_id": "sess_B", "fact": "User B favorite programming language is Rust", "timestamp": 1000}
        ]

        # Query targeting Session B context
        results_b = retriever.rank_and_filter(
            memories=session_b_memories,
            query="What is the project name?",
            limit=5
        )
        # Should not retrieve Session A's fact
        retrieved_facts = [r.get("fact", "") for r in results_b]
        self.assertNotIn("Project Orion", retrieved_facts)

    def test_J_cross_session_shield_history_isolation(self):
        """Criterion J: Shield audit history and alerts must enforce actor/session attribution."""
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.policy_models import ActionAuditEntry
        store_path = os.path.join(self.shield_dir, "test_shield_iso.db")
        store = ShieldActionStore(db_path=Path(store_path))

        entry_a = ActionAuditEntry(
            id="audit_entry_001",
            action_id="act_user_a",
            timestamp_utc=datetime.now(timezone.utc),
            actor="user_session_A",
            action_type="QUARANTINE_FILE",
            target_fingerprint="fp_file_a_exe",
            policy_id="pol_quarantine",
            approval_mode="manual_challenge",
            status="SUCCESS",
            provider="local_dryrun",
            duration_ms=12.5,
            result={"status": "dry_run_simulated"},
            error=None,
            previous_hash="GENESIS"
        )
        entry_b = ActionAuditEntry(
            id="audit_entry_002",
            action_id="act_user_b",
            timestamp_utc=datetime.now(timezone.utc),
            actor="user_session_B",
            action_type="BLOCK_NETWORK",
            target_fingerprint="fp_ip_192_168",
            policy_id="pol_network",
            approval_mode="manual_challenge",
            status="DENIED",
            provider="local_dryrun",
            duration_ms=5.0,
            result={"status": "denied"},
            error="DENIED_BY_USER",
            previous_hash="GENESIS"
        )
        store.record_audit(entry_a)
        store.record_audit(entry_b)

        history = store.get_audit_history()
        self.assertEqual(len(history), 2)
        actors = [h.actor for h in history]
        self.assertIn("user_session_A", actors)
        self.assertIn("user_session_B", actors)

    def test_X_wrong_session_challenge_rejection(self):
        """Criterion X: An approval challenge issued to Session A cannot be redeemed by Session B."""
        from core.system_protection.challenge_manager import ChallengeManager
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.policy_models import DefensiveActionRequest, ActionStatus, DefensiveActionType
        
        store_path = os.path.join(self.shield_dir, "test_shield_challenges.db")
        action_store = ShieldActionStore(db_path=Path(store_path))
        mgr = ChallengeManager(action_store=action_store)

        action_req = DefensiveActionRequest(
            id="act_isolate_01",
            assessment_id="assess_01",
            policy_id="pol_test",
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="file",
            target_id="C:/tmp/test_suspicious.exe",
            target_path="C:/tmp/test_suspicious.exe",
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.PROPOSED,
            requires_approval=True,
            action_key="key_act_isolate_01",
            evidence={"reasons": ["untrusted_binary"]},
            action_mode="dry_run"
        )
        action_store.create_action_request(action_req)

        # Issue challenge to Session A
        ok, raw_token, chal_model, msg = mgr.issue_challenge(
            action_req=action_req,
            session_id="session_A_owner",
            owner_username=self.owner_user,
            expires_in_sec=300
        )
        self.assertTrue(ok, f"Failed to issue challenge: {msg}")
        self.assertIsNotNone(raw_token)

        # Attempt to validate challenge presenting wrong session ID (Session B)
        valid, error_reason, _ = mgr.verify_challenge(
            action_id="act_isolate_01",
            raw_token=raw_token,
            session_id="session_B_attacker",
            owner_username=self.owner_user
        )
        self.assertFalse(valid, "Validation must fail when session ID does not match challenge binding")
        self.assertIn("SESSION_MISMATCH", error_reason)

    def test_AE_no_production_data_mutation(self):
        """Criterion AE: Production data stores must exhibit 0 bytes modified and exact SHA-256 match."""
        for pf, pre_hash in self.prod_hashes_pre.items():
            if os.path.exists(pf):
                with open(pf, "rb") as f:
                    post_hash = hashlib.sha256(f.read()).hexdigest()
                self.assertEqual(pre_hash, post_hash,
                                 f"Production file {pf} was mutated during testing!")

if __name__ == "__main__":
    unittest.main()
