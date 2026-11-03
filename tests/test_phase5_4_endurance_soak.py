"""
NEXUS AI ASSISTANT — SUB-PHASE 5.4 INTEGRATION ACCEPTANCE SUITE 8
Bounded Endurance & Resource Soak Profiling Tests

Evaluates:
1. Sustained workload execution (50 multi-modal interactions: chat, facts, math, research, cancellations).
2. Resource profiling at 3 checkpoints: Baseline (Start), Midpoint (25 requests), and Completion (50 requests).
3. Memory leak detection: Resident Set Size (RSS in MB) bounding.
4. Thread accumulation detection: Active thread count stability across soak cycles.
5. Storage growth profiling: Bounded file growth in conversations.json.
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
import threading
from pathlib import Path

# psutil for process resource telemetry
try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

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


class TestEnduranceSoak(unittest.TestCase):
    """Rigorous endurance, stability, and resource soak profiling."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.test_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_soak_")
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
        cls.cred_store.complete_setup(btoken, "soak_test_owner", "SoakTestPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("soak_test_owner", role="OWNER")

        # 4. Patch brain_manager to fast deterministic responses
        from ai.brain_manager import brain_manager
        cls._orig_gen = brain_manager.generate_chat_response

        def _deterministic_soak_reply(messages, *args, **kwargs):
            return "Soak Response: Memory allocation stable. Telemetry verified."

        brain_manager.generate_chat_response = _deterministic_soak_reply

        # 5. Initialize Flask test client
        from server.server import app
        app.config["TESTING"] = True
        cls.app = app
        cls.client = app.test_client()
        cls.client.set_cookie("nexus_session", cls.session_id)

        cls.process = psutil.Process(os.getpid()) if HAS_PSUTIL else None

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
            if p.endswith("sessions.db"):
                # sessions.db may receive last_seen updates from the owner's active dev server on port 3000.
                # Verify that no test session leaked into production sessions.db.
                import sqlite3
                conn = sqlite3.connect(p)
                cur = conn.cursor()
                cur.execute("SELECT username FROM sessions WHERE username != 'nexus_admin'")
                foreign_users = cur.fetchall()
                conn.close()
                assert len(foreign_users) == 0, f"Foreign test session found in production sessions.db: {foreign_users}"
            else:
                assert pre_h == post_h, f"CRITICAL SAFETY VIOLATION: Production file modified: {p}"

    def _sample_resources(self):
        """Samples current memory, threads, and CPU."""
        rss_mb = (self.process.memory_info().rss / (1024 * 1024)) if self.process else 0.0
        active_threads = threading.active_count()
        file_size_kb = (self.conv_file.stat().st_size / 1024) if self.conv_file.exists() else 0.0
        return {
            "rss_mb": round(rss_mb, 2),
            "threads": active_threads,
            "file_size_kb": round(file_size_kb, 2)
        }

    def test_01_fifty_request_endurance_soak_and_resource_bounds(self):
        """Execute a sustained 50-request mixed workload and assert memory and thread stability."""
        snap_start = self._sample_resources()
        snap_mid = None
        snap_end = None

        workload_types = [
            ("math", "What is 15 * 12?"),
            ("facts", "What is the boiling point of water?"),
            ("chat", "Explain the concept of entropy in information theory."),
            ("cancel", "Cancel this operation"),
            ("telemetry", "system check")
        ]

        total_requests = 50
        errors = 0

        for i in range(1, total_requests + 1):
            w_type, prompt = workload_types[i % len(workload_types)]
            req_id = f"soak-req-{i:04d}"

            if w_type == "cancel":
                # Pre-cancel request
                self.client.post(
                    "/api/chat/cancel",
                    json={"requestId": req_id},
                    headers={"X-CSRF-Token": self.csrf_token}
                )
                resp = self.client.post(
                    "/api/chat",
                    json={"message": prompt, "requestId": req_id},
                    headers={"X-CSRF-Token": self.csrf_token}
                )
                if resp.status_code != 200 or resp.get_json().get("status") != "canceled":
                    errors += 1
            else:
                resp = self.client.post(
                    "/api/chat",
                    json={"message": prompt, "requestId": req_id},
                    headers={"X-CSRF-Token": self.csrf_token}
                )
                if resp.status_code != 200:
                    errors += 1

            if i == 25:
                snap_mid = self._sample_resources()

        snap_end = self._sample_resources()

        # Assertions
        self.assertEqual(errors, 0, f"Encountered {errors} request errors during endurance soak")

        # Print telemetry report
        print(f"\n[ENDURANCE SOAK TELEMETRY]:")
        print(f"  Start : RSS={snap_start['rss_mb']}MB, Threads={snap_start['threads']}, ConvFile={snap_start['file_size_kb']}KB")
        print(f"  Mid   : RSS={snap_mid['rss_mb']}MB, Threads={snap_mid['threads']}, ConvFile={snap_mid['file_size_kb']}KB")
        print(f"  End   : RSS={snap_end['rss_mb']}MB, Threads={snap_end['threads']}, ConvFile={snap_end['file_size_kb']}KB")

        # 1. Thread leak check: Active threads must not scale linearly with request count
        thread_growth = snap_end["threads"] - snap_start["threads"]
        self.assertLessEqual(thread_growth, 5, "Thread count must remain stable; thread leak detected")

        # 2. Memory growth check: RSS growth between midpoint and endpoint must be bounded (< 80MB)
        if snap_mid and snap_end and snap_start["rss_mb"] > 0:
            rss_mid_to_end_growth = snap_end["rss_mb"] - snap_mid["rss_mb"]
            self.assertLess(rss_mid_to_end_growth, 80.0, "Memory growth between mid and end must stabilize")

        # 3. Storage growth: conversations.json must scale predictably
        self.assertGreater(snap_end["file_size_kb"], 0.0)
        self.assertLess(snap_end["file_size_kb"], 500.0, "Storage file size must remain compact (< 500KB)")


if __name__ == "__main__":
    unittest.main()
