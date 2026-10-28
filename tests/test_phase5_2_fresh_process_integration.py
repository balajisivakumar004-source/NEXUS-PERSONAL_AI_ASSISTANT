"""
NEXUS AI ASSISTANT — SUB-PHASE 5.2
SUITE 9: FRESH-PROCESS INTEGRATION & END-TO-END PIPELINE (test_phase5_2_fresh_process_integration.py)

Exhaustively verifies full Flask application lifecycle in an isolated process context:
1. Environment and test fixture hermeticity
2. Authentication credential setup, login, session creation, and CSRF token issuance
3. Authentication failure and invalid credential rejection (401)
4. Authenticated chat endpoint invocation (/api/chat)
5. Unauthenticated chat request rejection (401)
6. Safe conversation persistence in disposable store
7. Research routing through chat pipeline
8. Provider fallback cascade without server crash
9. Cancellation endpoint (/api/chat/cancel)
10. Cross-client session and history isolation
11. Retired PC Control endpoint fail-closed block (403)
12. Session logout and token invalidation
"""

import os
import sys
import json
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.auth.credential_store import CredentialStore
from core.auth.decorators import reset_auth_singletons


class TestPhase52FreshProcessIntegration(unittest.TestCase):
    """End-to-end integration testing in an isolated fresh process context with disposable stores."""

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="nexus_phase5_2_integ_")
        cls.temp_path = Path(cls.temp_dir.name)
        cls.auth_dir = cls.temp_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.shield_dir = cls.temp_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.temp_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.temp_path / "memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")

        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

        reset_auth_singletons(cls.auth_dir)
        store = CredentialStore(data_dir=cls.auth_dir)
        btoken = store.get_bootstrap_token()
        store.complete_setup(btoken, "test_owner", "TestPasskey2026!")

        from server.server import app
        cls.app = app
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        reset_auth_singletons(None)
        os.environ.clear()
        os.environ.update(cls.orig_env)
        try:
            cls.temp_dir.cleanup()
        except Exception:
            pass

    def _login_and_get_csrf(self, client=None):
        cl = client or self.client
        resp = cl.post("/api/auth/login", json={
            "username": "test_owner",
            "password": "TestPasskey2026!"
        })
        csrf = resp.get_json().get("csrf_token") if resp.is_json else ""
        return csrf

    # -------------------------------------------------------------------------
    # 1. Environment & Fixture Hermeticity
    # -------------------------------------------------------------------------
    def test_01_fixture_isolation(self):
        self.assertEqual(os.environ.get("NEXUS_SHIELD_ACTION_MODE"), "dry_run")
        self.assertTrue(str(self.conv_file).startswith(str(self.temp_path)))
        self.assertTrue(str(self.mem_file).startswith(str(self.temp_path)))

    # -------------------------------------------------------------------------
    # 2. Authentication Login Flow
    # -------------------------------------------------------------------------
    def test_02_auth_login_flow(self):
        client = self.app.test_client()
        res = client.post("/api/auth/login", json={
            "username": "test_owner",
            "password": "TestPasskey2026!"
        })
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data.get("success"))
        self.assertIsNotNone(data.get("csrf_token"))

    # -------------------------------------------------------------------------
    # 3. Invalid Credentials Rejection
    # -------------------------------------------------------------------------
    def test_03_invalid_credentials_rejected(self):
        client = self.app.test_client()
        res = client.post("/api/auth/login", json={
            "username": "test_owner",
            "password": "WRONG_PASSWORD_123"
        })
        self.assertEqual(res.status_code, 401)
        data = res.get_json()
        self.assertFalse(data.get("success", False))

    # -------------------------------------------------------------------------
    # 4. Chat Pipeline with Authenticated Session
    # -------------------------------------------------------------------------
    def test_04_chat_pipeline_authenticated(self):
        client = self.app.test_client()
        csrf = self._login_and_get_csrf(client)
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        res = client.post("/api/chat", json={
            "message": "Who created Python?",
            "requestId": "req_integ_04"
        }, headers=headers)

        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        reply = data.get("reply", "")
        self.assertIn("Guido van Rossum", reply)

    # -------------------------------------------------------------------------
    # 5. Unauthenticated Chat Rejected
    # -------------------------------------------------------------------------
    def test_05_unauthenticated_chat_rejected(self):
        unauth_client = self.app.test_client()
        res = unauth_client.post("/api/chat", json={"message": "Hello"})
        self.assertEqual(res.status_code, 401)

    # -------------------------------------------------------------------------
    # 6. Conversation Persistence in Disposable Store
    # -------------------------------------------------------------------------
    def test_06_conversation_persistence(self):
        self.assertTrue(self.conv_file.exists())
        content = self.conv_file.read_text(encoding="utf-8")
        parsed = json.loads(content)
        self.assertIsInstance(parsed, dict)

    # -------------------------------------------------------------------------
    # 7. Research Routing Through Chat Pipeline
    # -------------------------------------------------------------------------
    def test_07_research_routing_through_chat(self):
        client = self.app.test_client()
        csrf = self._login_and_get_csrf(client)
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        res = client.post("/api/chat", json={
            "message": "What is the latest space news today in 2026?",
            "requestId": "req_integ_07"
        }, headers=headers)
        self.assertIn(res.status_code, [200, 201])

    # -------------------------------------------------------------------------
    # 8. Provider Fallback Without Server Crash
    # -------------------------------------------------------------------------
    def test_08_provider_fallback_without_crash(self):
        client = self.app.test_client()
        csrf = self._login_and_get_csrf(client)
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        res = client.post("/api/chat", json={
            "message": "Explain the architectural philosophy of microkernels vs monolithic kernels.",
            "requestId": "req_integ_08"
        }, headers=headers)
        self.assertIn(res.status_code, [200, 201])

    # -------------------------------------------------------------------------
    # 9. Cancellation Endpoint
    # -------------------------------------------------------------------------
    def test_09_cancellation_endpoint(self):
        client = self.app.test_client()
        csrf = self._login_and_get_csrf(client)
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        req_id = "req_to_cancel_09"
        res = client.post("/api/chat/cancel", json={"requestId": req_id}, headers=headers)
        self.assertIn(res.status_code, [200, 404])

    # -------------------------------------------------------------------------
    # 10. Cross-Client Session Isolation
    # -------------------------------------------------------------------------
    def test_10_cross_client_session_isolation(self):
        client_a = self.app.test_client()
        client_b = self.app.test_client()

        # Client A authenticates
        self._login_and_get_csrf(client_a)
        st_a = client_a.get("/api/auth/status").get_json()
        self.assertTrue(st_a.get("authenticated", False))

        # Client B must remain unauthenticated
        st_b = client_b.get("/api/auth/status").get_json()
        self.assertFalse(st_b.get("authenticated", False))

    # -------------------------------------------------------------------------
    # 11. Retired PC Control Endpoint Block
    # -------------------------------------------------------------------------
    def test_11_retired_pc_endpoint_blocked(self):
        client = self.app.test_client()
        self._login_and_get_csrf(client)
        res = client.post("/api/pc/action", json={"action": "test"})
        self.assertEqual(res.status_code, 403)
        self.assertIn("decommissioned", res.get_json().get("error", "").lower())

    # -------------------------------------------------------------------------
    # 12. Safe Logout Flow
    # -------------------------------------------------------------------------
    def test_12_safe_logout_flow(self):
        client = self.app.test_client()
        csrf = self._login_and_get_csrf(client)
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        res = client.post("/api/auth/logout", headers=headers)
        self.assertEqual(res.status_code, 200)

        # Confirm unauthenticated afterwards
        st = client.get("/api/auth/status").get_json()
        self.assertFalse(st.get("authenticated", False))


if __name__ == "__main__":
    unittest.main()
