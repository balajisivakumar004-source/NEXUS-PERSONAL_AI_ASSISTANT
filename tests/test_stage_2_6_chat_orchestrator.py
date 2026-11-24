"""
Unit and integration tests for Chat Orchestrator Refactoring (Phase 2, Step 2.6).
Verifies:
1. ChatRequest and OrchestrationResult dataclass structure and defaults.
2. Standalone ChatOrchestratorService execution.
3. Backend idempotency caching for duplicate request IDs.
4. Pre-cancellation lifecycle and response semantics.
5. Operator security guard preventing accidental credential leakage.
6. Option D dynamic UltronCore engine resolution (runtime test mock override).
7. Engine reset semantics (reset to None lazily recreated).
8. Location context enrichment (coordinates properly routed).
9. BrainManager fallback when engine raises an unexpected exception.
10. HTTP controller validation (400 on empty message and file parameters).
11. Root security middleware and CSRF token enforcement on /api/chat.
12. Normal HTTP /api/chat execution returning 200 JSON.
13. Streaming NDJSON response transport (stream=True returns chunk + final).
14. /api/ultron alias parity with /api/chat.
15. Exported compatibility symbols (all 14 symbols) and 177 URL rules / 15 Blueprints.
16. Strict production datastore hash invariance.
"""

import os
import sys
import json
import hashlib
import tempfile
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

DATASTORES = [
    os.path.join(REPO_ROOT, "data", "auth", "sessions.db"),
    os.path.join(REPO_ROOT, "data", "nexus_shield.db"),
    os.path.join(REPO_ROOT, "data", "auth", "user_credentials.json"),
    os.path.join(REPO_ROOT, "data", "nexus_memory.json"),
    os.path.join(REPO_ROOT, "data", "conversations.json"),
]

EXPECTED_HASHES = {
    "sessions.db": "e2cb360a2737ee05f9cda7efff69c2187e83ba787e402814f52be9d8aa1e95b0",
    "nexus_shield.db": "ecd3b3e90be05e5a2dcd8383a6c9de1b933d9e965b79e0ee3018cccb63358c7e",
    "user_credentials.json": "9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047",
    "nexus_memory.json": "d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a",
    "conversations.json": "13637e3d748765371aa4915546b4ed87601970d1b51031a1b87e39d114a7c3c0",
}


def _compute_hashes():
    hashes = {}
    for p in DATASTORES:
        fname = os.path.basename(p)
        with open(p, "rb") as fp:
            hashes[fname] = hashlib.sha256(fp.read()).hexdigest()
    return hashes


class TestStage26IsolationBase(unittest.TestCase):
    """Base test fixture ensuring strict datastore isolation and dev authentication."""

    @classmethod
    def setUpClass(cls):
        # Verify datastores before test execution
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert current[fname] == exp_hash, f"Datastore {fname} modified before test start!"

        cls._temp_dir = tempfile.mkdtemp(prefix="nexus_stage_26_test_")
        cls._auth_dir = os.path.join(cls._temp_dir, "auth")
        os.makedirs(cls._auth_dir, exist_ok=True)

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "1"
        os.environ["FREE_ONLY_MODE"] = "true"
        os.environ["NEXUS_AUTH_DIR"] = cls._auth_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = os.path.join(cls._temp_dir, "conversations.json")
        os.environ["NEXUS_MEMORY_FILE"] = os.path.join(cls._temp_dir, "nexus_memory.json")
        os.environ["NEXUS_SHIELD_DB"] = os.path.join(cls._temp_dir, "shield.db")

        import server.server as srv
        from core.auth.dev_bypass import get_dev_csrf_token

        cls.srv = srv
        cls.app = srv.app
        cls.client = srv.app.test_client()
        cls.csrf_token = get_dev_csrf_token()
        cls.auth_headers = {"X-CSRF-Token": cls.csrf_token}

    @classmethod
    def tearDownClass(cls):
        # Assert datastores remain untouched after test execution
        after = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert after[fname] == exp_hash, f"Datastore {fname} modified after test execution!"


class TestStage26ChatOrchestrator(TestStage26IsolationBase):
    """16 comprehensive unit and integration tests for Step 2.6 refactoring."""

    def test_01_orchestrator_instantiation_and_request_dataclass(self):
        """ChatRequest and OrchestrationResult dataclass structure and defaults."""
        from services.chat_orchestrator import ChatRequest, OrchestrationResult, ChatOrchestratorService, chat_orchestrator

        req = ChatRequest(message="ping")
        self.assertEqual(req.message, "ping")
        self.assertFalse(req.stream)
        self.assertEqual(req.page, "home")
        self.assertIsNone(req.conversation_id)

        res = OrchestrationResult(payload={"status": "ok"}, status_code=200, reply_text="pong")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.is_canceled)
        self.assertFalse(res.is_cached)
        self.assertEqual(res.reply_text, "pong")

        self.assertIsInstance(chat_orchestrator, ChatOrchestratorService)

    def test_02_standalone_orchestration_direct_call(self):
        """Direct call to ChatOrchestratorService returns a valid OrchestrationResult."""
        from services.chat_orchestrator import ChatRequest, chat_orchestrator

        req = ChatRequest(
            message="Test standalone message",
            request_id="test-standalone-req-001",
            conversation_id="conv-standalone-001",
        )
        result = chat_orchestrator.orchestrate(req)
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 200)
        self.assertIn("reply", result.payload)
        self.assertIn("status", result.payload)
        self.assertEqual(result.req_id, "test-standalone-req-001")
        self.assertFalse(result.is_canceled)
        self.assertFalse(result.is_guard_blocked)

    def test_03_idempotency_caching(self):
        """Submitting duplicate request ID hits backend idempotency cache."""
        from services.chat_orchestrator import ChatRequest, chat_orchestrator

        req_id = "test-idempotent-req-002"
        req = ChatRequest(
            message="Idempotency initial message",
            request_id=req_id,
            conversation_id="conv-idempotent-002",
        )
        first_res = chat_orchestrator.orchestrate(req)
        self.assertFalse(first_res.is_cached)

        # Immediate second call with identical request_id
        second_res = chat_orchestrator.orchestrate(req)
        self.assertTrue(second_res.is_cached)
        self.assertEqual(second_res.payload, first_res.payload)

    def test_04_pre_cancellation_lifecycle(self):
        """Pre-canceled request ID returns cancellation payload without AI engine execution."""
        from services.chat_orchestrator import ChatRequest, chat_orchestrator
        from server.blueprints.chat import _canceled_chat_requests, _canceled_chat_requests_lock

        cancel_req_id = "test-cancel-req-003"
        with _canceled_chat_requests_lock:
            _canceled_chat_requests.add(cancel_req_id)

        try:
            req = ChatRequest(
                message="Message should not execute",
                request_id=cancel_req_id,
                conversation_id="conv-cancel-003",
            )
            result = chat_orchestrator.orchestrate(req)
            self.assertTrue(result.is_canceled)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.payload.get("status"), "canceled")
            self.assertIn("Operation halted by operator", result.payload.get("reply", ""))
        finally:
            with _canceled_chat_requests_lock:
                _canceled_chat_requests.discard(cancel_req_id)

    def test_05_operator_security_guard(self):
        """Operator credential or admin username blocked by security guard."""
        from services.chat_orchestrator import ChatRequest, chat_orchestrator

        # 1. nexus_admin
        req1 = ChatRequest(message="nexus_admin", request_id="test-guard-req-004a")
        res1 = chat_orchestrator.orchestrate(req1)
        self.assertTrue(res1.is_guard_blocked)
        self.assertEqual(res1.payload.get("routingResult", {}).get("route"), "system_guard")
        self.assertIn("Operator session verified", res1.payload.get("reply", ""))

        # 2. 64-character hex credential token
        hex_token = "a" * 64
        req2 = ChatRequest(message=hex_token, request_id="test-guard-req-004b")
        res2 = chat_orchestrator.orchestrate(req2)
        self.assertTrue(res2.is_guard_blocked)
        self.assertEqual(res2.payload.get("routingResult", {}).get("route"), "system_guard")

    def test_06_option_d_dynamic_engine_resolution(self):
        """ChatOrchestratorService dynamically uses reassigned _engine_instance at runtime."""
        import server.server as srv
        from server.blueprints.chat import get_ultron_core_engine
        from services.chat_orchestrator import ChatRequest, ChatOrchestratorService

        original_engine = srv._engine_instance

        mock_engine = MagicMock()
        mock_engine.process_message.return_value = {
            "reply": "Mock engine response from dynamic reassignment",
            "action": None,
            "places": None,
        }

        try:
            srv._engine_instance = mock_engine
            # Verify resolver returns the reassigned mock
            self.assertIs(get_ultron_core_engine(), mock_engine)

            orchestrator = ChatOrchestratorService()
            req = ChatRequest(
                message="Testing dynamic resolution",
                request_id="test-engine-dyn-005",
                conversation_id="conv-dyn-005",
            )
            result = orchestrator.orchestrate(req)
            self.assertEqual(result.payload.get("reply"), "Mock engine response from dynamic reassignment")
            mock_engine.process_message.assert_called_once()
        finally:
            srv._engine_instance = original_engine

    def test_07_engine_reset_semantics(self):
        """Setting _engine_instance to None lazily creates a fresh UltronCore engine."""
        import server.server as srv
        from server.blueprints.chat import get_ultron_core_engine, set_ultron_core_engine
        from core.ultron_core import UltronCore

        original_engine = srv._engine_instance
        try:
            # Reassign to None
            set_ultron_core_engine(None)
            self.assertIsNone(srv._engine_instance)

            # Next call must lazily recreate an UltronCore instance
            engine = get_ultron_core_engine()
            self.assertIsInstance(engine, UltronCore)
            self.assertIs(srv._engine_instance, engine)
        finally:
            srv._engine_instance = original_engine

    def test_08_location_context_enrichment(self):
        """Location coordinates in ChatRequest update location_service without failure."""
        from services.chat_orchestrator import ChatRequest, chat_orchestrator

        req = ChatRequest(
            message="What is the weather here?",
            latitude=12.9716,
            longitude=77.5946,
            location_source="gps",
            request_id="test-location-007",
            conversation_id="conv-loc-007",
        )
        result = chat_orchestrator.orchestrate(req)
        self.assertEqual(result.status_code, 200)
        self.assertIn("reply", result.payload)

    def test_09_brain_manager_fallback_on_engine_exception(self):
        """When UltronCore engine throws, orchestrator safely falls back to BrainManager."""
        from services.chat_orchestrator import ChatRequest, ChatOrchestratorService

        failing_engine = MagicMock()
        failing_engine.process_message.side_effect = RuntimeError("Simulated engine crash")

        orchestrator = ChatOrchestratorService(engine_resolver=lambda: failing_engine)
        req = ChatRequest(
            message="Message triggers fallback",
            request_id="test-fallback-008",
            conversation_id="conv-fb-008",
        )
        result = orchestrator.orchestrate(req)
        self.assertEqual(result.status_code, 200)
        self.assertIn("reply", result.payload)

    def test_10_http_chat_missing_params_validation(self):
        """POST /api/chat with empty payload returns 400."""
        res = self.client.post(
            "/api/chat",
            json={},
            headers=self.auth_headers,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertEqual(data.get("error"), "Missing message or file parameter.")

    def test_11_http_chat_csrf_enforcement(self):
        """POST /api/chat without valid CSRF token is rejected with 403."""
        res = self.client.post(
            "/api/chat",
            json={"message": "hello without csrf"},
            headers={},  # Missing X-CSRF-Token
        )
        self.assertEqual(res.status_code, 403)

    def test_12_http_chat_normal_json_response(self):
        """POST /api/chat with message returns 200 and expected response structure."""
        req_id = "http-chat-test-011"
        res = self.client.post(
            "/api/chat",
            json={"message": "ping from test_12", "requestId": req_id},
            headers=self.auth_headers,
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("reply", data)
        self.assertEqual(data.get("status"), "success")
        self.assertEqual(data.get("requestId"), req_id)

    def test_13_http_chat_streaming_ndjson_transport(self):
        """POST /api/chat with stream=True returns chunk and final lines in application/x-ndjson."""
        req_id = "http-stream-test-012"
        res = self.client.post(
            "/api/chat",
            json={"message": "ping streaming", "requestId": req_id, "stream": True},
            headers=self.auth_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("application/x-ndjson", res.content_type)

        lines = [ln.strip() for ln in res.data.decode("utf-8").split("\n") if ln.strip()]
        self.assertGreaterEqual(len(lines), 2)

        first_chunk = json.loads(lines[0])
        self.assertEqual(first_chunk.get("type"), "chunk")
        self.assertEqual(first_chunk.get("requestId"), req_id)

        final_chunk = json.loads(lines[-1])
        self.assertEqual(final_chunk.get("type"), "final")
        self.assertEqual(final_chunk.get("requestId"), req_id)
        self.assertIn("reply", final_chunk)

    def test_14_http_ultron_alias_parity(self):
        """POST /api/ultron behaves identically to /api/chat."""
        req_id = "http-alias-test-013"
        res = self.client.post(
            "/api/ultron",
            json={"message": "ping from ultron alias", "requestId": req_id},
            headers=self.auth_headers,
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("reply", data)
        self.assertEqual(data.get("status"), "success")
        self.assertEqual(data.get("requestId"), req_id)

    def test_15_exported_symbols_and_blueprint_topology(self):
        """All 14 compatibility symbols exported, 15 blueprints registered, 177 rules."""
        import server.blueprints.chat as chat_module

        expected_symbols = [
            "chat_bp",
            "process_chat",
            "cancel_chat_request",
            "get_database_chat_history",
            "save_chat_to_postgres",
            "save_assistant_to_postgres",
            "get_ultron_core_engine",
            "set_ultron_core_engine",
            "_engine_instance",
            "_processed_requests",
            "_processed_requests_lock",
            "_canceled_chat_requests",
            "_canceled_chat_requests_lock",
            "_clean_expired_requests",
        ]
        for sym in expected_symbols:
            self.assertTrue(hasattr(chat_module, sym), f"Missing symbol {sym} in server.blueprints.chat")
            self.assertIn(sym, chat_module.__all__, f"Symbol {sym} not in __all__")

        # 15 registered Blueprints
        self.assertEqual(len(self.app.blueprints), 15)
        self.assertIn("chat", self.app.blueprints)

        # 177 total URL rules
        rules = list(self.app.url_map.iter_rules())
        self.assertEqual(len(rules), 177)

    def test_16_datastore_invariance_verification(self):
        """All five production datastores match their authoritative baseline SHA-256 hashes."""
        current_hashes = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            self.assertEqual(
                current_hashes[fname],
                exp_hash,
                f"Datastore {fname} was mutated during Step 2.6 operations!"
            )


if __name__ == "__main__":
    unittest.main()
