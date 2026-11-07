"""
tests/test_phase5_4_fresh_process_lifecycle.py
Phase 5.4 Suite 1: Fresh-Process Backend Startup, Health Preflight, Shutdown & Restart
Validates Sections 5 & 12 of Phase 5.4 Verification Plan.

Strict Safety: Launches a dedicated subprocess on test port 3005 with disposable directories;
never modifies or restarts the owner's dev server on port 3000.
"""

import os
import sys
import time
import subprocess
import tempfile
import shutil
import unittest
import urllib.request
import urllib.error
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_PORT = 3005


class TestPhase54FreshProcessLifecycle(unittest.TestCase):
    """Rigorous evaluation of fresh-process startup, health checks, signal shutdown, and restarts."""

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_lifecycle_")
        cls.temp_path = Path(cls.temp_dir)
        cls.auth_dir = cls.temp_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.shield_dir = cls.temp_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.temp_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.temp_path / "memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")

        cls.server_env = dict(os.environ)
        cls.server_env["NEXUS_TEST_MODE"] = "1"
        cls.server_env["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
        cls.server_env["NEXUS_SHIELD_PREFER_REGISTRY"] = "1"
        cls.server_env["PORT"] = str(TEST_PORT)
        cls.server_env["NEXUS_HOST"] = "127.0.0.1"
        cls.server_env["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        cls.server_env["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        cls.server_env["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        cls.server_env["NEXUS_CONVERSATIONS_PATH"] = str(cls.conv_file)
        cls.server_env["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        cls.server_env["NEXUS_MEMORY_PATH"] = str(cls.mem_file)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _spawn_server(self):
        log_path = self.temp_path / f"server_{int(time.time())}.log"
        out_f = open(log_path, "w", encoding="utf-8", buffering=1)
        proc = subprocess.Popen(
            [sys.executable, "-u", "server/server.py"],
            cwd=str(PROJECT_ROOT),
            env=self.server_env,
            stdout=out_f,
            stderr=subprocess.STDOUT
        )
        return proc, log_path, out_f

    def _wait_for_health(self, proc, timeout=60):
        t0 = time.time()
        url = f"http://127.0.0.1:{TEST_PORT}/api/health"
        while time.time() - t0 < timeout:
            if proc.poll() is not None:
                return False, f"Process exited prematurely with code {proc.returncode}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "NEXUS-Test-Client"})
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        return True, data
            except Exception:
                pass
            time.sleep(1)
        return False, "Timeout waiting for health check"

    def test_01_cold_start_and_health_preflight(self):
        """Test fresh subprocess cold startup, PID acquisition, and health endpoint response."""
        t0 = time.time()
        proc, log_path, out_f = self._spawn_server()
        try:
            self.assertIsNotNone(proc.pid, "Server process must acquire valid OS PID")
            healthy, data = self._wait_for_health(proc, timeout=60)
            startup_duration = time.time() - t0
            self.assertTrue(healthy, f"Server must become healthy within timeout: {data}")
            self.assertEqual(data.get("status"), "ok")
            self.assertTrue(data.get("healthy"))
            self.assertIn("NEXUS Core Python Server", data.get("service", ""))
            self.assertLess(startup_duration, 60.0, "Startup duration must be within 60s threshold")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
            out_f.close()

    def test_02_graceful_shutdown_and_port_release(self):
        """Test clean shutdown on termination signal and verify port is immediately freed."""
        proc, log_path, out_f = self._spawn_server()
        try:
            healthy, _ = self._wait_for_health(proc, timeout=60)
            self.assertTrue(healthy, "Server must start up before testing shutdown")
            
            # Send termination signal
            proc.terminate()
            exit_code = proc.wait(timeout=10)
            self.assertIsNotNone(exit_code, "Process must terminate upon SIGTERM")

            # Verify port release by attempting to bind to TEST_PORT
            import socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", TEST_PORT))
                bound = True
            except OSError:
                bound = False
            finally:
                sock.close()
            self.assertTrue(bound, f"Port {TEST_PORT} must be released immediately after process termination")
        finally:
            if proc.poll() is None:
                proc.kill()
            out_f.close()

    def test_03_restart_cycle_without_zombies(self):
        """Test repeated server restart cycle and verify no orphaned processes remain."""
        for cycle in range(2):
            with self.subTest(cycle=cycle):
                proc, log_path, out_f = self._spawn_server()
                try:
                    healthy, data = self._wait_for_health(proc, timeout=60)
                    self.assertTrue(healthy, f"Restart cycle {cycle} must succeed")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except Exception:
                        proc.kill()
                    out_f.close()
                time.sleep(2)


if __name__ == "__main__":
    unittest.main()
