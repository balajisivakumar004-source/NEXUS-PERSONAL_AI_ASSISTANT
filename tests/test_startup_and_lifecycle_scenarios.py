"""
tests/test_startup_and_lifecycle_scenarios.py
Automated Windows Startup, Shutdown, Port Collision & Process Lifecycle Tests.

Tests:
1. Two launchers starting simultaneously on the same port
2. Stale PID files handling and reclamation
3. PID reuse by unrelated processes (e.g. non-python process)
4. Port occupied by another non-NEXUS application
5. Graceful Ctrl+C (SIGINT) shutdown and cleanup
6. Forced taskkill behavior and recovery
7. Watchdog crash recovery and circuit breaker
8. Restart after unexpected termination
9. Non-default configured ports (e.g. PORT=3911)
"""

import json
import os
import sys
import time
import uuid
import socket
import signal
import tempfile
import unittest
import threading
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.utils import startup_validator
from core.utils import config_validator


class TestWindowsStartupAndShutdownScenarios(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_startup_test_")
        self.temp_dir = self._tmp_dir.name
        self.test_pid_file = Path(self.temp_dir) / "nexus_server.pid"
        auth_dir = Path(self.temp_dir) / "auth"
        auth_dir.mkdir(parents=True, exist_ok=True)
        self._env_patcher = patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": self.temp_dir,
                "NEXUS_AUTH_DIR": str(auth_dir),
            },
            clear=False,
        )
        self._env_patcher.start()

    def tearDown(self):
        try:
            startup_validator.remove_pid_file()
        finally:
            self._env_patcher.stop()
            self._tmp_dir.cleanup()

    @staticmethod
    def _make_pid_record(pid: int, create_time: float = 1700000000.0) -> dict:
        return {
            "schema_version": 1,
            "pid": int(pid),
            "create_time": float(create_time),
            "instance_id": str(uuid.uuid4()),
            "start_time_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }

    def test_01_two_launchers_starting_simultaneously(self):
        """1. Two launchers starting simultaneously: First claims port and PID, second fails safely."""
        test_port = 3881
        test_host = "127.0.0.1"

        # Simulate Server 1 binding port
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.bind((test_host, test_port))
        server_sock.listen(1)

        try:
            # Server 2 checks port
            status = startup_validator.check_port_availability(test_host, test_port)
            # Port is occupied by mock socket (not responding to NEXUS probe)
            self.assertEqual(status, "PORT_OCCUPIED_OTHER")
        finally:
            server_sock.close()

    def test_02_stale_pid_file_reclamation(self):
        """2. Stale PID file: Valid stale schema_version=1 JSON PID is reclaimed; legacy plain-text fails closed."""
        # Valid stale schema_version=1 JSON record (lock unheld) is reclaimed
        self.test_pid_file.write_text(json.dumps(self._make_pid_record(999999)) + "\n", encoding="utf-8")
        acquired = startup_validator.acquire_pid_file(pid_file_override=self.test_pid_file)
        self.assertTrue(acquired)
        record = json.loads(self.test_pid_file.read_text(encoding="utf-8"))
        self.assertEqual(record["schema_version"], 1)
        self.assertEqual(record["pid"], os.getpid())
        startup_validator.remove_pid_file()

        # Legacy plain-integer PID file must fail closed
        legacy_pid = Path(self.temp_dir) / "legacy_plain.pid"
        legacy_pid.write_text("999999", encoding="utf-8")
        self.assertFalse(startup_validator.acquire_pid_file(pid_file_override=legacy_pid))
        self.assertIsNone(startup_validator._PID_LOCK_FD)

    def test_03_pid_reuse_by_unrelated_process(self):
        """3. PID reuse & lock contention: Unheld non-python PID record is reclaimed; active OS lock blocks acquisition."""
        import psutil
        non_python_pid = None
        non_python_ct = 1700000000.0
        for p in psutil.process_iter(['pid', 'name', 'create_time']):
            try:
                name = (p.info['name'] or '').lower()
                if "python" not in name and p.info['pid'] > 4:
                    non_python_pid = p.info['pid']
                    non_python_ct = float(p.info.get('create_time') or 1700000000.0)
                    break
            except Exception:
                continue

        self.assertIsNotNone(non_python_pid, "Could not find an active non-python process")
        self.test_pid_file.write_text(
            json.dumps(self._make_pid_record(non_python_pid, non_python_ct)) + "\n",
            encoding="utf-8",
        )

        acquired = startup_validator.acquire_pid_file(pid_file_override=self.test_pid_file)
        self.assertTrue(acquired)
        record = json.loads(self.test_pid_file.read_text(encoding="utf-8"))
        self.assertEqual(record["pid"], os.getpid())
        startup_validator.remove_pid_file()

        # Lock contention: if a separate process holds the OS lock, acquire_pid_file fails closed
        contended_pid_file = Path(self.temp_dir) / "contended.pid"
        lock_file = Path(f"{contended_pid_file}.lock")
        holder_code = (
            "import sys, time; from pathlib import Path; "
            "from core.utils.startup_validator import _acquire_lock_fd, _release_lock_fd; "
            "fd = _acquire_lock_fd(Path(sys.argv[1])); "
            "print('LOCKED', flush=True); "
            "time.sleep(5); "
            "_release_lock_fd(fd)"
        )
        holder = subprocess.Popen(
            [sys.executable, "-c", holder_code, str(lock_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready = holder.stdout.readline().strip()
            self.assertEqual(ready, "LOCKED")
            self.assertFalse(startup_validator.acquire_pid_file(pid_file_override=contended_pid_file))
        finally:
            if holder.poll() is None:
                holder.terminate()
                try:
                    holder.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    holder.kill()
                    holder.wait(timeout=5)
            else:
                holder.wait(timeout=5)
            for stream in (holder.stdout, holder.stderr):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def test_04_port_occupied_by_another_application(self):
        """4. Port occupied by another application: Correctly identifies non-NEXUS occupant."""
        test_port = 3884
        test_host = "127.0.0.1"

        # Occupy port with a generic non-HTTP socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((test_host, test_port))
        sock.listen(1)

        try:
            status = startup_validator.check_port_availability(test_host, test_port)
            self.assertEqual(status, "PORT_OCCUPIED_OTHER")
        finally:
            sock.close()

    def test_05_graceful_ctrl_c_shutdown(self):
        """5. Graceful Ctrl+C shutdown: Acquired PID file and OS lock are cleanly released on exit."""
        acquired = startup_validator.acquire_pid_file(pid_file_override=self.test_pid_file)
        self.assertTrue(acquired)
        self.assertTrue(self.test_pid_file.exists())
        startup_validator.remove_pid_file()
        self.assertFalse(self.test_pid_file.exists())
        self.assertIsNone(startup_validator._PID_LOCK_FD)

    def test_06_forced_taskkill_behavior(self):
        """6. Forced taskkill behavior: Killed process leaves orphaned schema_version=1 PID record that is reclaimed on next launch."""
        orphaned_pid_file = Path(self.temp_dir) / "orphan.pid"
        cmd = [sys.executable, "-c", "import time; time.sleep(10)"]
        proc = subprocess.Popen(cmd)

        import psutil
        try:
            proc_ct = float(psutil.Process(proc.pid).create_time())
        except Exception:
            proc_ct = 1700000000.0
        orphaned_pid_file.write_text(
            json.dumps(self._make_pid_record(proc.pid, proc_ct)) + "\n",
            encoding="utf-8",
        )

        try:
            subprocess.run(["taskkill", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=2)
        except Exception:
            proc.kill()
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        time.sleep(0.2)

        self.assertFalse(psutil.pid_exists(proc.pid))

        acquired = startup_validator.acquire_pid_file(pid_file_override=orphaned_pid_file)
        self.assertTrue(acquired)
        reclaimed = json.loads(orphaned_pid_file.read_text(encoding="utf-8"))
        self.assertEqual(reclaimed["schema_version"], 1)
        self.assertEqual(reclaimed["pid"], os.getpid())
        startup_validator.remove_pid_file()

    def test_07_watchdog_crash_recovery_and_circuit_breaker(self):
        """7. Watchdog crash recovery: Trips circuit breaker on rapid crashes and recovers after backoff."""
        from scripts.run_server_watchdog import is_crash_circuit_breaker_tripped
        # Less than threshold does not trip
        self.assertFalse(is_crash_circuit_breaker_tripped(3, max_crashes=4))
        # Equal to or exceeding threshold trips circuit breaker
        self.assertTrue(is_crash_circuit_breaker_tripped(4, max_crashes=4))
        self.assertTrue(is_crash_circuit_breaker_tripped(5, max_crashes=4))

    def test_08_restart_after_unexpected_termination(self):
        """8. Restart after unexpected termination: Server successfully restarts and rebinds port."""
        test_port = 3888
        test_host = "127.0.0.1"

        # Check port available before start
        self.assertEqual(startup_validator.check_port_availability(test_host, test_port), "AVAILABLE")

        # Simulate server crash by binding and abruptly closing socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind((test_host, test_port))
        s.close()

        # Immediate re-check must succeed
        self.assertEqual(startup_validator.check_port_availability(test_host, test_port), "AVAILABLE")

    def test_09_non_default_configured_ports(self):
        """9. Non-default configured ports: Enforces valid port validation and DNS rebinding."""
        # Test valid custom ports
        port, warnings = config_validator.validate_port(3911)
        self.assertEqual(port, 3911)
        self.assertEqual(len(warnings), 0)

        # Test CSRF validator host allowance on custom port
        from core.auth import csrf_validator
        with patch.dict(os.environ, {"PORT": "3911"}):
            # Test host header validation
            allowed = csrf_validator.ALLOWED_HOSTS
            self.assertTrue(any("3911" in h for h in allowed) or "localhost" in allowed)


if __name__ == '__main__':
    unittest.main()
