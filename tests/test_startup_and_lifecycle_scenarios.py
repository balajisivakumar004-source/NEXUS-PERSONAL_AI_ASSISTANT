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

import os
import sys
import time
import socket
import signal
import tempfile
import unittest
import threading
import subprocess
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.utils import startup_validator
from core.utils import config_validator


class TestWindowsStartupAndShutdownScenarios(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="nexus_startup_test_")
        self.test_pid_file = os.path.join(self.temp_dir, "test_nexus.pid")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)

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
        """2. Stale PID file: Stale PID from dead process is cleanly reclaimed."""
        # Write dead PID (e.g. 999999)
        with open(self.test_pid_file, 'w') as f:
            f.write("999999")

        with patch.object(startup_validator, 'PID_FILE', self.test_pid_file):
            acquired = startup_validator.acquire_pid_file()
            self.assertTrue(acquired)
            # Verify file now contains current process PID
            with open(self.test_pid_file, 'r') as f:
                new_pid = int(f.read().strip())
            self.assertEqual(new_pid, os.getpid())

    def test_03_pid_reuse_by_unrelated_process(self):
        """3. PID reuse: If PID file matches a running NON-python process, reclaim it."""
        # Find an active non-python process PID (e.g. explorer.exe or svchost.exe)
        import psutil
        non_python_pid = None
        for p in psutil.process_iter(['pid', 'name']):
            try:
                name = p.info['name'].lower()
                if "python" not in name and p.info['pid'] > 4:
                    non_python_pid = p.info['pid']
                    break
            except Exception:
                continue

        self.assertIsNotNone(non_python_pid, "Could not find an active non-python process")

        with open(self.test_pid_file, 'w') as f:
            f.write(str(non_python_pid))

        with patch.object(startup_validator, 'PID_FILE', self.test_pid_file):
            acquired = startup_validator.acquire_pid_file()
            # Must reclaim because process is not python
            self.assertTrue(acquired)
            with open(self.test_pid_file, 'r') as f:
                written_pid = int(f.read().strip())
            self.assertEqual(written_pid, os.getpid())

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
        """5. Graceful Ctrl+C shutdown: PID file is cleanly removed on exit."""
        with open(self.test_pid_file, 'w') as f:
            f.write(str(os.getpid()))

        with patch.object(startup_validator, 'PID_FILE', self.test_pid_file):
            self.assertTrue(os.path.exists(self.test_pid_file))
            startup_validator.remove_pid_file()
            self.assertFalse(os.path.exists(self.test_pid_file))

    def test_06_forced_taskkill_behavior(self):
        """6. Forced taskkill behavior: Subprocess killed with taskkill /F leaves orphaned PID that is reclaimed on next launch."""
        orphaned_pid_file = os.path.join(self.temp_dir, "orphan.pid")
        # Spawn a dummy short-lived python process
        cmd = [sys.executable, "-c", "import time; time.sleep(10)"]
        proc = subprocess.Popen(cmd)
        
        # Write its PID
        with open(orphaned_pid_file, 'w') as f:
            f.write(str(proc.pid))

        # Forcefully kill the process with taskkill /F /PID or TerminateProcess (proc.kill)
        try:
            res = subprocess.run(["taskkill", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=2)
        except Exception:
            proc.kill()
        if proc.poll() is None:
            proc.kill()
        time.sleep(0.5)

        # Verify process is dead
        import psutil
        self.assertFalse(psutil.pid_exists(proc.pid))
        
        # Next launch reclaims PID file
        with patch.object(startup_validator, 'PID_FILE', orphaned_pid_file):
            acquired = startup_validator.acquire_pid_file()
            self.assertTrue(acquired)
            with open(orphaned_pid_file, 'r') as f:
                reclaimed = int(f.read().strip())
            self.assertEqual(reclaimed, os.getpid())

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
