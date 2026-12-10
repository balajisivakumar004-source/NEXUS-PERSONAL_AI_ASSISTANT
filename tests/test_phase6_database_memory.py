"""
tests/test_phase6_database_memory.py
Isolated Regression & Concurrency Test Suite for Phase 6 (4-File Scope).

All tests use isolated TemporaryDirectory storage and mocked/disposable dependencies.
Zero production datastores, .env secrets, or live PostgreSQL connections are accessed.
"""
import importlib
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["FREE_ONLY_MODE"] = "true"

from core.memory.memory_manager import MemoryManager, _CrossProcessMemoryLock
from core.memory.semantic_retriever import SemanticMemoryRetriever


def _mp_worker_store(storage_path: str, idx: int, err_queue):
    """Top-level multiprocessing worker writing to an isolated temp memory file."""
    try:
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_MEMORY_FILE"] = storage_path
        mgr = MemoryManager(storage_path=storage_path)
        mgr.store_memory(
            session_id="mp_sess",
            key=f"mp_key_{idx}",
            content=f"Process value {idx}",
        )
    except Exception as exc:
        err_queue.put((idx, repr(exc)))


class TestPhase6SemanticRetrieval(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.mem_file = os.path.join(self.temp_dir.name, "nexus_memory.json")
        self._orig_mem_env = os.environ.get("NEXUS_MEMORY_FILE")
        os.environ["NEXUS_MEMORY_FILE"] = self.mem_file
        self.mgr = MemoryManager(storage_path=self.mem_file)

    def tearDown(self):
        if self._orig_mem_env is None:
            os.environ.pop("NEXUS_MEMORY_FILE", None)
        else:
            os.environ["NEXUS_MEMORY_FILE"] = self._orig_mem_env
        self.temp_dir.cleanup()

    def test_01_short_entity_no_substring_false_positive(self):
        q_tokens_false = SemanticMemoryRetriever.clean_tokens("I am going home")
        score_false = SemanticMemoryRetriever._compute_entity_score(
            "go", {"go", "language"}, "I am going home", q_tokens_false
        )
        self.assertEqual(score_false, 0.0)

        q_tokens_true = SemanticMemoryRetriever.clean_tokens("Write a Go function!")
        score_true = SemanticMemoryRetriever._compute_entity_score(
            "go", {"go", "language"}, "Write a Go function!", q_tokens_true
        )
        self.assertEqual(score_true, 1.0)

    def test_02_multiword_unicode_and_punctuation_entities(self):
        # Multiword entity
        q1 = "Where is New York located?"
        self.assertEqual(
            SemanticMemoryRetriever._compute_entity_score(
                "New York", {"new", "york"}, q1, SemanticMemoryRetriever.clean_tokens(q1)
            ),
            1.0,
        )
        # Punctuation-bearing entity
        q2 = "I prefer C++ for systems work"
        self.assertEqual(
            SemanticMemoryRetriever._compute_entity_score(
                "C++", {"c++"}, q2, SemanticMemoryRetriever.clean_tokens(q2)
            ),
            1.0,
        )
        # Unicode NFKC + casefold
        q3 = "Visit the Café downtown"
        self.assertEqual(
            SemanticMemoryRetriever._compute_entity_score(
                "cafe\u0301", {"cafe\u0301"}, q3, SemanticMemoryRetriever.clean_tokens(q3)
            ),
            1.0,
        )

    def test_03_exact_and_partial_scoring_behavior(self):
        q = "Deploying kubernetes clusters"
        q_tokens = SemanticMemoryRetriever.clean_tokens(q)
        partial = SemanticMemoryRetriever._compute_entity_score(
            "infra", {"infra", "kubernetes"}, q, q_tokens
        )
        self.assertEqual(partial, 0.6)

        no_sub = SemanticMemoryRetriever._compute_entity_score(
            "infra", {"infra", "kuber"}, q, q_tokens
        )
        self.assertEqual(no_sub, 0.0)

    def test_04_empty_query_recency_ordering(self):
        self.mgr.store_memory(session_id="s1", key="oldest", content="alpha")
        time.sleep(0.02)
        self.mgr.store_memory(session_id="s1", key="middle", content="beta")
        time.sleep(0.02)
        self.mgr.store_memory(session_id="s1", key="oldest", content="alpha updated")

        mems = self.mgr.get_memories(session_id="s1", query=None, limit=5)
        self.assertEqual([m["key"] for m in mems], ["oldest", "middle"])

    def test_05_token_budget_continuation_fits_smaller_memory(self):
        big_text = "python " + " ".join(f"detail_{i}" for i in range(45))
        self.mgr.store_memory(session_id="s2", key="python_big", content=big_text)
        self.mgr.store_memory(session_id="s2", key="python_small", content="Prefer python scripts for backend")

        ctx = self.mgr.format_memory_context(
            session_id="s2",
            query="python",
            limit=5,
            max_tokens=45,
        )
        self.assertIn("python_small", ctx)
        self.assertNotIn("detail_40", ctx)


class TestPhase6MemoryPersistenceAndLocking(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.mem_file = os.path.join(self.temp_dir.name, "nexus_memory.json")
        self._orig_mem_env = os.environ.get("NEXUS_MEMORY_FILE")
        os.environ["NEXUS_MEMORY_FILE"] = self.mem_file

    def tearDown(self):
        if self._orig_mem_env is None:
            os.environ.pop("NEXUS_MEMORY_FILE", None)
        else:
            os.environ["NEXUS_MEMORY_FILE"] = self._orig_mem_env
        self.temp_dir.cleanup()

    def test_06_same_instance_multithread_concurrency(self):
        mgr = MemoryManager(storage_path=self.mem_file)
        errors = []

        def worker(i):
            try:
                mgr.store_memory(session_id="t_sess", key=f"k_{i}", content=f"val_{i}")
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        mems = mgr.get_memories(session_id="t_sess", query=None, limit=20)
        self.assertEqual(len(mems), 8)

    def test_07_separate_instance_and_multiprocess_concurrency(self):
        ctx = multiprocessing.get_context("spawn")
        err_queue = ctx.Queue()
        procs = [
            ctx.Process(target=_mp_worker_store, args=(self.mem_file, i, err_queue))
            for i in range(4)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=30)
            self.assertEqual(p.exitcode, 0)

        self.assertTrue(err_queue.empty())
        verifier = MemoryManager(storage_path=self.mem_file)
        mems = verifier.get_memories(session_id="mp_sess", query=None, limit=10)
        self.assertEqual({m["key"] for m in mems}, {f"mp_key_{i}" for i in range(4)})

    def test_08_nested_transaction_and_exception_lock_release(self):
        mgr = MemoryManager(storage_path=self.mem_file)
        with mgr._transaction():
            with mgr._transaction():
                self.assertEqual(mgr._file_lock._local.depth, 2)
            self.assertEqual(mgr._file_lock._local.depth, 1)

        with self.assertRaises(RuntimeError):
            with mgr._transaction():
                raise RuntimeError("boom")

        rec = mgr.store_memory(session_id="s_ex", key="ok", content="recovered")
        self.assertIsNotNone(rec)

    def test_09_lock_timeout_fails_closed(self):
        lock_path = f"{self.mem_file}.lock"
        lock1 = _CrossProcessMemoryLock(lambda: lock_path, timeout_sec=1.0)
        lock2 = _CrossProcessMemoryLock(lambda: lock_path, timeout_sec=0.1)

        with lock1:
            with self.assertRaises(TimeoutError):
                with lock2:
                    pass

    def test_10_fsync_failure_preserves_original_and_cleans_temp(self):
        mgr = MemoryManager(storage_path=self.mem_file)
        mgr.store_memory(session_id="s_fs", key="initial", content="keep me")
        before_bytes = Path(self.mem_file).read_bytes()

        with patch("core.memory.memory_manager.os.fsync", side_effect=OSError("disk error")):
            mgr._memories["s_fs"]["tamper"] = {"key": "tamper", "content": "bad"}
            ok = mgr._save_storage()
            self.assertFalse(ok)

        self.assertEqual(Path(self.mem_file).read_bytes(), before_bytes)
        leftover_tmps = [p for p in Path(self.temp_dir.name).glob("*.tmp.*")]
        self.assertEqual(leftover_tmps, [])

    def test_11_corrupt_json_and_schema_fail_closed(self):
        Path(self.mem_file).write_text("{corrupt-json", encoding="utf-8")
        mgr = MemoryManager(storage_path=self.mem_file)
        self.assertTrue(mgr._storage_corrupt)

        with self.assertRaises(RuntimeError):
            mgr.store_memory(session_id="s_c", key="k", content="v")
        with self.assertRaises(RuntimeError):
            mgr.delete_memory(session_id="s_c", key_or_id="k")
        with self.assertRaises(RuntimeError):
            mgr.add_message("user", "hello", session_id="s_c")
        with self.assertRaises(RuntimeError):
            mgr.clear(session_id="s_c")

        self.assertEqual(Path(self.mem_file).read_text(encoding="utf-8"), "{corrupt-json")

    def test_12_permission_preservation_on_replace(self):
        mgr = MemoryManager(storage_path=self.mem_file)
        mgr.store_memory(session_id="s_p", key="k1", content="v1")
        with patch("core.memory.memory_manager.os.chmod") as mock_chmod:
            mgr.store_memory(session_id="s_p", key="k2", content="v2")
            self.assertTrue(mock_chmod.called)


class TestPhase6PostgresImports(unittest.TestCase):
    def test_13_package_and_direct_import_modes(self):
        from tests.datastore_guard import DatastoreProtectionHarness

        with DatastoreProtectionHarness():
            mod_chat = importlib.import_module("server.db_chat")
            mod_sess = importlib.import_module("server.db_session")
            self.assertTrue(hasattr(mod_chat, "save_message"))
            self.assertTrue(hasattr(mod_sess, "get_or_create_user"))

            # Direct import context with server/ on sys.path
            server_dir = str(Path(__file__).resolve().parent.parent / "server")
            added = False
            if server_dir not in sys.path:
                sys.path.insert(0, server_dir)
                added = True
            try:
                direct_chat = importlib.import_module("db_chat")
                direct_sess = importlib.import_module("db_session")
                self.assertTrue(hasattr(direct_chat, "save_message"))
                self.assertTrue(hasattr(direct_sess, "get_or_create_user"))
            finally:
                if added and server_dir in sys.path:
                    sys.path.remove(server_dir)

    def test_14_internal_import_error_not_masked(self):
        from tests.datastore_guard import DatastoreProtectionHarness

        with DatastoreProtectionHarness():
            saved_mods = {
                k: sys.modules.pop(k)
                for k in list(sys.modules)
                if k in ("server.db_chat", "server.db_session", "server.database", "database")
            }
            try:
                real_import = __import__

                def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
                    if name == "server.database":
                        raise ModuleNotFoundError("No module named 'psycopg'", name="psycopg")
                    return real_import(name, globals, locals, fromlist, level)

                with patch("builtins.__import__", side_effect=fake_import):
                    with self.assertRaises(ModuleNotFoundError) as ctx:
                        importlib.import_module("server.db_chat")
                    self.assertEqual(ctx.exception.name, "psycopg")
            finally:
                sys.modules.update(saved_mods)


if __name__ == "__main__":
    unittest.main()
