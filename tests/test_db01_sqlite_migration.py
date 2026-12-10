import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.datastore_guard import capture_pre_test_baseline, verify_post_test_integrity


class TestDB01SqliteMigration(unittest.TestCase):
    """Focused isolated tests for SPEC-V11-DB-01 and ScheduleDatabase future-version guard."""

    @classmethod
    def setUpClass(cls):
        cls._pre_baseline = capture_pre_test_baseline()
        cls._class_tmp = tempfile.TemporaryDirectory(prefix="nexus_db01_import_")
        cls._class_env = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": cls._class_tmp.name,
                "NEXUS_AUTH_DIR": str(Path(cls._class_tmp.name) / "auth"),
                "NEXUS_LOG_DIR": str(Path(cls._class_tmp.name) / "logs"),
            },
            clear=False,
        )
        cls._class_env.start()

        from core.auth.session_manager import SessionManager
        from core.config.sqlite_migrator import (
            MigrationError,
            SESSIONS_SPEC,
            StoreMigrationSpec,
            compute_logical_db_digest,
            migrate_sqlite_store,
        )
        from core.schedule.db import ScheduleDatabase
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.event_store import ShieldEventStore
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.trusted_devices import TrustedDeviceManager
        from scripts.secure_data_backup import create_pre_migration_snapshot

        globals().update(
            {
                "SessionManager": SessionManager,
                "MigrationError": MigrationError,
                "SESSIONS_SPEC": SESSIONS_SPEC,
                "StoreMigrationSpec": StoreMigrationSpec,
                "compute_logical_db_digest": compute_logical_db_digest,
                "migrate_sqlite_store": migrate_sqlite_store,
                "ScheduleDatabase": ScheduleDatabase,
                "ShieldActionStore": ShieldActionStore,
                "ShieldEventStore": ShieldEventStore,
                "ThreatStore": ThreatStore,
                "TrustedDeviceManager": TrustedDeviceManager,
                "create_pre_migration_snapshot": create_pre_migration_snapshot,
            }
        )

    @classmethod
    def tearDownClass(cls):
        cls._class_env.stop()
        cls._class_tmp.cleanup()
        verify_post_test_integrity(cls._pre_baseline)

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_db01_test_")
        self.tmp_root = Path(self._tmp_dir.name)
        self.env_patcher = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(self.tmp_root),
                "NEXUS_AUTH_DIR": str(self.tmp_root / "auth"),
                "NEXUS_LOG_DIR": str(self.tmp_root / "logs"),
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()
        # Windows file-handle check: cleanup() raises PermissionError if any SQLite handle leaked.
        self._tmp_dir.cleanup()

    def _get_user_version(self, db_path: Path) -> int:
        conn = sqlite3.connect(str(db_path))
        try:
            return int(conn.execute("PRAGMA user_version;").fetchone()[0])
        finally:
            conn.close()

    def test_fresh_initialization_all_five_user_version_stores(self):
        s_db = self.tmp_root / "auth" / "sessions.db"
        e_db = self.tmp_root / "shield_events.db"
        a_db = self.tmp_root / "shield" / "shield_actions.db"
        t_db = self.tmp_root / "shield_threats.db"
        d_db = self.tmp_root / "nexus_shield.db"

        SessionManager(db_path=s_db)
        ShieldEventStore(db_path=e_db)
        ShieldActionStore(db_path=a_db)
        ThreatStore(db_path=t_db)
        TrustedDeviceManager(db_path=str(d_db))

        for p in (s_db, e_db, a_db, t_db, d_db):
            self.assertTrue(p.exists(), f"Missing {p}")
            self.assertEqual(self._get_user_version(p), 1, f"Expected user_version=1 for {p}")

    def test_legacy_v0_migration_with_missing_alter_columns_preserves_data(self):
        a_db = self.tmp_root / "shield" / "shield_actions.db"
        a_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(a_db))
        try:
            conn.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE policies (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
                    trigger_type TEXT NOT NULL, minimum_level TEXT NOT NULL, minimum_confidence TEXT NOT NULL,
                    required_signals TEXT NOT NULL, allowed_action TEXT NOT NULL, approval_mode TEXT NOT NULL,
                    cooldown_seconds INTEGER NOT NULL DEFAULT 300, max_actions_per_hour INTEGER NOT NULL DEFAULT 6,
                    created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE action_requests (
                    id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL, policy_id TEXT,
                    action_type TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT,
                    requested_at_utc TEXT NOT NULL, status TEXT NOT NULL, requires_approval INTEGER NOT NULL DEFAULT 1,
                    approved_at_utc TEXT, executed_at_utc TEXT, expires_at_utc TEXT,
                    action_key TEXT UNIQUE, target_hash TEXT, target_path TEXT,
                    result TEXT NOT NULL DEFAULT '{}', evidence TEXT NOT NULL DEFAULT '{}', error TEXT
                );
                CREATE TABLE action_audit_log (
                    id TEXT PRIMARY KEY, action_id TEXT NOT NULL, timestamp_utc TEXT NOT NULL,
                    actor TEXT NOT NULL, action_type TEXT NOT NULL, target_fingerprint TEXT NOT NULL,
                    policy_id TEXT, approval_mode TEXT NOT NULL, status TEXT NOT NULL, provider TEXT NOT NULL,
                    duration_ms REAL NOT NULL DEFAULT 0.0, result TEXT NOT NULL DEFAULT '{}', error TEXT
                );
                CREATE TABLE approval_challenges (
                    challenge_id TEXT PRIMARY KEY, action_id TEXT NOT NULL, token_hash TEXT NOT NULL,
                    action_type TEXT NOT NULL, target_id TEXT, policy_id TEXT, evidence_hash TEXT NOT NULL,
                    session_id TEXT NOT NULL, owner_username TEXT NOT NULL, created_at_utc TEXT NOT NULL,
                    expires_at_utc TEXT NOT NULL, consumed_at_utc TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(action_id) REFERENCES action_requests(id)
                );
                CREATE TABLE trusted_items (
                    id TEXT PRIMARY KEY, item_type TEXT NOT NULL, identifier TEXT NOT NULL,
                    scope TEXT NOT NULL, label TEXT NOT NULL, created_at_utc TEXT NOT NULL,
                    expires_at_utc TEXT, metadata TEXT NOT NULL DEFAULT '{}'
                );
                INSERT INTO action_requests (id, assessment_id, action_type, target_type, requested_at_utc, status)
                VALUES ('act-legacy-1', 'assess-1', 'SCAN', 'FILE', '2026-01-01T00:00:00Z', 'PENDING');
                """
            )
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(self._get_user_version(a_db), 0)
        ShieldActionStore(db_path=a_db)
        self.assertEqual(self._get_user_version(a_db), 1)

        conn = sqlite3.connect(str(a_db))
        try:
            jm = conn.execute("PRAGMA journal_mode;").fetchone()[0].lower()
            self.assertEqual(jm, "wal")
            cols = {r[1] for r in conn.execute("PRAGMA table_info(action_requests);").fetchall()}
            self.assertIn("challenge_id", cols)
            self.assertIn("action_mode", cols)
            self.assertIn("evidence_hash", cols)
            row = conn.execute("SELECT id, action_mode FROM action_requests WHERE id='act-legacy-1';").fetchone()
            self.assertEqual(row, ("act-legacy-1", "dry_run"))
        finally:
            conn.close()

        # Verify pre-migration snapshot was confined inside tmp_root/backups
        backups = list((self.tmp_root / "backups").glob("pre_migration_*/backup_manifest.json"))
        self.assertGreaterEqual(len(backups), 1)
        manifest = json.loads(backups[0].read_text(encoding="utf-8"))
        self.assertIn("shield_actions.db", manifest["files"])

    def test_v1_to_v2_headless_consent_and_future_version_rejection(self):
        s_db = self.tmp_root / "auth" / "sessions.db"
        SessionManager(db_path=s_db)

        v2_spec = StoreMigrationSpec(
            store_name=SESSIONS_SPEC.store_name,
            target_version=2,
            tables=SESSIONS_SPEC.tables,
            fresh_ddl=SESSIONS_SPEC.fresh_ddl,
            upgrade_steps={2: ("ALTER TABLE sessions ADD COLUMN note TEXT DEFAULT '';",)},
        )

        # Headless without NEXUS_AUTO_MIGRATE_DB=1 must fail closed
        with self.assertRaises(MigrationError):
            migrate_sqlite_store(s_db, v2_spec)
        self.assertEqual(self._get_user_version(s_db), 1)

        # Headless with NEXUS_AUTO_MIGRATE_DB=1 succeeds
        with mock.patch.dict(os.environ, {"NEXUS_AUTO_MIGRATE_DB": "1"}, clear=False):
            new_v = migrate_sqlite_store(s_db, v2_spec)
        self.assertEqual(new_v, 2)
        self.assertEqual(self._get_user_version(s_db), 2)

        # Future version (v2 DB opened with v1 spec) fails closed even with NEXUS_AUTO_MIGRATE_DB=1
        with mock.patch.dict(os.environ, {"NEXUS_AUTO_MIGRATE_DB": "1"}, clear=False):
            with self.assertRaises(MigrationError):
                migrate_sqlite_store(s_db, SESSIONS_SPEC)

    def test_malformed_schema_fails_closed(self):
        bad_db = self.tmp_root / "auth" / "bad_sessions.db"
        bad_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(bad_db))
        try:
            conn.execute("CREATE TABLE sessions (session_hash TEXT PRIMARY KEY, wrong_col TEXT);")
            conn.commit()
        finally:
            conn.close()

        with self.assertRaises(MigrationError):
            migrate_sqlite_store(bad_db, SESSIONS_SPEC)
        self.assertEqual(self._get_user_version(bad_db), 0)

    def test_logical_digest_storage_classes_sequence_and_stat1(self):
        db1 = self.tmp_root / "d1.db"
        db2 = self.tmp_root / "d2.db"
        for p, val_sql in ((db1, "1"), (db2, "1.0")):
            c = sqlite3.connect(str(p))
            try:
                c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v BLOB);")
                c.execute(f"INSERT INTO t (v) VALUES ({val_sql});")
                c.commit()
            finally:
                c.close()

        c1 = sqlite3.connect(str(db1))
        c2 = sqlite3.connect(str(db2))
        try:
            d1 = compute_logical_db_digest(c1)
            d2 = compute_logical_db_digest(c2)
            self.assertNotEqual(d1, d2)

            # ANALYZE populates sqlite_stat1; logical digest must remain unchanged
            c1.execute("ANALYZE;")
            c1.commit()
            self.assertEqual(compute_logical_db_digest(c1), d1)
        finally:
            c1.close()
            c2.close()

    def test_digest_mismatch_retries_and_rollback_on_injected_failure(self):
        s_db = self.tmp_root / "auth" / "sessions.db"
        SessionManager(db_path=s_db)

        v2_fail_spec = StoreMigrationSpec(
            store_name=SESSIONS_SPEC.store_name,
            target_version=2,
            tables=SESSIONS_SPEC.tables,
            fresh_ddl=SESSIONS_SPEC.fresh_ddl,
            upgrade_steps={2: ("INVALID SQL SYNTAX THAT MUST ROLLBACK;",)},
        )
        with mock.patch.dict(os.environ, {"NEXUS_AUTO_MIGRATE_DB": "1"}, clear=False):
            with self.assertRaises(MigrationError):
                migrate_sqlite_store(s_db, v2_fail_spec)
        self.assertEqual(self._get_user_version(s_db), 1)

        # Simulate persistent snapshot-to-live digest mismatch -> fail closed after retries
        with mock.patch.dict(os.environ, {"NEXUS_AUTO_MIGRATE_DB": "1"}, clear=False), mock.patch(
            "core.config.sqlite_migrator.compute_logical_db_digest",
            side_effect=["SNAP1", "LIVE1", "SNAP2", "LIVE2"],
        ):
            v2_ok_spec = StoreMigrationSpec(
                store_name=SESSIONS_SPEC.store_name,
                target_version=2,
                tables=SESSIONS_SPEC.tables,
                fresh_ddl=SESSIONS_SPEC.fresh_ddl,
                upgrade_steps={2: ("ALTER TABLE sessions ADD COLUMN note TEXT DEFAULT '';",)},
            )
            with self.assertRaises(MigrationError):
                migrate_sqlite_store(s_db, v2_ok_spec, max_retries=1)
        self.assertEqual(self._get_user_version(s_db), 1)

    def test_concurrent_migration_attempts_and_snapshot_api(self):
        s_db = self.tmp_root / "auth" / "concurrent_sessions.db"
        errors = []
        barrier = threading.Barrier(4)

        def worker():
            try:
                barrier.wait(timeout=5.0)
                SessionManager(db_path=s_db)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)

        self.assertEqual(errors, [])
        self.assertEqual(self._get_user_version(s_db), 1)

        snap = create_pre_migration_snapshot([s_db], snapshot_dir=self.tmp_root / "backups" / "explicit_snap")
        self.assertIn("concurrent_sessions.db", snap["files"])
        self.assertTrue(Path(snap["manifest_path"]).exists())

    def test_schedule_db_custom_schema_version_and_future_rejection(self):
        sched_db = self.tmp_root / "schedule.db"
        ScheduleDatabase(db_path=str(sched_db))

        # Must preserve custom schema_version=1 and NOT advance PRAGMA user_version
        conn = sqlite3.connect(str(sched_db))
        try:
            self.assertEqual(int(conn.execute("PRAGMA user_version;").fetchone()[0]), 0)
            max_v = int(conn.execute("SELECT MAX(version) FROM schema_version;").fetchone()[0])
            self.assertEqual(max_v, 1)
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (99, '2026-12-09T00:00:00Z');")
            conn.commit()
        finally:
            conn.close()

        with self.assertRaises(RuntimeError):
            ScheduleDatabase(db_path=str(sched_db))


if __name__ == "__main__":
    unittest.main()
