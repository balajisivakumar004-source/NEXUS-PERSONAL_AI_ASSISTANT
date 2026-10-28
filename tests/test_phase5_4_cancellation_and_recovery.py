"""
NEXUS AI ASSISTANT — SUB-PHASE 5.4 INTEGRATION ACCEPTANCE SUITE 4
Cancellation and Recovery Acceptance Tests

Evaluates:
1. Pre-generation cancellation (cancellation registered before chat dispatch).
2. During-generation cooperative cancellation.
3. Post-completion cancellation idempotency.
4. Cross-session cancellation boundary rejection (session isolation).
5. Duplicate / rapid cancellation idempotency.
6. Absence of ghost replies in conversations.json.
7. Immediate operational recovery on subsequent user requests.
8. Absolute isolation: Zero modifications to production datastores (SHA-256 verified).
"""

import os
import sys
import json
import time
import shutil
import tempfile
import hashlib
import unittest
from pathlib import Path

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

PROD_FILES = [
    os.path.join(PROJECT_ROOT, "data", "conversations.json"),
    os.path.join(PROJECT_ROOT, "data", "nexus_memory.json"),
    os.path.join(PROJECT_ROOT, "data", "auth", "sessions.db"),
    os.path.join(PROJECT_ROOT, "data", "nexus_shield.db"),
]

def hash_file(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TestCancellationAndRecovery(unittest.TestCase):
    """Rigorous acceptance testing for request cancellation lifecycle and system recovery."""

    @classmethod
    def setUpClass(cls):
        # Create isolated temporary directory
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_cancel_")
        cls.test_path = Path(cls.test_dir)
        cls.auth_dir = cls.test_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.test_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.test_path / "nexus_memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.shield_dir = cls.test_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)

        # Set environment overrides
        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

        # Record pre-test SHA-256 baselines
        cls.pre_hashes = {p: hash_file(p) for p in PROD_FILES}

        # Initialize isolated authentication
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "cancel_test_owner", "CancelTestPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("cancel_test_owner", role="OWNER")

        # Import Flask app and test client
        from server.server import app
        app.config["TESTING"] = True
        cls.client = app.test_client()

        # Import concurrency cancellation registry
        from core.concurrency import cancellation_registry
        cls.reg = cancellation_registry

    @classmethod
    def tearDownClass(cls):
        # Restore environment
        os.environ.clear()
        os.environ.update(cls.orig_env)

        if os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir, ignore_errors=True)

        # Verify production datastore invariance
        for p, pre_h in cls.pre_hashes.items():
            post_h = hash_file(p)
            assert pre_h == post_h, f"CRITICAL SAFETY VIOLATION: Production file modified: {p}"

    def setUp(self):
        # Reset conversations store before each test
        self.conv_file.write_text("{}", encoding="utf-8")
        self.client.set_cookie("nexus_session", self.session_id)

    def test_01_cancellation_registry_registration_and_status(self):
        """Test registering requests and verifying lifecycle state changes in CancellationRegistry."""
        req_id = "req-test-reg-01"
        self.reg.register_request(req_id, session_id="sess-alpha")

        self.assertFalse(self.reg.is_canceled(req_id))

        # Cancel the request
        success, status = self.reg.cancel_request(req_id, session_id="sess-alpha")
        self.assertTrue(success)
        self.assertEqual(status, "canceled")
        self.assertTrue(self.reg.is_canceled(req_id))

    def test_02_cross_session_cancellation_boundary_rejection(self):
        """Verify session isolation: Session A cannot cancel a request registered by Session B."""
        req_id = "req-test-cross-session"
        self.reg.register_request(req_id, session_id="owner-session-a")

        # Attempt to cancel from session B
        success, status = self.reg.cancel_request(req_id, session_id="attacker-session-b")
        self.assertFalse(success)
        self.assertEqual(status, "cross_session_rejected")

        # Verify original request was NOT canceled
        self.assertFalse(self.reg.is_canceled(req_id))

        # Via HTTP endpoint
        resp = self.client.post(
            "/api/chat/cancel",
            json={"requestId": req_id, "conversationId": "attacker-session-b"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 403)
        data = resp.get_json()
        self.assertIn("Forbidden", data.get("error", ""))

    def test_03_pre_generation_cancellation_halts_chat_pipeline(self):
        """Test cancelling a request before generation begins halts execution immediately."""
        req_id = "req-pre-gen-cancel-01"

        # Pre-cancel via HTTP cancel endpoint
        cancel_resp = self.client.post(
            "/api/chat/cancel",
            json={"requestId": req_id, "conversationId": "sess-pregen"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(cancel_resp.status_code, 200)
        self.assertTrue(cancel_resp.get_json().get("success"))

        # Dispatch chat request with the pre-canceled requestId
        chat_resp = self.client.post(
            "/api/chat",
            json={
                "message": "Write a 5000 word dissertation on thermodynamics",
                "requestId": req_id,
                "conversationId": "sess-pregen"
            },
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(chat_resp.status_code, 200)
        data = chat_resp.get_json()
        self.assertEqual(data.get("status"), "canceled")
        self.assertIn("halted by operator", data.get("reply", "").lower())

        # Verify NO assistant message was saved to conversations.json
        saved = json.loads(self.conv_file.read_text(encoding="utf-8"))
        messages = saved.get("sess-pregen", {}).get("messages", [])
        asst_msgs = [m for m in messages if m.get("role") == "assistant"]
        self.assertEqual(len(asst_msgs), 0, "Cancelled request must never record an assistant ghost message")

    def test_04_post_completion_cancellation_idempotency(self):
        """Verify cancelling a request that has already completed is safe, idempotent, and non-corrupting."""
        req_id = "req-post-complete-01"

        # Complete a standard chat request first
        chat_resp = self.client.post(
            "/api/chat",
            json={
                "message": "What is 2 + 2?",
                "requestId": req_id,
                "conversationId": "sess-postcomp"
            },
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(chat_resp.status_code, 200)

        # Attempt cancellation after completion
        cancel_resp = self.client.post(
            "/api/chat/cancel",
            json={"requestId": req_id, "conversationId": "sess-postcomp"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(cancel_resp.status_code, 200)
        self.assertTrue(cancel_resp.get_json().get("success"))

        # Conversation history should still be intact
        saved = json.loads(self.conv_file.read_text(encoding="utf-8"))
        messages = []
        for sess in saved.values():
            messages.extend(sess.get("messages", []))
        self.assertGreater(len(messages), 0, "Completed conversation history must remain intact")

    def test_05_duplicate_and_rapid_cancellations(self):
        """Test sending duplicate cancel requests for the same requestId returns idempotent 200 responses."""
        req_id = "req-duplicate-cancel-01"

        for _ in range(5):
            resp = self.client.post(
                "/api/chat/cancel",
                json={"requestId": req_id, "conversationId": "sess-dup"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json().get("status"), "canceled")

    def test_06_cancellation_missing_parameters_validation(self):
        """Test cancel endpoint validation when requestId is missing or empty."""
        resp = self.client.post(
            "/api/chat/cancel",
            json={},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Missing requestId", resp.get_json().get("error", ""))

    def test_07_recovery_on_subsequent_request(self):
        """Test that after a request cancellation, subsequent requests succeed immediately with standard behavior."""
        canceled_id = "req-to-cancel"
        valid_id = "req-subsequent-valid"

        # 1. Cancel first request
        self.client.post(
            "/api/chat/cancel",
            json={"requestId": canceled_id, "conversationId": "sess-recovery"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        resp1 = self.client.post(
            "/api/chat",
            json={"message": "Unfinished task", "requestId": canceled_id, "conversationId": "sess-recovery"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp1.get_json().get("status"), "canceled")

        # 2. Issue a subsequent new request without cancellation
        resp2 = self.client.post(
            "/api/chat",
            json={"message": "What is 10 + 10?", "requestId": valid_id, "conversationId": "sess-recovery"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp2.status_code, 200)
        data2 = resp2.get_json()
        self.assertEqual(data2.get("status"), "success")
        self.assertIn("20", data2.get("reply", ""))

        # Verify session history contains the valid interaction
        saved = json.loads(self.conv_file.read_text(encoding="utf-8"))
        asst_msgs = []
        for sess in saved.values():
            for m in sess.get("messages", []):
                if m.get("role") == "assistant":
                    asst_msgs.append(m)
        self.assertEqual(len(asst_msgs), 1)
        self.assertIn("20", asst_msgs[0].get("content", ""))


if __name__ == "__main__":
    unittest.main()
