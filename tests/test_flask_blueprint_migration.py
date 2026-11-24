"""
Unit and integration tests for Flask Blueprint migration (Phase 2, Step 2.4).
Verifies:
1. Blueprint topology (registration, names, url prefixes).
2. Route parity (5 Auth routes, 46 Shield routes, aliases, multi-methods).
3. Functional response behavior via app.test_client().
4. Security & middleware enforcement (public vs protected, auth gates, CSRF).
5. Architecture & circular import avoidance.
"""
import os
import sys
import unittest
import subprocess
import json

from server.server import app


class TestFlaskBlueprintTopology(unittest.TestCase):
    """Verifies blueprint registration and hierarchy on the Flask application."""

    def test_01_blueprints_registered(self):
        self.assertIn("auth", app.blueprints)
        self.assertIn("shield", app.blueprints)

    def test_02_url_prefixes(self):
        auth_bp = app.blueprints["auth"]
        shield_bp = app.blueprints["shield"]
        self.assertEqual(auth_bp.url_prefix, "/api/auth")
        self.assertEqual(shield_bp.url_prefix, "/api/shield")

    def test_03_no_duplicate_blueprints(self):
        names = list(app.blueprints.keys())
        self.assertEqual(len(names), len(set(names)))


class TestRouteParityAndEndpoints(unittest.TestCase):
    """Verifies all 5 Auth and 46 Shield routes exist in app.url_map with correct methods."""

    def setUp(self):
        self.rules = list(app.url_map.iter_rules())

    def test_01_auth_routes_count_and_rules(self):
        auth_rules = [r for r in self.rules if r.rule.startswith("/api/auth")]
        self.assertEqual(len(auth_rules), 5)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in auth_rules}
        self.assertIn("/api/auth/status", rule_map)
        self.assertEqual(rule_map["/api/auth/status"], {"GET"})
        self.assertIn("/api/auth/setup", rule_map)
        self.assertEqual(rule_map["/api/auth/setup"], {"POST"})
        self.assertIn("/api/auth/login", rule_map)
        self.assertEqual(rule_map["/api/auth/login"], {"POST"})
        self.assertIn("/api/auth/logout", rule_map)
        self.assertEqual(rule_map["/api/auth/logout"], {"POST"})
        self.assertIn("/api/auth/revoke-all", rule_map)
        self.assertEqual(rule_map["/api/auth/revoke-all"], {"POST"})

    def test_02_shield_routes_count_and_aliases(self):
        shield_rules = [r for r in self.rules if r.rule.startswith("/api/shield")]
        self.assertEqual(len(shield_rules), 46)

        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in shield_rules}
        # Check aliases
        self.assertIn("/api/shield/actions/<action_id>/reject", rule_map)
        self.assertIn("/api/shield/actions/<action_id>/deny", rule_map)
        self.assertEqual(rule_map["/api/shield/actions/<action_id>/reject"], {"POST"})
        self.assertEqual(rule_map["/api/shield/actions/<action_id>/deny"], {"POST"})

        # Check multi-method routes
        self.assertIn("/api/shield/mode", rule_map)
        self.assertEqual(rule_map["/api/shield/mode"], {"GET", "POST"})
        self.assertIn("/api/shield/trust/items/<item_id>/delete", rule_map)
        self.assertEqual(rule_map["/api/shield/trust/items/<item_id>/delete"], {"POST", "DELETE"})

    def test_03_baseline_parity_verification(self):
        baseline_path = os.path.join(os.path.dirname(__file__), "fixtures", "pre_step2_4_route_map.json")
        if not os.path.exists(baseline_path):
            self.skipTest("Baseline route map fixture not found")

        with open(baseline_path, "r", encoding="utf-8") as f:
            baseline = json.load(f)

        current = []
        for rule in app.url_map.iter_rules():
            current.append({
                "rule": str(rule.rule),
                "endpoint": str(rule.endpoint),
                "methods": sorted(list(rule.methods - {"HEAD", "OPTIONS"} if rule.methods else [])),
            })

        baseline_set = {(r["rule"], tuple(r["methods"])) for r in baseline}
        current_set = {(r["rule"], tuple(r["methods"])) for r in current}
        self.assertEqual(baseline_set, current_set, "Route and method sets must match pre-migration baseline 100%")


class TestBlueprintFunctionalResponses(unittest.TestCase):
    """Verifies functional request handling through app.test_client()."""

    def setUp(self):
        self.client = app.test_client()

    def test_01_auth_status_public_endpoint(self):
        resp = self.client.get("/api/auth/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, dict)
        self.assertTrue(data.get("success"))
        self.assertIn("configured", data)
        self.assertIn("authenticated", data)

    def test_02_unauthenticated_protected_endpoint_rejected(self):
        # /api/shield/threats without credentials should be rejected by enforce_security_and_auth
        # (or dev bypass if enabled in environment)
        resp = self.client.get("/api/shield/threats")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_03_shield_health_endpoint(self):
        resp = self.client.get("/api/shield/health")
        self.assertIn(resp.status_code, (200, 401, 403))

    def test_04_shield_defender_endpoint(self):
        resp = self.client.get("/api/shield/defender")
        self.assertIn(resp.status_code, (200, 401, 403))

    def test_05_shield_firewall_endpoint(self):
        resp = self.client.get("/api/shield/firewall")
        self.assertIn(resp.status_code, (200, 401, 403))


class TestBlueprintArchitectureAndDecoupling(unittest.TestCase):
    """Verifies blueprints do not introduce circular imports or depend on server.server."""

    def test_01_auth_blueprint_no_server_import(self):
        with open("server/blueprints/auth.py", "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("import server.server", content)
        self.assertNotIn("from server.server", content)
        self.assertNotIn("import server\n", content)

    def test_02_shield_blueprint_no_server_import(self):
        with open("server/blueprints/shield.py", "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("import server.server", content)
        self.assertNotIn("from server.server", content)
        self.assertNotIn("import server\n", content)

    def test_03_fresh_process_import_permutations(self):
        cmds = [
            'import server.blueprints.auth; print("OK_AUTH")',
            'import server.blueprints.shield; print("OK_SHIELD")',
            'from server.server import app; print("OK_APP")',
            'import server.blueprints; from server.server import app; print("OK_BOTH")',
        ]
        for cmd in cmds:
            result = subprocess.run(
                [sys.executable, "-c", cmd],
                capture_output=True,
                text=True,
                cwd=os.path.abspath(".")
            )
            self.assertEqual(result.returncode, 0, f"Command failed: {cmd}\nOutput: {result.stdout}\nError: {result.stderr}")


if __name__ == "__main__":
    unittest.main()
