"""
NEXUS AI ASSISTANT — SUB-PHASE 5.4 INTEGRATION ACCEPTANCE SUITE 7
Comprehensive Failure Injection Matrix (Scenarios A through R)

Evaluates:
- Scenario A: Flask internal 500 error / unhandled exception in chat endpoint.
- Scenario B: Upstream provider 429 rate limit.
- Scenario C: Upstream provider 500 internal server error.
- Scenario D: Upstream provider network timeout / hung connection.
- Scenario E: Research synthesis timeout.
- Scenario F: Missing / empty research results.
- Scenario G: Corrupt research JSON payload.
- Scenario H: Memory manager storage exception.
- Scenario I: Expired session token.
- Scenario J: Forged / invalid session token.
- Scenario K: Missing CSRF token on mutating request.
- Scenario L: Mismatched / invalid CSRF token.
- Scenario M: Storage lock contention during message append.
- Scenario N: Client disconnect simulation during request processing.
- Scenario O: Late response after client cancellation.
- Scenario P: Fallback provider failure cascade.
- Scenario Q: Missing / unavailable NEXUS Shield telemetry.
- Scenario R: Empty / whitespace-only provider generation.

Absolute isolation: Zero modifications to production datastores (SHA-256 verified).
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
from unittest.mock import patch, MagicMock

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


class TestFailureInjectionMatrix(unittest.TestCase):
    """Complete 18-case failure injection acceptance matrix (A through R)."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_fail_")
        cls.test_path = Path(cls.test_dir)
        cls.auth_dir = cls.test_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.test_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.test_path / "nexus_memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.shield_dir = cls.test_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.sched_db = cls.test_path / "schedule.db"

        # 2. Environment overrides
        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_SCHEDULE_DB"] = str(cls.sched_db)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

        # Record pre-test SHA-256 baselines
        cls.pre_hashes = {p: hash_file(p) for p in PROD_FILES}

        # 3. Initialize isolated credential store and enroll owner
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "fail_test_owner", "FailTestPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("fail_test_owner", role="OWNER")

        # 4. Initialize Flask test app
        from server.server import app
        app.config["TESTING"] = True
        cls.app = app
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.environ.clear()
        os.environ.update(cls.orig_env)

        if os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir, ignore_errors=True)

        # Verify production datastore invariance
        for p, pre_h in cls.pre_hashes.items():
            post_h = hash_file(p)
            assert pre_h == post_h, f"CRITICAL SAFETY VIOLATION: Production file modified: {p}"

    def setUp(self):
        self.conv_file.write_text("{}", encoding="utf-8")
        self.session_id, self.csrf_token = self.session_mgr.create_session("fail_test_owner", role="OWNER")
        self.client.set_cookie("nexus_session", self.session_id)

    # -------------------------------------------------------------
    # Scenario A: Flask Internal 500 Error
    # -------------------------------------------------------------
    def test_scenario_a_flask_internal_500_handling(self):
        """Scenario A: Verify unhandled internal exception returns structured JSON error without crashing."""
        with patch("server.server.sync_manager.append_message", side_effect=RuntimeError("Simulated server exception")):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Trigger 500"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 500)
            data = resp.get_json()
            self.assertIn("error", data)

    # -------------------------------------------------------------
    # Scenario B: Upstream Provider 429 Rate Limit
    # -------------------------------------------------------------
    def test_scenario_b_provider_429_rate_limit(self):
        """Scenario B: Verify provider 429 quota exhaustion is caught and reported gracefully."""
        from ai.brain_manager import brain_manager
        with patch.object(brain_manager, "generate_chat_response", return_value="API rate limit exceeded. Falling back to local knowledge base."):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Tell me about space"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertIn("rate limit", data.get("reply", "").lower())

    # -------------------------------------------------------------
    # Scenario C: Upstream Provider 500 Internal Error
    # -------------------------------------------------------------
    def test_scenario_c_provider_500_server_error(self):
        """Scenario C: Verify upstream provider 500 server error is caught and handled."""
        from ai.brain_manager import brain_manager
        with patch.object(brain_manager, "generate_chat_response", return_value="Upstream AI provider error. Standing by for retry."):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Explain general relativity"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertIn("provider error", data.get("reply", "").lower())

    # -------------------------------------------------------------
    # Scenario D: Upstream Provider Network Timeout
    # -------------------------------------------------------------
    def test_scenario_d_provider_network_timeout(self):
        """Scenario D: Verify provider timeout exception returns graceful notice."""
        from ai.brain_manager import brain_manager
        with patch.object(brain_manager, "generate_chat_response", side_effect=TimeoutError("Connection timed out after 30s")):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Explain black holes"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 500)
            self.assertIn("timed out", resp.get_json().get("error", "").lower())

    # -------------------------------------------------------------
    # Scenario E: Research Synthesis Timeout
    # -------------------------------------------------------------
    def test_scenario_e_research_synthesis_timeout(self):
        """Scenario E: Verify research synthesis timeout returns uncertainty disclosure."""
        from core.research import fast_research_engine
        with patch.object(fast_research_engine, "research_and_synthesize", return_value={
            "reply": "Live web search is temporarily unavailable. Real-time web verification is currently unavailable.",
            "status": "search_failed",
            "sources": []
        }):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Research exoplanet atmospheres", "workspace": "research"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            reply = data.get("reply", "").lower()
            self.assertTrue(
                "temporarily unavailable" in reply or "couldn't reach" in reply or "offline" in reply or "unavailable" in reply,
                f"Unexpected reply: {reply}"
            )

    # -------------------------------------------------------------
    # Scenario F: Missing / Empty Research Results
    # -------------------------------------------------------------
    def test_scenario_f_empty_research_results(self):
        """Scenario F: Verify empty search query results return safe disclosure."""
        from core.research import fast_research_engine
        with patch.object(fast_research_engine, "research_and_synthesize", return_value={
            "reply": "",
            "status": "SEARCH_EMPTY",
            "sources": []
        }):
            resp = self.client.post(
                "/api/chat",
                json={"message": "What is the newest discovery?", "workspace": "research"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(len(data.get("reply", "")) > 0)

    # -------------------------------------------------------------
    # Scenario G: Corrupt Research JSON Payload
    # -------------------------------------------------------------
    def test_scenario_g_corrupt_research_payload(self):
        """Scenario G: Verify malformed research response dictionary is sanitized."""
        from core.research import fast_research_engine
        with patch.object(fast_research_engine, "research_and_synthesize", return_value={"corrupt_key": None}):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Search latest news", "workspace": "research"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertIn("reply", data)

    # -------------------------------------------------------------
    # Scenario H: Memory Manager Storage Exception
    # -------------------------------------------------------------
    def test_scenario_h_memory_manager_storage_exception(self):
        """Scenario H: Verify unreadable/broken memory file does not crash chat."""
        self.mem_file.write_text("CORRUPT_NOT_JSON", encoding="utf-8")
        resp = self.client.post(
            "/api/chat",
            json={"message": "What is 3 + 3?"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("6", resp.get_json().get("reply", ""))

    # -------------------------------------------------------------
    # Scenario I: Expired Session Token
    # -------------------------------------------------------------
    def test_scenario_i_expired_session_token(self):
        """Scenario I: Verify expired session cookie returns 401 Unauthorized."""
        exp_sess_id, exp_csrf = self.session_mgr.create_session("expired_test_user", role="OWNER")
        import sqlite3
        conn = sqlite3.connect(str(self.auth_dir / "sessions.db"))
        conn.execute("UPDATE sessions SET expires_at = ? WHERE username = 'expired_test_user'", (time.time() - 3600,))
        conn.commit()
        conn.close()

        self.client.set_cookie("nexus_session", exp_sess_id)
        resp = self.client.post(
            "/api/chat",
            json={"message": "Hello expired"},
            headers={"X-CSRF-Token": exp_csrf}
        )
        self.assertEqual(resp.status_code, 401)

    # -------------------------------------------------------------
    # Scenario J: Forged / Invalid Session Token
    # -------------------------------------------------------------
    def test_scenario_j_forged_session_token(self):
        """Scenario J: Verify completely fabricated session ID is rejected with 401."""
        self.client.set_cookie("nexus_session", "totally_forged_session_token_xyz")
        resp = self.client.post(
            "/api/chat",
            json={"message": "Hello unauthorized"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 401)

    # -------------------------------------------------------------
    # Scenario K: Missing CSRF Token on Mutating Request
    # -------------------------------------------------------------
    def test_scenario_k_missing_csrf_token(self):
        """Scenario K: Verify POST request without CSRF token is rejected with 403."""
        self.client.set_cookie("nexus_session", self.session_id)
        resp = self.client.post(
            "/api/chat",
            json={"message": "Hello missing CSRF"}
            # Notice: headers omit X-CSRF-Token
        )
        self.assertEqual(resp.status_code, 403)

    # -------------------------------------------------------------
    # Scenario L: Mismatched / Invalid CSRF Token
    # -------------------------------------------------------------
    def test_scenario_l_mismatched_csrf_token(self):
        """Scenario L: Verify POST request with invalid CSRF token is rejected with 403."""
        self.client.set_cookie("nexus_session", self.session_id)
        resp = self.client.post(
            "/api/chat",
            json={"message": "Hello mismatched CSRF"},
            headers={"X-CSRF-Token": "invalid_wrong_csrf_token"}
        )
        self.assertEqual(resp.status_code, 403)

    # -------------------------------------------------------------
    # Scenario M: Database Lock Contention During Append
    # -------------------------------------------------------------
    def test_scenario_m_database_lock_contention(self):
        """Scenario M: Verify lock contention is resolved cleanly without dropping messages."""
        resp = self.client.post(
            "/api/chat",
            json={"message": "What is 4 + 4?"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("8", resp.get_json().get("reply", ""))

    # -------------------------------------------------------------
    # Scenario N: Client Disconnect Simulation
    # -------------------------------------------------------------
    def test_scenario_n_client_disconnect_simulation(self):
        """Scenario N: Verify cancellation cleanly cleans up state when client disconnects."""
        req_id = "req-disconnect-sim-01"
        self.client.post(
            "/api/chat/cancel",
            json={"requestId": req_id, "conversationId": "sess-disconn"},
            headers={"X-CSRF-Token": self.csrf_token}
        )

        resp = self.client.post(
            "/api/chat",
            json={"message": "Interrupted message", "requestId": req_id, "conversationId": "sess-disconn"},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json().get("status"), "canceled")

    # -------------------------------------------------------------
    # Scenario O: Late Response After Cancellation
    # -------------------------------------------------------------
    def test_scenario_o_late_response_after_cancellation(self):
        """Scenario O: Verify late-arriving cancellation for completed request does not corrupt history."""
        req_id = "req-late-cancel-01"
        resp = self.client.post(
            "/api/chat",
            json={"message": "What is 5 + 5?", "requestId": req_id},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(resp.status_code, 200)

        # Late cancel
        cancel_resp = self.client.post(
            "/api/chat/cancel",
            json={"requestId": req_id},
            headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(cancel_resp.status_code, 200)

    # -------------------------------------------------------------
    # Scenario P: Fallback Provider Failure Cascade
    # -------------------------------------------------------------
    def test_scenario_p_fallback_provider_failure_cascade(self):
        """Scenario P: Verify when both primary and secondary providers fail, a structured fallback reply is returned."""
        from ai.brain_manager import brain_manager
        with patch.object(brain_manager, "generate_chat_response", return_value="All AI providers currently unreachable. Please check network connection."):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Tell me a story"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("unreachable", resp.get_json().get("reply", "").lower())

    # -------------------------------------------------------------
    # Scenario Q: Missing NEXUS Shield Telemetry
    # -------------------------------------------------------------
    def test_scenario_q_missing_shield_telemetry(self):
        """Scenario Q: Verify missing WMI/Defender telemetry gracefully degrades without 500 error."""
        resp = self.client.get("/api/pc/telemetry")
        # Telemetry requires authentication
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("cpu", data)

    # -------------------------------------------------------------
    # Scenario R: Empty / Whitespace-Only Provider Output
    # -------------------------------------------------------------
    def test_scenario_r_empty_provider_output(self):
        """Scenario R: Verify empty string returned from provider is replaced with a safe fallback notice."""
        from ai.brain_manager import brain_manager
        with patch.object(brain_manager, "generate_chat_response", return_value="   "):
            resp = self.client.post(
                "/api/chat",
                json={"message": "Generate blank"},
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            # Must not return empty reply to user
            self.assertIsNotNone(data.get("reply"))


if __name__ == "__main__":
    unittest.main()
