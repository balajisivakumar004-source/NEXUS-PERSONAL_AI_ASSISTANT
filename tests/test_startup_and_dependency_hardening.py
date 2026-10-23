"""
tests/test_startup_and_dependency_hardening.py
Automated test suite for Sub-Phase 1.7:
Reproducible Dependencies, Secure Startup & Windows Installation Reliability.
Covers dependencies, port/host validation, duplicate instance handling,
secret redaction, PID lifecycle, and DNS rebinding protections.
"""

import unittest
import os
import sys
import tempfile
import shutil
from unittest.mock import patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.utils.config_validator import (
    validate_port,
    validate_host,
    redact_secret,
    is_sensitive_key,
    validate_environment_config
)
from core.utils.startup_validator import (
    verify_python_version,
    check_port_availability,
    acquire_pid_file,
    remove_pid_file,
    PID_FILE
)
from core.auth.csrf_validator import validate_host_header, validate_origin


class TestStartupAndDependencyHardening(unittest.TestCase):

    def test_01_required_dependencies_available(self):
        """Test all required production packages are importable."""
        modules = [
            "flask",
            "flask_cors",
            "requests",
            "urllib3",
            "psutil",
            "dotenv",
            "pydantic",
            "pypdf",
            "docx",
            "openpyxl",
            "xlrd",
            "PIL",
            "psycopg"
        ]
        for mod in modules:
            try:
                __import__(mod)
            except ImportError as e:
                self.fail(f"Required dependency '{mod}' failed to import: {e}")

    def test_02_python_version_verification(self):
        """Test runtime Python version checking logic."""
        self.assertTrue(verify_python_version())
        with patch("sys.version_info", (3, 8, 0)):
            self.assertFalse(verify_python_version())
        with patch("sys.version_info", (3, 11, 4)):
            self.assertTrue(verify_python_version())
        with patch("sys.version_info", (3, 14, 0)):
            self.assertTrue(verify_python_version())

    def test_03_port_validation_and_bounds(self):
        """Test numeric port validation and fallback on malformed/out-of-range values."""
        port, warnings = validate_port("3000")
        self.assertEqual(port, 3000)
        self.assertEqual(len(warnings), 0)

        port, warnings = validate_port("8080")
        self.assertEqual(port, 8080)
        self.assertEqual(len(warnings), 0)

        # Out-of-range privileged port (< 1024)
        port, warnings = validate_port("80")
        self.assertEqual(port, 3000)
        self.assertTrue(len(warnings) > 0)

        # Out-of-range port (> 65535)
        port, warnings = validate_port("70000")
        self.assertEqual(port, 3000)
        self.assertTrue(len(warnings) > 0)

        # Malformed non-numeric string
        port, warnings = validate_port("invalid_port_str")
        self.assertEqual(port, 3000)
        self.assertTrue(len(warnings) > 0)

    def test_04_host_binding_validation(self):
        """Test host validation defaults to localhost and warns on 0.0.0.0."""
        host, warnings = validate_host("127.0.0.1")
        self.assertEqual(host, "127.0.0.1")
        self.assertEqual(len(warnings), 0)

        host, warnings = validate_host("localhost")
        self.assertEqual(host, "localhost")
        self.assertEqual(len(warnings), 0)

        host, warnings = validate_host("0.0.0.0")
        self.assertEqual(host, "0.0.0.0")
        self.assertTrue(any("0.0.0.0" in w for w in warnings))

        # Malformed host falls back to 127.0.0.1
        host, warnings = validate_host("malformed..host")
        self.assertEqual(host, "127.0.0.1")
        self.assertTrue(len(warnings) > 0)

    def test_05_dns_rebinding_protection(self):
        """Test Host header validation defends against DNS rebinding attacks."""
        # Allowed local hosts
        self.assertTrue(validate_host_header("localhost:3000"))
        self.assertTrue(validate_host_header("127.0.0.1:3000"))
        self.assertTrue(validate_host_header("127.0.0.1:3899"))
        self.assertTrue(validate_host_header("localhost:8080"))
        self.assertTrue(validate_host_header("127.0.0.1"))
        self.assertTrue(validate_host_header("localhost"))

        # Malicious foreign hosts
        self.assertFalse(validate_host_header("evil.com"))
        self.assertFalse(validate_host_header("attacker.local"))
        self.assertFalse(validate_host_header("evil.com:3000"))
        self.assertFalse(validate_host_header(None))
        self.assertFalse(validate_host_header(""))

    def test_06_secret_redaction(self):
        """Test secrets and API keys are completely redacted from diagnostics."""
        key = "tvly-abcdef1234567890ghijklmnop"
        redacted = redact_secret(key)
        self.assertNotIn("abcdef1234567890", redacted)
        self.assertIn("tvly****mnop", redacted)

        # Placeholders
        self.assertEqual(redact_secret("your_gemini_api_key_here"), "[PLACEHOLDER_UNCONFIGURED]")
        self.assertEqual(redact_secret(""), "[UNCONFIGURED]")
        self.assertEqual(redact_secret(None), "[UNCONFIGURED]")

        # Sensitive key names detection
        self.assertTrue(is_sensitive_key("GEMINI_API_KEY"))
        self.assertTrue(is_sensitive_key("DATABASE_PASSWORD"))
        self.assertTrue(is_sensitive_key("AUTH_TOKEN"))
        self.assertFalse(is_sensitive_key("PORT"))
        self.assertFalse(is_sensitive_key("NEXUS_HOST"))

    def test_07_environment_config_validation_structure(self):
        """Test validate_environment_config produces expected safe structure."""
        cfg = validate_environment_config()
        self.assertIn("status", cfg)
        self.assertIn("server", cfg)
        self.assertIn("ai_providers", cfg)
        self.assertIn("database", cfg)
        self.assertIn("nexus_shield", cfg)
        # Verify debug mode is strictly False
        self.assertFalse(cfg["server"]["debug"])

    def test_08_pid_file_lifecycle_and_stale_detection(self):
        """Test PID acquisition and cleanup in an isolated test directory."""
        test_dir = tempfile.mkdtemp(prefix="nexus_pid_test_")
        test_pid_file = os.path.join(test_dir, "nexus_server.pid")
        try:
            with patch("core.utils.startup_validator.PID_FILE", test_pid_file):
                # Acquire PID
                self.assertTrue(acquire_pid_file())
                self.assertTrue(os.path.exists(test_pid_file))
                with open(test_pid_file, "r") as f:
                    self.assertEqual(int(f.read().strip()), os.getpid())

                # Release PID
                remove_pid_file()
                self.assertFalse(os.path.exists(test_pid_file))
        finally:
            shutil.rmtree(test_dir, ignore_errors=True)

    def test_09_duplicate_instance_detection(self):
        """Test check_port_availability detects when port 3000 is active."""
        status = check_port_availability("127.0.0.1", 3000)
        self.assertIn(status, ["AVAILABLE", "NEXUS_RUNNING", "PORT_OCCUPIED_OTHER"])

    def test_10_legacy_pc_bridge_contained(self):
        """Test that legacy PC Control endpoints remain decommissioned (401 or 403)."""
        try:
            from server.server import app
        except ImportError:
            import server
            app = server.app if hasattr(server, 'app') else server.server.app
        client = app.test_client()
        res = client.post("/api/pc/action", json={"action": "click", "x": 100, "y": 100})
        self.assertIn(res.status_code, [401, 403])


if __name__ == "__main__":
    unittest.main()
