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


class TestVaultSqlitePragmas(unittest.TestCase):
    """Focused MAINT-VAULT-01 tests for VaultService._get_db() timeout and PRAGMA hardening."""

    @classmethod
    def setUpClass(cls):
        cls._pre_baseline = capture_pre_test_baseline()
        cls._class_tmp = tempfile.TemporaryDirectory(prefix="nexus_vault_import_")
        cls._class_env = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": cls._class_tmp.name,
                "NEXUS_VAULT_DIR": str(Path(cls._class_tmp.name) / "vault_root"),
                "NEXUS_LOG_DIR": str(Path(cls._class_tmp.name) / "logs"),
            },
            clear=False,
        )
        cls._class_env.start()
        from core.vault_service import VaultService

        cls.VaultService = VaultService

    @classmethod
    def tearDownClass(cls):
        cls._class_env.stop()
        cls._class_tmp.cleanup()
        verify_post_test_integrity(cls._pre_baseline)

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_vault_pragma_")
        self.tmp_root = Path(self._tmp_dir.name)
        self.vault_root = self.tmp_root / "vault_root"
        self.log_dir = self.tmp_root / "logs"
        self.env_patcher = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(self.tmp_root),
                "NEXUS_VAULT_DIR": str(self.vault_root),
                "NEXUS_LOG_DIR": str(self.log_dir),
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()
        # Windows file-handle check: cleanup raises PermissionError if any SQLite handle leaked.
        self._tmp_dir.cleanup()

    def test_get_db_sets_busy_timeout_10000(self):
        svc = self.VaultService(data_dir=str(self.vault_root))
        conn = svc._get_db()
        try:
            busy_timeout = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
            self.assertEqual(busy_timeout, 10000)
        finally:
            conn.close()

    def test_get_db_enables_foreign_keys(self):
        svc = self.VaultService(data_dir=str(self.vault_root))
        conn = svc._get_db()
        try:
            fk_enabled = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
            self.assertEqual(fk_enabled, 1)
        finally:
            conn.close()

    def test_preserves_existing_journal_mode_default_and_wal(self):
        # 1. Fresh DB keeps default DELETE journal mode
        svc_default = self.VaultService(data_dir=str(self.vault_root))
        conn = svc_default._get_db()
        try:
            jm_default = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
            self.assertEqual(jm_default, "delete")
        finally:
            conn.close()

        # 2. Preconfigured WAL DB preserves WAL journal mode
        wal_root = self.tmp_root / "wal_vault_root"
        wal_root.mkdir(parents=True, exist_ok=True)
        wal_db = wal_root / "vault.db"
        pre_conn = sqlite3.connect(str(wal_db))
        try:
            pre_conn.execute("PRAGMA journal_mode = WAL;")
            pre_conn.commit()
        finally:
            pre_conn.close()

        svc_wal = self.VaultService(data_dir=str(wal_root))
        conn_wal = svc_wal._get_db()
        try:
            jm_wal = str(conn_wal.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
            self.assertEqual(jm_wal, "wal")
        finally:
            conn_wal.close()

    def test_connection_handles_close_cleanly_for_windows_cleanup(self):
        temp_sub = tempfile.TemporaryDirectory(prefix="nexus_vault_win_handle_")
        sub_root = Path(temp_sub.name)
        with mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(sub_root),
                "NEXUS_VAULT_DIR": str(sub_root / "vault_root"),
            },
            clear=False,
        ):
            svc = self.VaultService(data_dir=str(sub_root / "vault_root"))
            saved = svc.save_file(b"hello vault", "notes.txt", mime_type="text/plain")
            self.assertIsNotNone(svc.get_file(saved["id"]))
        # Must remove directory cleanly with zero lingering open SQLite handles on Windows.
        temp_sub.cleanup()
        self.assertFalse(sub_root.exists())

    def test_vault_initialization_and_isolated_crud(self):
        svc = self.VaultService(data_dir=str(self.vault_root))
        self.assertTrue(Path(svc.db_path).is_relative_to(self.tmp_root))

        saved = svc.save_file(b"%PDF-1.4\n%test\n", "report.pdf", mime_type="application/pdf", tags=["v11"])
        file_id = saved["id"]

        fetched = svc.get_file(file_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["original_name"], "report.pdf")

        listed = svc.list_files(category="pdf")
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], file_id)

        self.assertTrue(svc.delete_file(file_id))
        self.assertIsNone(svc.get_file(file_id))

    def test_deterministic_lock_wait_succeeds_before_10s_timeout(self):
        svc = self.VaultService(data_dir=str(self.vault_root))
        lock_acquired = threading.Event()
        writer_errors = []

        def hold_and_release_lock():
            w_conn = sqlite3.connect(svc.db_path, timeout=10.0, isolation_level=None)
            try:
                w_conn.execute("BEGIN IMMEDIATE;")
                lock_acquired.set()
                # Hold RESERVED lock briefly (0.15s << 10.0s busy_timeout) before committing
                threading.Event().wait(0.15)
                w_conn.execute("COMMIT;")
            except Exception as exc:
                writer_errors.append(exc)
                lock_acquired.set()
            finally:
                w_conn.close()

        writer = threading.Thread(target=hold_and_release_lock)
        writer.start()
        self.assertTrue(lock_acquired.wait(timeout=5.0))

        # Acquire VaultService connection and perform a write while writer holds/releases lock
        v_conn = svc._get_db()
        try:
            v_conn.execute(
                """
                INSERT INTO vault_files (
                    id, name, original_name, storage_filename, file_size,
                    mime_type, extension, category, uploaded_at, modified_at, summary, tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "doc-locktest", "lock.txt", "lock.txt", "doc-locktest.txt", 4,
                    "text/plain", "txt", "text", "2026-12-09 00:00:00", "2026-12-09 00:00:00", None, "[]"
                ),
            )
            v_conn.commit()
        finally:
            v_conn.close()

        writer.join(timeout=5.0)
        self.assertEqual(writer_errors, [])
        self.assertIsNotNone(svc.get_file("doc-locktest"))


if __name__ == "__main__":
    unittest.main()
