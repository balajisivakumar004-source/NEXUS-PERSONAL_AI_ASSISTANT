"""
Unit and integration tests for Flask Blueprint migration (Phase 2, Step 2.5C: Diagnostics & Sync).
Verifies:
1. Blueprint topology (14 total blueprints registered, diagnostics and sync registered).
2. Route parity (21 Diagnostics routes, 11 Sync routes, 12 remaining app routes, 177 total routes).
3. Baseline route map parity (100% exact match against pre_step2_4_route_map.json fixture).
4. Duplicate route registration priority (/api/diagnostics/system-check and /api/diagnostics/quick-check).
5. Explicit handler re-export & object identity (all 28 handlers + companion auth helpers).
6. Architecture & zero circular imports (blueprints must not import server.server).
7. Functional request handling via app.test_client() with strict datastore isolation.
8. Datastore cryptographic invariance before and after test execution.
"""

import os
import sys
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


class TestStage25CIsolationBase(unittest.TestCase):
    """Base test class providing temporary datastore isolation and safety checks."""

    @classmethod
    def setUpClass(cls):
        # Verify datastores before tests run
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert current[fname] == exp_hash, f"Datastore {fname} modified before test start!"

        cls._temp_dir = tempfile.mkdtemp(prefix="nexus_stage_25c_test_")
        cls._auth_dir = os.path.join(cls._temp_dir, "auth")
        os.makedirs(cls._auth_dir, exist_ok=True)

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = cls._auth_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = os.path.join(cls._temp_dir, "conversations.json")
        os.environ["NEXUS_MEMORY_FILE"] = os.path.join(cls._temp_dir, "nexus_memory.json")

        from server.server import app
        from core.auth.dev_bypass import get_dev_csrf_token

        cls.app = app
        cls.client = app.test_client()
        cls.csrf_token = get_dev_csrf_token()
        cls.auth_headers = {"X-CSRF-Token": cls.csrf_token}

    @classmethod
    def tearDownClass(cls):
        # Assert datastores invariant after tests run
        after = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert after[fname] == exp_hash, f"Datastore {fname} modified after test execution!"


class TestStage25CBlueprintTopology(TestStage25CIsolationBase):
    """Verifies blueprint registration on the Flask application."""

    def test_01_all_14_blueprints_registered(self):
        registered = self.app.blueprints
        expected = [
            "auth", "shield", "tasks", "calendar", "scheduler",
            "vault", "location", "research", "media", "devices",
            "news", "system", "diagnostics", "sync"
        ]
        self.assertEqual(len(registered), 14)
        for bp in expected:
            self.assertIn(bp, registered, f"Missing blueprint: {bp}")

    def test_02_blueprint_prefixes(self):
        self.assertEqual(self.app.blueprints["auth"].url_prefix, "/api/auth")
        self.assertEqual(self.app.blueprints["shield"].url_prefix, "/api/shield")
        self.assertEqual(self.app.blueprints["tasks"].url_prefix, "/api/tasks")
        self.assertIn(self.app.blueprints["diagnostics"].url_prefix, (None, ""))
        self.assertIn(self.app.blueprints["sync"].url_prefix, (None, ""))

    def test_03_no_duplicate_blueprint_names(self):
        names = list(self.app.blueprints.keys())
        self.assertEqual(len(names), len(set(names)))


class TestStage25CRouteParity(TestStage25CIsolationBase):
    """Verifies all Diagnostics and Sync routes exist with correct HTTP methods."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rules = list(cls.app.url_map.iter_rules())

    def test_01_total_application_rules(self):
        self.assertEqual(len(self.rules), 177)

    def test_02_diagnostics_routes_count_and_methods(self):
        diag_rules = [r for r in self.rules if r.endpoint.startswith("diagnostics.")]
        self.assertEqual(len(diag_rules), 21)

    def test_03_sync_routes_count_and_methods(self):
        sync_rules = [r for r in self.rules if r.endpoint.startswith("sync.")]
        self.assertEqual(len(sync_rules), 11)

    def test_04_baseline_fixture_exact_parity(self):
        fixture_path = os.path.join(REPO_ROOT, "tests", "fixtures", "pre_step2_4_route_map.json")
        with open(fixture_path, "r", encoding="utf-8") as f:
            baseline = json.load(f)

        current_rules = []
        for r in self.rules:
            methods = sorted([m for m in r.methods if m not in ("HEAD", "OPTIONS")])
            current_rules.append({"rule": r.rule, "methods": methods})

        baseline_set = set((r["rule"], tuple(sorted(r["methods"]))) for r in baseline)
        current_set = set((r["rule"], tuple(sorted(r["methods"]))) for r in current_rules)

        missing = baseline_set - current_set
        extra = current_set - baseline_set
        self.assertEqual(missing, set(), f"Missing routes: {missing}")
        self.assertEqual(extra, set(), f"Extra routes: {extra}")

    def test_05_duplicate_route_dispatch_priority(self):
        adapter = self.app.url_map.bind("localhost")

        ep1, _ = adapter.match("/api/diagnostics/system-check", method="GET")
        self.assertEqual(ep1, "diagnostics.run_system_check_endpoint")

        ep2, _ = adapter.match("/api/diagnostics/quick-check", method="GET")
        self.assertEqual(ep2, "diagnostics.run_quick_check_endpoint")


class TestStage25CHandlerReExports(TestStage25CIsolationBase):
    """Verifies all migrated handlers are explicitly re-exported with identical object identity."""

    def test_01_diagnostics_handler_identity(self):
        import server.server as s
        import server.blueprints.diagnostics as d

        handlers = [
            "get_provider_health",
            "get_routing_diagnostics",
            "run_system_check_endpoint",
            "run_quick_check_endpoint",
            "run_full_health_endpoint",
            "run_performance_report_endpoint",
            "diagnostics_system_check",
            "diagnostics_realworld_qa",
            "diagnostics_full_check",
            "diagnostics_create_baseline",
            "diagnostics_get_baseline",
            "diagnostics_regression_compare",
            "diagnostics_regression_quick",
            "diagnostics_regression_full",
            "diagnostics_regression",
            "diagnostics_release_gate",
            "diagnostics_continuous_monitor",
            "diagnostics_quick_check",
            "diagnostics_incidents",
            "diagnostics_history",
            "diagnostics_explain_failure",
        ]

        for h in handlers:
            s_func = getattr(s, h, None)
            d_func = getattr(d, h, None)
            self.assertIsNotNone(s_func, f"server.server missing handler: {h}")
            self.assertIsNotNone(d_func, f"diagnostics.py missing handler: {h}")
            self.assertIs(s_func, d_func, f"Identity mismatch for handler: {h}")

    def test_02_sync_handler_identity(self):
        import server.server as s
        import server.blueprints.sync as syn

        handlers = [
            "sync_ping",
            "verify_token",
            "sync_history",
            "sync_conversations",
            "delete_conversation",
            "clear_session_endpoint",
            "sync_message",
            "check_companion_auth",
            "get_last_companion_active_time",
        ]

        for h in handlers:
            s_func = getattr(s, h, None)
            syn_func = getattr(syn, h, None)
            self.assertIsNotNone(s_func, f"server.server missing handler: {h}")
            self.assertIsNotNone(syn_func, f"sync.py missing handler: {h}")
            self.assertIs(s_func, syn_func, f"Identity mismatch for handler: {h}")


class TestStage25CArchitectureAndZeroCycles(TestStage25CIsolationBase):
    """Verifies that blueprints do not import server.server or contain wildcard imports."""

    def test_01_diagnostics_no_server_import(self):
        diag_path = os.path.join(REPO_ROOT, "server", "blueprints", "diagnostics.py")
        with open(diag_path, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn("import server.server", code)
        self.assertNotIn("from server.server", code)
        self.assertNotIn("from server import server", code)

    def test_02_sync_no_server_import(self):
        sync_path = os.path.join(REPO_ROOT, "server", "blueprints", "sync.py")
        with open(sync_path, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn("import server.server", code)
        self.assertNotIn("from server.server", code)
        self.assertNotIn("from server import server", code)

    def test_03_server_uses_explicit_imports(self):
        server_path = os.path.join(REPO_ROOT, "server", "server.py")
        with open(server_path, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn("from server.blueprints.diagnostics import *", code)
        self.assertNotIn("from server.blueprints.sync import *", code)
        self.assertNotIn("from blueprints.diagnostics import *", code)
        self.assertNotIn("from blueprints.sync import *", code)


class TestStage25CFunctionalBehavior(TestStage25CIsolationBase):
    """Functional tests exercising endpoints via app.test_client()."""

    def test_01_sync_ping_unauthorized(self):
        resp = self.client.get("/api/sync/ping")
        self.assertEqual(resp.status_code, 401)
        data = resp.get_json()
        self.assertIn("error", data)

    def test_02_sync_verify_token_missing_token(self):
        resp = self.client.post("/api/sync/verify-token", json={}, headers=self.auth_headers)
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertFalse(data.get("valid"))

    def test_03_sync_verify_token_invalid_token(self):
        resp = self.client.post(
            "/api/sync/verify-token",
            json={"token": "invalid_test_token_xyz"},
            headers=self.auth_headers
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data.get("valid"))

    def test_04_sync_history(self):
        resp = self.client.get("/api/sync/history?sessionId=test_isolated_session")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertIsInstance(data.get("history"), list)

    def test_05_chat_history_alias(self):
        resp = self.client.get("/api/chat/history?sessionId=test_isolated_session")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertIsInstance(data.get("history"), list)

    def test_06_routing_diagnostics(self):
        resp = self.client.get("/api/diagnostics/routing")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_07_api_status_endpoint(self):
        resp = self.client.get("/api/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("phoneConnected", data)
        self.assertIn("companionConnected", data)
        self.assertIn("status", data)


if __name__ == "__main__":
    unittest.main()
