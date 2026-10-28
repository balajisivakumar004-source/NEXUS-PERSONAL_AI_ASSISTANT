"""
NEXUS AI ASSISTANT — SUB-PHASE 5.4 INTEGRATION ACCEPTANCE SUITE 5
Concurrency, Contention & Bounded Load Acceptance Tests

Evaluates:
1. Bounded concurrency scaling: 1, 5, 10, and 20 concurrent threads.
2. Thread safety under simultaneous multi-session chat requests.
3. Latency profiling: P50, P95, Min, Max latencies.
4. Error rates and status code distribution (100% success rate expected).
5. Storage integrity: No data corruption or race condition in conversations.json.
6. Absolute isolation: Zero modifications to production datastores (SHA-256 verified).
"""

import os
import sys
import json
import time
import shutil
import tempfile
import hashlib
import unittest
import statistics
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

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


class TestConcurrencyAndLoad(unittest.TestCase):
    """Rigorous acceptance testing for concurrent request handling and load stability."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_load_")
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
        cls.cred_store.complete_setup(btoken, "load_test_owner", "LoadTestPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")

        # 4. Patch brain_manager to fast deterministic replies for pure concurrency/load testing
        from ai.brain_manager import brain_manager
        cls._orig_gen = brain_manager.generate_chat_response

        def _fast_deterministic_reply(messages, *args, **kwargs):
            return "Load Test Response: Thread processed request successfully."

        brain_manager.generate_chat_response = _fast_deterministic_reply

        # 5. Initialize Flask test app
        from server.server import app
        app.config["TESTING"] = True
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        from ai.brain_manager import brain_manager
        brain_manager.generate_chat_response = cls._orig_gen

        os.environ.clear()
        os.environ.update(cls.orig_env)

        if os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir, ignore_errors=True)

        # Verify production datastore invariance
        for p, pre_h in cls.pre_hashes.items():
            post_h = hash_file(p)
            assert pre_h == post_h, f"CRITICAL SAFETY VIOLATION: Production file modified: {p}"

    def _execute_concurrent_workload(self, num_threads, requests_per_thread=2):
        """Dispatches requests across num_threads in parallel and collects latency/error metrics."""
        total_requests = num_threads * requests_per_thread
        results = []

        def _worker(thread_idx):
            client = self.app.test_client()
            sess_id, csrf_tok = self.session_mgr.create_session(f"user_thread_{thread_idx}", role="OWNER")
            client.set_cookie("nexus_session", sess_id)

            thread_results = []
            for req_idx in range(requests_per_thread):
                req_id = f"load-th{thread_idx}-r{req_idx}-{int(time.time()*1000)}"
                start_t = time.perf_counter()
                try:
                    resp = client.post(
                        "/api/chat",
                        json={
                            "message": f"Concurrent test message from worker {thread_idx} request {req_idx}",
                            "requestId": req_id,
                            "conversationId": f"sess-th-{thread_idx}"
                        },
                        headers={"X-CSRF-Token": csrf_tok}
                    )
                    latency_ms = (time.perf_counter() - start_t) * 1000.0
                    thread_results.append({
                        "status_code": resp.status_code,
                        "latency_ms": latency_ms,
                        "success": resp.status_code == 200,
                        "error": None
                    })
                except Exception as e:
                    latency_ms = (time.perf_counter() - start_t) * 1000.0
                    thread_results.append({
                        "status_code": 500,
                        "latency_ms": latency_ms,
                        "success": False,
                        "error": str(e)
                    })
            return thread_results

        wall_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=num_threads) as executor:
            futures = [executor.submit(_worker, i) for i in range(num_threads)]
            for f in as_completed(futures):
                results.extend(f.result())
        wall_duration = time.perf_counter() - wall_start

        latencies = [r["latency_ms"] for r in results]
        latencies.sort()
        successes = sum(1 for r in results if r["success"])
        errors = len(results) - successes

        p50 = statistics.median(latencies) if latencies else 0.0
        p95_idx = int(len(latencies) * 0.95)
        p95 = latencies[min(p95_idx, len(latencies) - 1)] if latencies else 0.0
        throughput = total_requests / wall_duration if wall_duration > 0 else 0.0

        metrics = {
            "num_threads": num_threads,
            "total_requests": total_requests,
            "successful_requests": successes,
            "error_count": errors,
            "wall_duration_sec": wall_duration,
            "throughput_rps": throughput,
            "min_latency_ms": min(latencies) if latencies else 0.0,
            "p50_latency_ms": p50,
            "p95_latency_ms": p95,
            "max_latency_ms": max(latencies) if latencies else 0.0,
        }
        return metrics

    def test_01_baseline_single_user_load(self):
        """Establish baseline single-user sequential throughput and latency."""
        metrics = self._execute_concurrent_workload(num_threads=1, requests_per_thread=5)
        self.assertEqual(metrics["error_count"], 0)
        self.assertEqual(metrics["successful_requests"], 5)
        self.assertLess(metrics["p50_latency_ms"], 1000.0, "Single-user P50 should be well under 1s")

    def test_02_five_concurrent_users_load(self):
        """Evaluate 5 concurrent simulated users under simultaneous dispatch."""
        metrics = self._execute_concurrent_workload(num_threads=5, requests_per_thread=2)
        self.assertEqual(metrics["error_count"], 0)
        self.assertEqual(metrics["successful_requests"], 10)
        self.assertGreater(metrics["throughput_rps"], 1.0, "Throughput should scale across threads")

    def test_03_ten_concurrent_users_load(self):
        """Evaluate 10 concurrent simulated users for lock contention and thread safety."""
        metrics = self._execute_concurrent_workload(num_threads=10, requests_per_thread=2)
        self.assertEqual(metrics["error_count"], 0)
        self.assertEqual(metrics["successful_requests"], 20)
        self.assertLess(metrics["p95_latency_ms"], 5000.0, "P95 under 10 threads must remain bounded")

    def test_04_twenty_concurrent_burst_stress(self):
        """Stress test with 20 simultaneous threads to verify absolute concurrency limits."""
        metrics = self._execute_concurrent_workload(num_threads=20, requests_per_thread=1)
        self.assertEqual(metrics["error_count"], 0, "Zero failures allowed even under 20-thread burst")
        self.assertEqual(metrics["successful_requests"], 20)

    def test_05_storage_integrity_after_concurrency_bursts(self):
        """Verify conversations.json is valid JSON and has not suffered race condition corruption."""
        raw_content = self.conv_file.read_text(encoding="utf-8")
        parsed = json.loads(raw_content)
        self.assertIsInstance(parsed, dict)
        total_stored_messages = 0
        for sess in parsed.values():
            total_stored_messages += len(sess.get("messages", []))
        self.assertGreater(total_stored_messages, 0, "Messages must be preserved post-concurrency")


if __name__ == "__main__":
    unittest.main()
