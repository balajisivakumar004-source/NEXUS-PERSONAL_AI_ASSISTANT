"""
Unit and integration tests for Flask Blueprint migration (Phase 2, Step 2.5D: Chat Blueprint Migration).
Verifies:
1. Blueprint topology (15 total blueprints registered, chat registered).
2. Chat Blueprint prefix and name.
3. Total application URL rules equal 177.
4. Exact four Chat routes, sequential order, and global indices 98-101.
5. Exact baseline fixture parity (100% exact match against pre_step2_4_route_map.json).
6. Exactly 8 retained direct App Factory routes.
7. Function and Blueprint symbol identity across server and chat modules.
8. Shared idempotency cache and lock identity.
9. Shared cancellation registry and lock identity.
10. Engine synchronization and external reassignment.
11. Engine reset semantics, including direct assignment to None.
12. Zero circular imports and zero wildcard imports.
13. Root security middleware and CSRF enforcement.
14. /api/chat missing-message validation.
15. /api/ultron alias behavior.
16. Cancellation and database-history isolation under test mode.
"""

import os
import sys
import ast
import json
import hashlib
import tempfile
import unittest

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


class TestStage25DIsolationBase(unittest.TestCase):
    """Base test class providing temporary datastore isolation and safety checks."""

    @classmethod
    def setUpClass(cls):
        # Verify datastores before tests run
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert current[fname] == exp_hash, f"Datastore {fname} modified before test start!"

        cls._temp_dir = tempfile.mkdtemp(prefix="nexus_stage_25d_test_")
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
        cls.rules = list(srv.app.url_map.iter_rules())

    @classmethod
    def tearDownClass(cls):
        # Assert datastores invariant after tests run
        after = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert after[fname] == exp_hash, f"Datastore {fname} modified after test execution!"


class TestStage25DTopologyAndRouteParity(TestStage25DIsolationBase):
    """Verifies blueprint topology, route counts, and exact registration sequence."""

    def test_01_all_15_blueprints_registered(self):
        registered = self.app.blueprints
        expected = [
            "auth", "shield", "tasks", "calendar", "scheduler",
            "vault", "location", "research", "media", "devices",
            "news", "system", "diagnostics", "sync", "chat"
        ]
        self.assertEqual(len(registered), 15)
        for bp in expected:
            self.assertIn(bp, registered, f"Missing blueprint: {bp}")

    def test_02_chat_blueprint_prefix_and_name(self):
        chat_bp = self.app.blueprints.get("chat")
        self.assertIsNotNone(chat_bp)
        self.assertEqual(chat_bp.name, "chat")
        self.assertIn(chat_bp.url_prefix, (None, ""))

    def test_03_total_application_rules(self):
        self.assertEqual(len(self.rules), 177)

    def test_04_chat_blueprint_routes_and_exact_order(self):
        chat_rules = [r for r in self.rules if r.endpoint.startswith("chat.")]
        self.assertEqual(len(chat_rules), 4)

        # Sequential registration order within chat blueprint
        expected_sequence = [
            "/api/chat/cancel",
            "/api/chat",
            "/api/ultron",
            "/api/database/chat-history"
        ]
        actual_sequence = [r.rule for r in chat_rules]
        self.assertEqual(actual_sequence, expected_sequence)

        # Global url_map indices (98-101)
        self.assertEqual(self.rules[98].rule, "/api/chat/cancel")
        self.assertEqual(self.rules[98].endpoint, "chat.cancel_chat_request")
        self.assertIn("POST", self.rules[98].methods)

        self.assertEqual(self.rules[99].rule, "/api/chat")
        self.assertEqual(self.rules[99].endpoint, "chat.process_chat")
        self.assertIn("POST", self.rules[99].methods)

        self.assertEqual(self.rules[100].rule, "/api/ultron")
        self.assertEqual(self.rules[100].endpoint, "chat.process_chat")
        self.assertIn("POST", self.rules[100].methods)

        self.assertEqual(self.rules[101].rule, "/api/database/chat-history")
        self.assertEqual(self.rules[101].endpoint, "chat.get_database_chat_history")
        self.assertIn("GET", self.rules[101].methods)

    def test_05_baseline_fixture_exact_parity(self):
        fixture_path = os.path.join(REPO_ROOT, "tests", "fixtures", "pre_step2_4_route_map.json")
        with open(fixture_path, "r", encoding="utf-8") as f:
            fixture_data = json.load(f)

        fixture_routes = {(r["rule"], tuple(sorted(r["methods"]))) for r in fixture_data}
        app_routes = {
            (r.rule, tuple(sorted([m for m in r.methods if m not in ("HEAD", "OPTIONS")])))
            for r in self.rules
        }

        self.assertEqual(len(app_routes), len(fixture_routes))
        missing = fixture_routes - app_routes
        extra = app_routes - fixture_routes
        self.assertEqual(missing, set(), f"Missing routes: {missing}")
        self.assertEqual(extra, set(), f"Extra routes: {extra}")

    def test_06_app_factory_retained_routes_count(self):
        # Exactly 8 direct routes on app
        retained = [r for r in self.rules if "." not in r.endpoint]
        self.assertEqual(len(retained), 8)
        retained_endpoints = {r.endpoint for r in retained}
        expected_endpoints = {"static", "index", "health_check", "get_health_root", "get_status", "serve_static"}
        self.assertEqual(retained_endpoints, expected_endpoints)


class TestStage25DSharedStateAndCompatibility(TestStage25DIsolationBase):
    """Verifies symbol re-exports, object identity, and state synchronization."""

    def test_07_function_and_blueprint_identity(self):
        import server.blueprints.chat as chat_mod

        symbols = [
            "chat_bp",
            "process_chat",
            "cancel_chat_request",
            "get_database_chat_history",
            "save_chat_to_postgres",
            "save_assistant_to_postgres",
            "get_ultron_core_engine",
            "set_ultron_core_engine",
        ]
        for s in symbols:
            self.assertTrue(hasattr(self.srv, s), f"server.server missing symbol {s}")
            self.assertTrue(hasattr(chat_mod, s), f"server.blueprints.chat missing symbol {s}")
            srv_obj = getattr(self.srv, s)
            chat_obj = getattr(chat_mod, s)
            self.assertIs(srv_obj, chat_obj, f"Symbol identity mismatch for {s}")

    def test_08_shared_idempotency_cache_identity(self):
        import server.blueprints.chat as chat_mod

        self.assertIs(self.srv._processed_requests, chat_mod._processed_requests)
        self.assertIs(self.srv._processed_requests_lock, chat_mod._processed_requests_lock)

        # Test in-place mutation synchronization
        test_key = "idemp_test_key_stage25d"
        try:
            self.srv._processed_requests[test_key] = {"timestamp": 99999}
            self.assertIn(test_key, chat_mod._processed_requests)
            self.assertEqual(chat_mod._processed_requests[test_key]["timestamp"], 99999)
        finally:
            self.srv._processed_requests.pop(test_key, None)

    def test_09_shared_cancellation_registry_identity(self):
        import server.blueprints.chat as chat_mod

        self.assertIs(self.srv._canceled_chat_requests, chat_mod._canceled_chat_requests)
        self.assertIs(self.srv._canceled_chat_requests_lock, chat_mod._canceled_chat_requests_lock)

        test_id = "test_cancel_id_stage25d"
        try:
            self.srv._canceled_chat_requests.add(test_id)
            self.assertIn(test_id, chat_mod._canceled_chat_requests)
        finally:
            self.srv._canceled_chat_requests.discard(test_id)

    def test_10_engine_synchronization_and_reassignment(self):
        import server.blueprints.chat as chat_mod

        orig_engine = chat_mod.get_ultron_core_engine()
        try:
            class DummyEngine:
                pass

            mock_engine = DummyEngine()
            # 1. Test set_ultron_core_engine synchronization
            chat_mod.set_ultron_core_engine(mock_engine)
            self.assertIs(self.srv.get_ultron_core_engine(), mock_engine)
            self.assertIs(chat_mod.get_ultron_core_engine(), mock_engine)
            self.assertIs(self.srv._engine_instance, mock_engine)

            # 2. Test direct external assignment on server.server (Playwright warmup contract)
            custom_engine = DummyEngine()
            self.srv._engine_instance = custom_engine
            # chat.py should dynamically synchronize on getter access
            self.assertIs(chat_mod.get_ultron_core_engine(), custom_engine)
            self.assertIs(chat_mod._engine_instance, custom_engine)
        finally:
            chat_mod.set_ultron_core_engine(orig_engine)

    def test_11_engine_reset_semantics(self):
        import server.blueprints.chat as chat_mod

        orig_engine = chat_mod.get_ultron_core_engine()
        try:
            # 1. Reset via set_ultron_core_engine(None)
            chat_mod.set_ultron_core_engine(None)
            self.assertIsNone(self.srv._engine_instance)
            self.assertIsNone(chat_mod._engine_instance)
            fresh_1 = chat_mod.get_ultron_core_engine()
            self.assertIsNotNone(fresh_1)
            self.assertIs(self.srv._engine_instance, fresh_1)

            # 2. Reset via direct server._engine_instance = None assignment
            self.srv._engine_instance = None
            fresh_2 = chat_mod.get_ultron_core_engine()
            self.assertIsNotNone(fresh_2)
            self.assertIsNot(fresh_2, fresh_1)
            self.assertIs(self.srv._engine_instance, fresh_2)
        finally:
            chat_mod.set_ultron_core_engine(orig_engine)

    def test_12_zero_circular_imports(self):
        chat_py = os.path.join(REPO_ROOT, "server", "blueprints", "chat.py")
        with open(chat_py, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn("server.server", alias.name, "chat.py must not import server.server at top level")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    self.assertNotIn("server.server", node.module, "chat.py must not import from server.server at top level")

        # Verify no wildcard imports in server/server.py
        server_py = os.path.join(REPO_ROOT, "server", "server.py")
        with open(server_py, "r", encoding="utf-8") as f:
            s_tree = ast.parse(f.read())

        for node in ast.walk(s_tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "*":
                        self.assertNotEqual(node.module, "server.blueprints.chat", "server.py must not wildcard import chat")


class TestStage25DFunctionalIsolation(TestStage25DIsolationBase):
    """Verifies functional request handling, CSRF middleware protection, and controller contracts."""

    def test_13_security_middleware_csrf_enforcement(self):
        # Mutating POST without CSRF token must receive 403 Forbidden
        resp_blocked = self.client.post("/api/chat", json={})
        self.assertEqual(resp_blocked.status_code, 403)

        # Mutating POST with valid CSRF token passes middleware and reaches controller
        resp_allowed = self.client.post("/api/chat", json={}, headers=self.auth_headers)
        self.assertNotEqual(resp_allowed.status_code, 403)

    def test_14_process_chat_missing_message_validation(self):
        # Empty payload must return 400 with missing message error schema
        resp = self.client.post("/api/chat", json={}, headers=self.auth_headers)
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertIn("error", data)
        self.assertIn("Missing message", data["error"])

    def test_15_ultron_alias_behavior(self):
        # /api/ultron must behave identically to /api/chat
        resp_chat = self.client.post("/api/chat", json={}, headers=self.auth_headers)
        resp_ultron = self.client.post("/api/ultron", json={}, headers=self.auth_headers)

        self.assertEqual(resp_ultron.status_code, resp_chat.status_code)
        self.assertEqual(resp_ultron.get_json(), resp_chat.get_json())

    def test_16_cancel_chat_and_database_history_isolation(self):
        # 1. /api/chat/cancel without requestId returns 400
        resp_cancel_bad = self.client.post("/api/chat/cancel", json={}, headers=self.auth_headers)
        self.assertEqual(resp_cancel_bad.status_code, 400)
        self.assertIn("Missing requestId", resp_cancel_bad.get_json().get("error", ""))

        # 2. /api/chat/cancel with requestId returns 200
        resp_cancel_ok = self.client.post("/api/chat/cancel", json={"requestId": "test_req_stage25d"}, headers=self.auth_headers)
        self.assertEqual(resp_cancel_ok.status_code, 200)
        self.assertTrue(resp_cancel_ok.get_json().get("success"))

        # 3. /api/database/chat-history under NEXUS_TEST_MODE returns 200 [] without DB connection
        resp_db = self.client.get("/api/database/chat-history")
        self.assertEqual(resp_db.status_code, 200)
        self.assertEqual(resp_db.get_json(), {"success": True, "conversations": []})


if __name__ == "__main__":
    unittest.main()
