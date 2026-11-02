import os
import sys
import json
import time
import unittest
import threading
import tempfile
import sqlite3
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

import sync_manager
import server
from core.ultron_core import UltronCore
from ai.conversation_memory import conversation_memory, ConversationMemory
from core.memory.memory_manager import memory_manager, MemoryManager
from core.logger.logger import Logger
from core.auth import session_manager, credential_store
from task_router.device_router import DeviceRouter
from core.intent.intent_recognizer import IntentRecognizer


class TestPrivacyAndSecureStorage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        from pathlib import Path
        from core.auth.decorators import reset_auth_singletons

        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_privacy_sec_")
        cls.auth_dir = os.path.join(cls.temp_dir, "auth")
        cls.conv_file = os.path.join(cls.temp_dir, "conversations.json")
        with open(cls.conv_file, "w", encoding="utf-8") as f:
            f.write("{}")
        os.makedirs(cls.auth_dir, exist_ok=True)

        cls.mem_file = os.path.join(cls.temp_dir, "nexus_memory.json")
        with open(cls.mem_file, "w", encoding="utf-8") as f:
            f.write("{}")

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = cls.auth_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = cls.conv_file
        os.environ["NEXUS_MEMORY_FILE"] = cls.mem_file

        from core.memory.memory_manager import memory_manager
        cls._orig_mem_path = memory_manager.storage_path
        memory_manager.storage_path = cls.mem_file
        memory_manager._load_storage()

        reset_auth_singletons(Path(cls.auth_dir))

        cls.app = server.app.test_client()
        cls.test_session_id = f"test_privacy_session_{int(time.time() * 1000)}"
        cls.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        cls.auth_headers = {
            "Authorization": f"Bearer {cls.auth_token}",
            "Content-Type": "application/json"
        }

    @classmethod
    def tearDownClass(cls):
        import shutil
        from core.auth.decorators import reset_auth_singletons

        if hasattr(cls, 'auth_token') and cls.auth_token:
            session_manager.revoke_session(cls.auth_token)
        sync_manager.delete_session(cls.test_session_id)
        reset_auth_singletons(None)
        if hasattr(cls, '_orig_mem_path'):
            from core.memory.memory_manager import memory_manager
            memory_manager.storage_path = cls._orig_mem_path
            memory_manager._load_storage()
        os.environ.pop("NEXUS_TEST_MODE", None)
        os.environ.pop("NEXUS_AUTH_DIR", None)
        os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        os.environ.pop("NEXUS_MEMORY_FILE", None)
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    # =========================================================================
    # 1. STORAGE SECURITY TESTS
    # =========================================================================
    def test_01_private_storage_not_publicly_accessible(self):
        """1. Verify that private runtime data files cannot be served via static file routes."""
        forbidden_urls = [
            "/data/conversations.json",
            "/data/nexus_memory.json",
            "/data/documents/index.json",
            "/data/schedule.db",
            "/data/shield_events.db",
            "/data/vault.db",
            "/server/server.py",
            "/core/auth/credential_store.py",
            "/.env",
            "/data/auth/sessions.db"
        ]
        for url in forbidden_urls:
            resp = self.app.get(url)
            self.assertEqual(
                resp.status_code, 403,
                f"Expected 403 Forbidden for '{url}', but received {resp.status_code}"
            )

    def test_02_path_traversal_strictly_blocked(self):
        """2. Verify path traversal attempts are blocked."""
        traversal_urls = [
            "/..%2f.env",
            "/static/../.env",
            "/ui/../data/conversations.json",
            "/../server/server.py"
        ]
        for url in traversal_urls:
            resp = self.app.get(url)
            self.assertIn(
                resp.status_code, [400, 403, 404],
                f"Path traversal '{url}' should be blocked, got {resp.status_code}"
            )

    def test_03_sqlite_data_integrity_preserved(self):
        """3. Verify existing SQLite databases can be opened and queried without corruption."""
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        db_paths = [
            os.path.join(project_root, "data/schedule.db"),
            os.path.join(project_root, "data/shield_actions.db"),
            os.path.join(project_root, "data/shield_events.db"),
            os.path.join(project_root, "data/shield_threats.db"),
            os.path.join(project_root, "data/vault.db"),
            os.path.join(project_root, "data/auth/sessions.db")
        ]
        for db in db_paths:
            if os.path.exists(db):
                conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                cur = conn.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
                tables = cur.fetchall()
                self.assertGreater(len(tables), 0, f"No tables found in {db}")
                for (tbl,) in tables:
                    cur.execute(f"SELECT COUNT(*) FROM [{tbl}]")
                    count = cur.fetchone()[0]
                    self.assertGreaterEqual(count, 0)
                conn.close()

    def test_04_public_frontend_assets_accessible(self):
        """4. Verify legitimate public UI assets continue to serve with 200 OK."""
        resp = self.app.get("/ultron_hud.html")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"<!DOCTYPE html>", resp.data)

    # =========================================================================
    # 2. MEMORY & CONVERSATION PRIVACY TESTS
    # =========================================================================
    def test_05_session_memory_isolation(self):
        """5. Verify Session A cannot access or leak messages to Session B."""
        session_a = f"sess_iso_a_{int(time.time() * 1000)}"
        session_b = f"sess_iso_b_{int(time.time() * 1000)}"

        mem = ConversationMemory()
        mem.add_message("user", "Hello from Alice in Session A", session_id=session_a)
        mem.add_message("user", "Hello from Bob in Session B", session_id=session_b)

        hist_a = mem.get_history(session_id=session_a)
        hist_b = mem.get_history(session_id=session_b)

        self.assertEqual(len(hist_a), 1)
        self.assertEqual(hist_a[0]["content"], "Hello from Alice in Session A")
        self.assertEqual(len(hist_b), 1)
        self.assertEqual(hist_b[0]["content"], "Hello from Bob in Session B")
        self.assertNotIn("Bob", hist_a[0]["content"])
        self.assertNotIn("Alice", hist_b[0]["content"])

    def test_06_concurrent_request_memory_isolation(self):
        """6. Verify concurrent threads writing and reading different sessions do not cross-pollute."""
        mem = ConversationMemory()
        errors = []

        def worker(session_id, unique_secret):
            try:
                mem.set_session(session_id)
                for i in range(5):
                    mem.add_message("user", f"Secret-{unique_secret}-{i}", session_id=session_id)
                    time.sleep(0.005)
                h = mem.get_history(session_id=session_id)
                for item in h:
                    if unique_secret not in item["content"]:
                        errors.append(f"Crossover! Found {item['content']} in session {session_id}")
            except Exception as e:
                errors.append(str(e))

        threads = []
        for idx in range(6):
            t = threading.Thread(target=worker, args=(f"thread_sess_{idx}", f"SECRET_{idx}"))
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Concurrent memory isolation failures: {errors}")

    def test_07_sensitive_memory_rejection(self):
        """7. Verify MemoryManager strictly rejects credentials, API keys, and passwords."""
        test_session = f"test_sens_{int(time.time() * 1000)}"
        sensitive_samples = [
            "tvly-1234567890abcdef1234567890abcdef",
            "sk-1234567890abcdef1234567890abcdef",
            "AIzaSyD-1234567890abcdefghijklmnopqrstuv",
            "gsk_1234567890abcdef1234567890abcdef12345678",
            "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
            "my password is SuperSecretMasterPassword123!",
            "password: 'unhashed_production_secret'"
        ]
        for s in sensitive_samples:
            self.assertTrue(MemoryManager.is_sensitive(s), f"Failed to detect sensitive text: {s}")
            stored = memory_manager.store_memory(session_id=test_session, key="test_secret", content=s)
            self.assertIsNone(stored, f"Sensitive text was unexpectedly stored: {s}")

    def test_08_explicit_memory_persistence_and_recall(self):
        """8. Verify explicit user preference persistence and recall."""
        test_session = f"test_recall_{int(time.time() * 1000)}"
        router = DeviceRouter()

        # Store preference
        remember_intent = {
            "intent": "memory_operation",
            "target": "remember",
            "parameters": {"statement": "I prefer dark mode.", "session_id": test_session}
        }
        res_store = router.execute_action("I prefer dark mode.", intent_obj=remember_intent)
        self.assertEqual(res_store.get("status"), "success")
        self.assertIn("dark mode", res_store.get("reply", ""))

        # Recall preference
        recall_intent = {
            "intent": "memory_operation",
            "target": "recall",
            "parameters": {"statement": "what do you remember about me?", "session_id": test_session}
        }
        res_recall = router.execute_action("what do you remember about me?", intent_obj=recall_intent)
        self.assertEqual(res_recall.get("status"), "success")
        self.assertIn("dark mode", res_recall.get("reply", ""))

        # Safe forget preference
        forget_intent = {
            "intent": "memory_operation",
            "target": "forget",
            "parameters": {"statement": "preference", "session_id": test_session}
        }
        res_forget = router.execute_action("forget preference", intent_obj=forget_intent)
        self.assertEqual(res_forget.get("status"), "success")

        # Clean up
        memory_manager.clear_session_memories(test_session)

    # =========================================================================
    # 3. LOGGING REDACTION TESTS
    # =========================================================================
    def test_09_logger_redaction_comprehensive(self):
        """9. Verify Logger.sanitize strips API keys, tokens, session IDs, passwords, and JWTs."""
        sample_log = (
            "User authenticated with Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-ID "
            "using API key tvly-test1234567890abcdef12345678 and nvapi-99887766554433221100. "
            "Session ID is sess_1234567890abcdef12345678 and password='MySecretPassword123'."
        )
        sanitized = Logger.sanitize(sample_log)
        self.assertNotIn("tvly-test", sanitized)
        self.assertNotIn("nvapi-9988", sanitized)
        self.assertNotIn("MySecretPassword123", sanitized)
        self.assertNotIn("sess_1234567890abcdef12345678", sanitized)
        self.assertIn("[REDACTED_API_KEY]", sanitized)
        self.assertIn("[REDACTED_TOKEN]", sanitized)
        self.assertIn("[REDACTED_SESSION_ID]", sanitized)

        # Dictionary sanitization
        dict_log = {
            "user": "admin",
            "password": "ClearTextPassword!",
            "api_key": "AIzaSyD-1234567890abcdefghijklmnopqrstuv",
            "session_id": "sess_abcdef1234567890abcdef",
            "metadata": {"safe_field": 42}
        }
        san_dict = Logger.sanitize(dict_log)
        self.assertEqual(san_dict["password"], "[REDACTED]")
        self.assertEqual(san_dict["api_key"], "[REDACTED]")
        self.assertEqual(san_dict["session_id"], "[REDACTED]")
        self.assertEqual(san_dict["metadata"]["safe_field"], 42)

    # =========================================================================
    # 4. BACKUP & ARCHIVE EXCLUSION TESTS
    # =========================================================================
    def test_10_distribution_zips_exclude_runtime_and_private_data(self):
        """10. Verify project export tools strictly exclude data/, .env, *.db, and credentials."""
        import scripts.build_standalone_zip as bsz
        import scripts.split_project_zips as spz

        # Inspect the exclusion sets compiled into build_standalone_zip
        all_consts = bsz.build_standalone_zip.__code__.co_consts
        excluded_sets = [c for c in all_consts if isinstance(c, (set, frozenset, tuple, list))]
        has_data_exclude = any("data" in s for s in excluded_sets)
        has_env_forbidden = any(".env" in s for s in excluded_sets)
        has_db_exclude = any(".db" in s for s in excluded_sets)

        self.assertTrue(has_data_exclude, "build_standalone_zip must exclude 'data' directory")
        self.assertTrue(has_env_forbidden, "build_standalone_zip must forbid '.env' files")
        self.assertTrue(has_db_exclude, "build_standalone_zip must exclude '.db' files")

    def test_11_unauthorized_api_access_denied(self):
        """11. Verify unauthenticated requests to private endpoints receive 401 Unauthorized."""
        private_endpoints = [
            ("/api/vault/files", "GET"),
            ("/api/chat/history", "GET"),
            ("/api/sync/history", "GET"),
            ("/api/documents/upload", "POST"),
            ("/api/schedule/create", "POST")
        ]
        for ep, method in private_endpoints:
            if method == "GET":
                resp = self.app.get(ep)
            else:
                resp = self.app.post(ep, json={})
            self.assertEqual(
                resp.status_code, 401,
                f"Endpoint {ep} [{method}] should require authentication, got {resp.status_code}"
            )


if __name__ == '__main__':
    unittest.main()
