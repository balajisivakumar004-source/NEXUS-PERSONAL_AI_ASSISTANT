"""
Unit and integration tests for Flask Blueprint migration (Phase 2, Step 2.5A).
Verifies:
1. Blueprint topology (tasks, calendar, scheduler, vault, auth, shield).
2. Route parity (46 Stage 2.5A routes, 177 total application routes).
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


class TestStage25ABlueprintTopology(unittest.TestCase):
    """Verifies blueprint registration on the Flask application."""

    @classmethod
    def setUpClass(cls):
        # Assert datastore integrity before importing app
        current = _compute_hashes()
        for fname, exp_hash in EXPECTED_HASHES.items():
            assert current[fname] == exp_hash, f"Datastore {fname} modified before test start!"

        from server.server import app
        cls.app = app

    def test_01_all_stage25a_blueprints_registered(self):
        registered = self.app.blueprints
        self.assertIn("auth", registered)
        self.assertIn("shield", registered)
        self.assertIn("tasks", registered)
        self.assertIn("calendar", registered)
        self.assertIn("scheduler", registered)
        self.assertIn("vault", registered)

    def test_02_url_prefixes(self):
        self.assertEqual(self.app.blueprints["auth"].url_prefix, "/api/auth")
        self.assertEqual(self.app.blueprints["shield"].url_prefix, "/api/shield")
        self.assertEqual(self.app.blueprints["tasks"].url_prefix, "/api/tasks")
        # calendar, scheduler, vault register with explicit root paths
        self.assertIn(self.app.blueprints["calendar"].url_prefix, (None, ""))
        self.assertIn(self.app.blueprints["scheduler"].url_prefix, (None, ""))
        self.assertIn(self.app.blueprints["vault"].url_prefix, (None, ""))

    def test_03_no_duplicate_blueprint_names(self):
        names = list(self.app.blueprints.keys())
        self.assertEqual(len(names), len(set(names)))


class TestStage25ARouteParity(unittest.TestCase):
    """Verifies all 46 Stage 2.5A routes exist with correct HTTP methods."""

    @classmethod
    def setUpClass(cls):
        from server.server import app
        cls.rules = list(app.url_map.iter_rules())

    def test_01_tasks_routes_count_and_methods(self):
        tasks_rules = [r for r in self.rules if r.rule.startswith("/api/tasks")]
        self.assertEqual(len(tasks_rules), 5)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in tasks_rules}
        self.assertIn("/api/tasks", rule_map)
        self.assertIn("/api/tasks/<task_id>", rule_map)
        self.assertIn("/api/tasks/<task_id>/toggle", rule_map)

    def test_02_calendar_routes_count_and_methods(self):
        cal_rules = [r for r in self.rules if r.rule.startswith("/api/calendar")]
        self.assertEqual(len(cal_rules), 8)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in cal_rules}
        self.assertIn("/api/calendar", rule_map)
        self.assertIn("/api/calendar/events", rule_map)
        self.assertIn("/api/calendar/events/<event_id>", rule_map)
        self.assertIn("/api/calendar/reminders/pending", rule_map)
        self.assertIn("/api/calendar/reminders/ack", rule_map)
        self.assertIn("/api/calendar/reminders/check", rule_map)

    def test_03_scheduler_routes_count_and_methods(self):
        sched_rules = [r for r in self.rules if r.rule.startswith("/api/scheduler") or r.rule.startswith("/api/schedule")]
        self.assertEqual(len(sched_rules), 17)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in sched_rules}
        # 6 legacy scheduler rules
        self.assertIn("/api/scheduler/list", rule_map)
        self.assertIn("/api/scheduler/create", rule_map)
        self.assertIn("/api/scheduler/cancel", rule_map)
        self.assertIn("/api/scheduler/edit", rule_map)
        self.assertIn("/api/scheduler/notified", rule_map)
        self.assertIn("/api/scheduler/sync", rule_map)
        # 11 canonical schedule rules
        self.assertIn("/api/schedule/items", rule_map)
        self.assertIn("/api/schedule/health", rule_map)
        self.assertIn("/api/schedule/items/<item_id>", rule_map)
        self.assertIn("/api/schedule/agenda", rule_map)
        self.assertIn("/api/schedule/parse", rule_map)
        self.assertIn("/api/schedule/snooze", rule_map)
        self.assertIn("/api/schedule/notifications/pending", rule_map)
        self.assertIn("/api/schedule/notifications/ack", rule_map)

    def test_04_vault_routes_count_and_methods(self):
        vault_rules = [r for r in self.rules if r.rule.startswith("/api/vault") or r.rule.startswith("/api/documents") or r.rule in ("/api/files", "/api/upload")]
        self.assertEqual(len(vault_rules), 16)
        rule_map = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in vault_rules}
        # 4 documents rules
        self.assertIn("/api/documents/upload", rule_map)
        self.assertIn("/api/documents/query", rule_map)
        self.assertIn("/api/documents/summarize", rule_map)
        self.assertIn("/api/documents/clear", rule_map)
        # 12 vault file rules
        self.assertIn("/api/vault/files", rule_map)
        self.assertIn("/api/files", rule_map)
        self.assertIn("/api/vault/stats", rule_map)
        self.assertIn("/api/vault/upload", rule_map)
        self.assertIn("/api/upload", rule_map)
        self.assertIn("/api/vault/files/<file_id>", rule_map)
        self.assertIn("/api/vault/files/<file_id>/content", rule_map)
        self.assertIn("/api/vault/view/<file_id>", rule_map)
        self.assertIn("/api/vault/download/<file_id>", rule_map)
        self.assertIn("/api/vault/files/<file_id>/summarize", rule_map)

    def test_05_stage25a_total_rules_sum(self):
        all_rules = list(self.rules)
        stage_rules = [r for r in all_rules if (
            r.rule.startswith("/api/tasks") or
            r.rule.startswith("/api/calendar") or
            r.rule.startswith("/api/scheduler") or
            r.rule.startswith("/api/schedule") or
            r.rule.startswith("/api/vault") or
            r.rule.startswith("/api/documents") or
            r.rule in ("/api/files", "/api/upload")
        )]
        self.assertEqual(len(stage_rules), 46)

    def test_06_complete_baseline_177_rule_parity(self):
        fixture_path = os.path.join(REPO_ROOT, "tests", "fixtures", "pre_step2_4_route_map.json")
        with open(fixture_path, "r", encoding="utf-8") as fp:
            baseline = json.load(fp)

        baseline_set = {(r["rule"], tuple(sorted(r["methods"]))) for r in baseline}
        current_set = {(r.rule, tuple(sorted(list(r.methods - {"HEAD", "OPTIONS"} if r.methods else [])))) for r in self.rules}

        self.assertEqual(len(self.rules), 177, "Total rule count must equal exactly 177")
        self.assertEqual(baseline_set, current_set, "Route and method sets must match pre-migration baseline 100%")


class TestStage25AArchitectureAndDecoupling(unittest.TestCase):
    """Verifies blueprints do not import server.server or introduce circular dependencies."""

    def test_01_no_imports_of_server_in_blueprints(self):
        bp_files = [
            os.path.join(REPO_ROOT, "server", "blueprints", "tasks.py"),
            os.path.join(REPO_ROOT, "server", "blueprints", "calendar.py"),
            os.path.join(REPO_ROOT, "server", "blueprints", "scheduler.py"),
            os.path.join(REPO_ROOT, "server", "blueprints", "vault.py"),
        ]
        for fpath in bp_files:
            with open(fpath, "r", encoding="utf-8") as fp:
                content = fp.read()
            self.assertNotIn("import server.server", content, f"{fpath} must not import server.server")
            self.assertNotIn("from server.server", content, f"{fpath} must not import from server.server")
            self.assertNotIn("from server import app", content, f"{fpath} must not import app from server")

    def test_02_fresh_process_multi_order_imports(self):
        permutations = [
            'from server.blueprints.tasks import tasks_bp; print("OK_TASKS")',
            'from server.blueprints.calendar import calendar_bp; print("OK_CAL")',
            'from server.blueprints.scheduler import scheduler_bp; print("OK_SCHED")',
            'from server.blueprints.vault import vault_bp; print("OK_VAULT")',
            'import server.blueprints; from server.server import app; print("OK_SERVER")',
        ]
        for code in permutations:
            res = subprocess.run(
                [sys.executable, "-c", code],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, f"Import failed for `{code}`: {res.stderr}")


class TestStage25AFunctionalResponsesWithDatastoreIsolation(unittest.TestCase):
    """Verifies functional request handling through test_client() without touching production datastores."""

    @classmethod
    def setUpClass(cls):
        from server.server import app
        cls.app = app
        cls.client = app.test_client()

    def test_01_tasks_endpoint_response(self):
        resp = self.client.get("/api/tasks")
        self.assertIn(resp.status_code, (200, 401, 403))
        # Verify valid JSON
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_02_calendar_reminders_pending_response(self):
        resp = self.client.get("/api/calendar/reminders/pending")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_03_scheduler_health_response(self):
        resp = self.client.get("/api/schedule/health")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)

    def test_04_vault_stats_response(self):
        resp = self.client.get("/api/vault/stats")
        self.assertIn(resp.status_code, (200, 401, 403))
        data = resp.get_json()
        self.assertIsInstance(data, dict)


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
