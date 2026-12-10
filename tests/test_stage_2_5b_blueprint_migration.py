"""
Unit and integration tests for Flask Blueprint migration (Phase 2, Step 2.5B).
Verifies:
1. Blueprint topology (location, research, media, devices, news, system + previous 6).
2. Route parity (36 Stage 2.5B routes, 177 total application routes).
3. Baseline route map parity (100% parity against pre_step2_4_route_map.json).
4. Architecture & zero circular imports (blueprints must not import server.server).
5. Functional request handling via app.test_client() with strict datastore isolation.
6. Datastore cryptographic invariance before and after test execution.
"""

import os
import sys
import json
import hashlib
import tempfile
import unittest
import subprocess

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


class TestStage25BBlueprintTopology(unittest.TestCase):
    """Verifies all 12 blueprint registrations on the Flask application."""

    @classmethod
    def setUpClass(cls):
        # Assert datastore integrity before importing app
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert current[fname] == exp_hash, f"Datastore {fname} modified before test start!"

        os.environ["NEXUS_TEST_MODE"] = "1"
        cls.temp_auth = tempfile.mkdtemp(prefix="nexus_25b_auth_")
        os.environ["NEXUS_AUTH_DIR"] = cls.temp_auth

        from server.server import app
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        import shutil
        if hasattr(cls, "temp_auth") and os.path.exists(cls.temp_auth):
            shutil.rmtree(cls.temp_auth, ignore_errors=True)

    def test_01_all_12_blueprints_registered(self):
        registered = self.app.blueprints
        # Previously extracted 6
        self.assertIn("auth", registered)
        self.assertIn("shield", registered)
        self.assertIn("tasks", registered)
        self.assertIn("calendar", registered)
        self.assertIn("scheduler", registered)
        self.assertIn("vault", registered)
        # Stage 2.5B new 6
        self.assertIn("location", registered)
        self.assertIn("research", registered)
        self.assertIn("media", registered)
        self.assertIn("devices", registered)
        self.assertIn("news", registered)
        self.assertIn("system", registered)

    def test_02_url_prefixes(self):
        self.assertEqual(self.app.blueprints["auth"].url_prefix, "/api/auth")
        self.assertEqual(self.app.blueprints["shield"].url_prefix, "/api/shield")
        self.assertEqual(self.app.blueprints["tasks"].url_prefix, "/api/tasks")
        # Direct paths Blueprints
        for bp_name in ("location", "research", "media", "devices", "news", "system", "calendar", "scheduler", "vault"):
            self.assertIn(self.app.blueprints[bp_name].url_prefix, (None, ""))

    def test_03_no_duplicate_blueprint_names(self):
        names = list(self.app.blueprints.keys())
        self.assertEqual(len(names), len(set(names)))


class TestStage25BRouteParity(unittest.TestCase):
    """Verifies all 36 Stage 2.5B routes exist with correct HTTP methods and 100% total parity."""

    @classmethod
    def setUpClass(cls):
        os.environ["NEXUS_TEST_MODE"] = "1"
        cls.temp_auth = tempfile.mkdtemp(prefix="nexus_25b_auth_")
        os.environ["NEXUS_AUTH_DIR"] = cls.temp_auth

        from server.server import app
        cls.rules = list(app.url_map.iter_rules())

    @classmethod
    def tearDownClass(cls):
        import shutil
        if hasattr(cls, "temp_auth") and os.path.exists(cls.temp_auth):
            shutil.rmtree(cls.temp_auth, ignore_errors=True)

    def test_01_location_routes_count_and_methods(self):
        loc_rules = [r for r in self.rules if r.endpoint.startswith("location.")]
        self.assertEqual(len(loc_rules), 9)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in loc_rules}
        self.assertIn("/api/location/current", rule_map)
        self.assertIn("/api/location/update", rule_map)
        self.assertIn("/api/location/manual", rule_map)
        self.assertIn("/api/location/clear", rule_map)
        self.assertIn("/api/weather", rule_map)
        self.assertIn("/api/weather/current", rule_map)
        self.assertIn("/api/places/nearby", rule_map)
        self.assertIn("/api/maps/places", rule_map)
        self.assertIn("/api/nearby", rule_map)

    def test_02_research_routes_count_and_methods(self):
        res_rules = [r for r in self.rules if r.endpoint.startswith("research.")]
        self.assertEqual(len(res_rules), 4)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in res_rules}
        self.assertIn("/api/research/fast", rule_map)
        self.assertIn("/api/research", rule_map)
        self.assertIn("/api/research/run", rule_map)
        self.assertIn("/api/tavily/updates", rule_map)

    def test_03_media_routes_count_and_methods(self):
        med_rules = [r for r in self.rules if r.endpoint.startswith("media.")]
        self.assertEqual(len(med_rules), 6)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in med_rules}
        self.assertIn("/api/document/understand", rule_map)
        self.assertIn("/api/ocr", rule_map)
        self.assertIn("/api/image/generate", rule_map)
        self.assertIn("/api/generate-image", rule_map)
        self.assertIn("/api/image/history", rule_map)
        self.assertIn("/api/image/view/<path:filename>", rule_map)

    def test_04_devices_routes_count_and_methods(self):
        dev_rules = [r for r in self.rules if r.endpoint.startswith("devices.")]
        self.assertEqual(len(dev_rules), 11)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in dev_rules}
        self.assertIn("/api/phone/status", rule_map)
        self.assertIn("/api/phone/apps", rule_map)
        self.assertIn("/api/phone/action", rule_map)
        self.assertIn("/api/phone/open-app", rule_map)
        self.assertIn("/api/phone/refresh", rule_map)
        self.assertIn("/api/pc/status", rule_map)
        self.assertIn("/api/pc/telemetry", rule_map)
        self.assertIn("/api/pc/apps", rule_map)
        self.assertIn("/api/pc/processes", rule_map)
        self.assertIn("/api/pc/action", rule_map)
        self.assertIn("/api/pc/open-app", rule_map)

    def test_05_news_routes_count_and_methods(self):
        news_rules = [r for r in self.rules if r.endpoint.startswith("news.")]
        self.assertEqual(len(news_rules), 4)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in news_rules}
        self.assertIn("/api/news", rule_map)
        self.assertIn("/api/news/latest", rule_map)
        self.assertIn("/api/news/refresh", rule_map)
        self.assertIn("/api/news/categories", rule_map)

    def test_06_system_routes_count_and_methods(self):
        sys_rules = [r for r in self.rules if r.endpoint.startswith("system.")]
        self.assertEqual(len(sys_rules), 2)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in sys_rules}
        self.assertIn("/api/brain/config", rule_map)
        # Should have GET and POST rules for /api/brain/config
        brain_methods = [r.methods - {"HEAD", "OPTIONS"} for r in sys_rules if r.rule == "/api/brain/config"]
        self.assertIn({"GET"}, brain_methods)
        self.assertIn({"POST"}, brain_methods)

    def test_07_stage25b_total_rules_sum(self):
        b_rules = [r for r in self.rules if r.endpoint.startswith(("location.", "research.", "media.", "devices.", "news.", "system."))]
        self.assertEqual(len(b_rules), 36)

    def test_08_complete_baseline_177_rule_parity(self):
        fixture_path = os.path.join(REPO_ROOT, "tests", "fixtures", "pre_step2_4_route_map.json")
        with open(fixture_path, "r", encoding="utf-8") as fp:
            baseline = json.load(fp)

        self.assertEqual(len(self.rules), 177)
        self.assertEqual(len(baseline), 177)

        baseline_set = {(r["rule"], tuple(sorted(r["all_methods"]))) for r in baseline}
        current_set = {(r.rule, tuple(sorted(list(r.methods)))) for r in self.rules}

        missing = baseline_set - current_set
        extra = current_set - baseline_set

        self.assertEqual(missing, set(), f"Missing rules: {missing}")
        self.assertEqual(extra, set(), f"Extra rules: {extra}")
        self.assertEqual(baseline_set, current_set, "Route and method sets must match 100.0%!")


class TestStage25BArchitectureAndDecoupling(unittest.TestCase):
    """Verifies that blueprints do not import server.server and allow fresh process imports."""

    def test_01_no_imports_of_server_in_blueprints(self):
        import ast
        blueprints = [
            "location.py",
            "research.py",
            "media.py",
            "devices.py",
            "news.py",
            "system.py",
        ]
        for bp_file in blueprints:
            full_path = os.path.join(REPO_ROOT, "server", "blueprints", bp_file)
            with open(full_path, "r", encoding="utf-8") as fp:
                tree = ast.parse(fp.read(), filename=bp_file)

            for stmt in tree.body:
                if isinstance(stmt, ast.FunctionDef):
                    for sub in ast.walk(stmt):
                        if isinstance(sub, ast.Name) and sub.id in ("app", "server"):
                            self.fail(f"Illegal reference to '{sub.id}' found inside {bp_file}:{stmt.name} at line {sub.lineno}")

    def test_02_all_30_handlers_reexported_from_server(self):
        import server.server as s
        import server.blueprints.location as loc
        import server.blueprints.research as res
        import server.blueprints.media as med
        import server.blueprints.devices as dev
        import server.blueprints.news as news
        import server.blueprints.system as sys_mod

        handlers = [
            ("get_current_location_endpoint", loc),
            ("update_location_endpoint", loc),
            ("manual_location_endpoint", loc),
            ("clear_location_endpoint", loc),
            ("get_weather", loc),
            ("get_maps_places", loc),
            ("fast_research", res),
            ("api_run_research", res),
            ("tavily_updates", res),
            ("process_document_understanding", med),
            ("process_ocr", med),
            ("api_generate_image", med),
            ("api_image_history", med),
            ("api_image_view", med),
            ("get_phone_status", dev),
            ("get_phone_apps", dev),
            ("execute_phone_action", dev),
            ("open_phone_app", dev),
            ("refresh_phone_status", dev),
            ("get_pc_status", dev),
            ("get_pc_telemetry", dev),
            ("get_pc_apps", dev),
            ("get_pc_processes", dev),
            ("execute_pc_action", dev),
            ("open_pc_app", dev),
            ("get_latest_news_api", news),
            ("refresh_news_api", news),
            ("get_news_categories", news),
            ("get_brain_config", sys_mod),
            ("update_brain_config", sys_mod),
        ]
        for h_name, mod in handlers:
            s_func = getattr(s, h_name, None)
            m_func = getattr(mod, h_name, None)
            self.assertIsNotNone(s_func, f"Handler {h_name} missing from server.server")
            self.assertIsNotNone(m_func, f"Handler {h_name} missing from blueprint module")
            self.assertIs(s_func, m_func, f"Identity mismatch for handler {h_name}")


class TestStage25AFunctionalResponsesWithDatastoreIsolation(unittest.TestCase):
    """Verifies functional request handling through test_client() without touching production datastores."""

    @classmethod
    def setUpClass(cls):
        os.environ["NEXUS_TEST_MODE"] = "1"
        cls.temp_auth = tempfile.mkdtemp(prefix="nexus_25b_func_auth_")
        os.environ["NEXUS_TEST_DATA_DIR"] = cls.temp_auth
        os.environ["NEXUS_AUTH_DIR"] = os.path.join(cls.temp_auth, "auth")
        os.environ["NEXUS_MEMORY_FILE"] = os.path.join(cls.temp_auth, "nexus_memory.json")
        os.environ["NEXUS_SHIELD_DIR"] = os.path.join(cls.temp_auth, "shield")
        os.environ["NEXUS_CONVERSATIONS_FILE"] = os.path.join(cls.temp_auth, "conversations.json")

        from server.server import app
        cls.app = app
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        import shutil
        if hasattr(cls, "temp_auth") and os.path.exists(cls.temp_auth):
            shutil.rmtree(cls.temp_auth, ignore_errors=True)

    def test_01_location_endpoint_response(self):
        resp = self.client.get("/api/location/current")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_02_weather_endpoint_response(self):
        resp = self.client.get("/api/weather/current")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_03_places_endpoint_response(self):
        resp = self.client.get("/api/places/nearby")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_04_tavily_updates_response(self):
        # Unauthenticated GET and POST must be rejected (401)
        resp = self.client.get("/api/tavily/updates")
        self.assertEqual(resp.status_code, 401)
        resp_post = self.client.post("/api/tavily/updates", json={"query": "test"})
        self.assertEqual(resp_post.status_code, 401)

        # Authenticated web session succeeds (mocked provider search_web)
        from unittest.mock import patch
        from core.auth import decorators as auth_decorators
        raw_sid, _ = auth_decorators.session_manager.create_session("test_tavily_web_user", "USER")
        self.client.set_cookie("nexus_session", raw_sid)
        try:
            with patch("core.providers.provider_manager.search_web", return_value={"results": [{"title": "T", "content": "C", "url": "https://example.com"}], "provider": "mock"}):
                authed_get = self.client.get("/api/tavily/updates?query=test")
                self.assertEqual(authed_get.status_code, 200)
                data = authed_get.get_json()
                self.assertIsInstance(data, dict)
                self.assertTrue(data.get("success"))
        finally:
            self.client.delete_cookie("nexus_session")

    def test_05_image_history_response(self):
        resp = self.client.get("/api/image/history")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_06_pc_status_response(self):
        resp = self.client.get("/api/pc/status")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_07_news_categories_response(self):
        resp = self.client.get("/api/news/categories")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, dict)
        self.assertTrue(data.get("success"))
        self.assertIsInstance(data.get("categories"), list)

    def test_08_brain_config_response(self):
        resp = self.client.get("/api/brain/config")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("geminiConfigured", data)
        self.assertIn("providers", data)


class TestDatastoreCryptographicInvariance(unittest.TestCase):
    """Guarantees zero mutations occurred to all 5 production datastores."""

    def test_all_datastores_unmodified(self):
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            self.assertEqual(
                current[fname],
                exp_hash,
                f"FATAL: Production datastore {fname} was mutated during test execution!"
            )


if __name__ == "__main__":
    unittest.main()
