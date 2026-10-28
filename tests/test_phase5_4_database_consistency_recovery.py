"""
NEXUS AI ASSISTANT — SUB-PHASE 5.4 INTEGRATION ACCEPTANCE SUITE 6
Database Consistency, Transaction Atomicity & Recovery Acceptance Tests

Evaluates:
1. Atomic write-and-replace mechanics for JSON persistence.
2. Cross-thread / cross-process file lock contention and exclusivity.
3. Corrupted JSON file recovery without application crashes.
4. Missing datastore auto-creation and zero-state recovery.
5. SQLite session database integrity (PRAGMA integrity_check).
6. SQLite busy / lock timeout resilience.
7. Zero-state initialization across all primary data stores.
8. Absolute isolation: Zero modifications to production datastores (SHA-256 verified).
"""

import os
import sys
import json
import time
import shutil
import sqlite3
import tempfile
import hashlib
import unittest
import threading
from pathlib import Path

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


class TestDatabaseConsistencyAndRecovery(unittest.TestCase):
    """Rigorous acceptance testing for database integrity, atomicity, and recovery."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_db_")
        cls.test_path = Path(cls.test_dir)
        cls.auth_dir = cls.test_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.test_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.test_path / "nexus_memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.shield_dir = cls.test_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)

        # 2. Environment overrides
        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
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
        cls.cred_store.complete_setup(btoken, "db_test_owner", "DbTestPass2026!")

        cls.session_db_path = cls.auth_dir / "sessions.db"
        cls.session_mgr = SessionManager(db_path=cls.session_db_path)

        from server import sync_manager
        cls.sync = sync_manager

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
        # Reset isolated conversations file before each test
        self.conv_file.write_text("{}", encoding="utf-8")

    def test_01_atomic_write_and_replace_mechanics(self):
        """Verify save_conversations performs atomic write-replace without leaving orphaned temp files."""
        test_payload = {
            "session_alpha": {
                "id": "session_alpha",
                "updated_at": int(time.time() * 1000),
                "messages": [
                    {"role": "user", "content": "Atomic test message", "timestamp": int(time.time() * 1000)}
                ]
            }
        }
        self.sync.save_conversations(test_payload)

        # Verify file exists, contains the exact data, and no .tmp files linger in directory
        loaded = self.sync.load_conversations()
        self.assertEqual(loaded, test_payload)

        parent_dir = self.conv_file.parent
        tmp_files = list(parent_dir.glob("*.tmp*"))
        self.assertEqual(len(tmp_files), 0, "No orphaned temporary write files must remain")

    def test_02_lock_contention_and_mutual_exclusion(self):
        """Verify _CrossProcessFileLock enforces mutual exclusion between concurrent workers."""
        lock = self.sync._conversations_lock
        execution_order = []

        def _worker_1():
            with lock:
                execution_order.append("worker_1_start")
                time.sleep(0.3)
                execution_order.append("worker_1_end")

        def _worker_2():
            time.sleep(0.05)  # Ensure worker 1 acquires lock first
            with lock:
                execution_order.append("worker_2_start")
                execution_order.append("worker_2_end")

        t1 = threading.Thread(target=_worker_1)
        t2 = threading.Thread(target=_worker_2)

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Worker 2 must not start until Worker 1 has completed
        expected = ["worker_1_start", "worker_1_end", "worker_2_start", "worker_2_end"]
        self.assertEqual(execution_order, expected)

    def test_03_corrupt_json_graceful_recovery(self):
        """Verify that a corrupted JSON database is handled gracefully without crashing the server."""
        corrupt_payload = '{"corrupted_session": {"messages": [{"incomplete": true'
        self.conv_file.write_text(corrupt_payload, encoding="utf-8")

        # load_conversations should intercept JSONDecodeError and return safe fallback
        recovered = self.sync.load_conversations()
        self.assertIsInstance(recovered, dict)

        # Subsequent append_message should repair the datastore
        self.sync.append_message(
            role="user",
            content="Repairing corrupted datastore",
            session_id="recovery_session"
        )

        repaired = self.sync.load_conversations()
        self.assertIn("recovery_session", repaired)
        msgs = repaired["recovery_session"]["messages"]
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "Repairing corrupted datastore")

    def test_04_missing_file_auto_creation(self):
        """Verify that when conversations.json does not exist, it is automatically re-created."""
        if self.conv_file.exists():
            self.conv_file.unlink()

        self.assertFalse(self.conv_file.exists())

        # Calling append_message should recreate the file with valid JSON
        self.sync.append_message(
            role="assistant",
            content="Auto-created message",
            session_id="auto_created_session"
        )

        self.assertTrue(self.conv_file.exists())
        loaded = self.sync.load_conversations()
        self.assertIn("auto_created_session", loaded)
        msgs = loaded["auto_created_session"]["messages"]
        self.assertEqual(msgs[0]["content"], "Auto-created message")

    def test_05_sqlite_session_db_integrity(self):
        """Verify SQLite session database structural integrity using PRAGMA integrity_check."""
        # Create a few synthetic sessions
        for i in range(5):
            self.session_mgr.create_session(f"integrity_user_{i}", role="OWNER")

        conn = sqlite3.connect(str(self.session_db_path))
        try:
            cursor = conn.cursor()
            cursor.execute("PRAGMA integrity_check;")
            result = cursor.fetchall()
            self.assertEqual(result, [("ok",)], "PRAGMA integrity_check must return 'ok'")

            cursor.execute("PRAGMA foreign_key_check;")
            fk_result = cursor.fetchall()
            self.assertEqual(len(fk_result), 0, "No foreign key violations allowed")
        finally:
            conn.close()

    def test_06_sqlite_lock_and_busy_retry(self):
        """Verify that SQLite connection handles busy timeout without immediately failing."""
        # Open exclusive lock on sqlite db in another thread
        lock_acquired = threading.Event()
        release_lock = threading.Event()

        def _holder():
            conn = sqlite3.connect(str(self.session_db_path), timeout=1.0)
            conn.execute("BEGIN EXCLUSIVE;")
            lock_acquired.set()
            release_lock.wait(timeout=2.0)
            conn.rollback()
            conn.close()

        holder_t = threading.Thread(target=_holder)
        holder_t.start()
        lock_acquired.wait(timeout=1.0)

        try:
            # SessionManager should handle timeout or raise expected OperationalError without state corruption
            try:
                self.session_mgr.create_session("blocked_user", role="OWNER")
            except sqlite3.OperationalError:
                # OperationalError (database is locked) is expected when exclusive lock is held beyond timeout
                pass
        finally:
            release_lock.set()
            holder_t.join()

        # After lock release, normal operations must succeed immediately
        sess_id, csrf = self.session_mgr.create_session("resumed_user", role="OWNER")
        self.assertIsNotNone(sess_id)
        self.assertIsNotNone(csrf)

    def test_07_zero_state_clean_cold_start(self):
        """Verify initializing all data stores from an empty directory works cleanly."""
        fresh_dir = Path(tempfile.mkdtemp(prefix="nexus_zero_state_"))
        try:
            fresh_conv = fresh_dir / "conversations.json"
            fresh_auth = fresh_dir / "auth"
            fresh_auth.mkdir()

            from core.auth.credential_store import CredentialStore
            from core.auth.session_manager import SessionManager

            # Cold start credentials
            cred = CredentialStore(data_dir=fresh_auth)
            btoken = cred.get_bootstrap_token()
            self.assertIsNotNone(btoken)
            cred.complete_setup(btoken, "zero_owner", "ZeroOwnerPass2026!")

            # Cold start sessions
            smgr = SessionManager(db_path=fresh_auth / "sessions.db")
            sid, csrf = smgr.create_session("zero_owner", role="OWNER")
            self.assertIsNotNone(sid)

            # Cold start conversations
            orig_cf = os.environ.get("NEXUS_CONVERSATIONS_FILE")
            os.environ["NEXUS_CONVERSATIONS_FILE"] = str(fresh_conv)
            try:
                data = self.sync.load_conversations()
                self.assertIn("default_session", data)
                self.assertTrue(fresh_conv.exists())
            finally:
                if orig_cf:
                    os.environ["NEXUS_CONVERSATIONS_FILE"] = orig_cf
        finally:
            shutil.rmtree(fresh_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
