"""
tests/test_startup_and_dependency_hardening.py
Automated test suite for Sub-Phase 1.7:
Reproducible Dependencies, Secure Startup & Windows Installation Reliability.
Covers dependencies, port/host validation, duplicate instance handling,
secret redaction, PID lifecycle, and DNS rebinding protections.
"""

import unittest
import json
import os
import sys
import tempfile
import shutil
from pathlib import Path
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
        """Test PID acquisition, schema_version=1 JSON record, fail-closed legacy check, and cleanup in an isolated directory."""
        from core.utils import startup_validator

        with tempfile.TemporaryDirectory(prefix="nexus_pid_test_") as test_dir:
            tmp_path = Path(test_dir)
            test_pid_file = tmp_path / "nexus_server.pid"
            malformed_pid_file = tmp_path / "legacy_malformed.pid"
            malformed_pid_file.write_text("999999", encoding="utf-8")

            with patch.dict(
                os.environ,
                {
                    "NEXUS_TEST_MODE": "1",
                    "NEXUS_TEST_DATA_DIR": str(tmp_path),
                    "NEXUS_AUTH_DIR": str(tmp_path / "auth"),
                },
                clear=False,
            ):
                try:
                    # Acquire PID using supported override interface
                    self.assertTrue(acquire_pid_file(pid_file_override=test_pid_file))
                    self.assertTrue(test_pid_file.exists())
                    record = json.loads(test_pid_file.read_text(encoding="utf-8"))
                    self.assertEqual(record["schema_version"], 1)
                    self.assertEqual(record["pid"], os.getpid())
                    self.assertTrue(isinstance(record.get("instance_id"), str) and len(record["instance_id"]) > 0)
                    self.assertTrue((tmp_path / "nexus_server.pid.lock").exists())

                    # Release PID cleanly
                    remove_pid_file()
                    self.assertFalse(test_pid_file.exists())
                    self.assertIsNone(startup_validator._PID_LOCK_FD)

                    # Legacy plain-text/malformed PID record must fail closed
                    self.assertFalse(acquire_pid_file(pid_file_override=malformed_pid_file))
                    self.assertIsNone(startup_validator._PID_LOCK_FD)
                finally:
                    remove_pid_file()

    def test_09_duplicate_instance_detection(self):
        """Test check_port_availability detects when port 3000 is active."""
        status = check_port_availability("127.0.0.1", 3000)
        self.assertIn(status, ["AVAILABLE", "NEXUS_RUNNING", "PORT_OCCUPIED_OTHER"])

    def test_10_legacy_pc_bridge_contained(self):
        """Test that legacy PC Control endpoints remain decommissioned (401 or 403) under isolated test-mode import."""
        with tempfile.TemporaryDirectory(prefix="nexus_pc_bridge_test_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            for sub in ("auth", "logs", "vault", "shield", "schedule", "memory"):
                (tmp_root / sub).mkdir(parents=True, exist_ok=True)
            with patch.dict(
                os.environ,
                {
                    "NEXUS_TEST_MODE": "1",
                    "NEXUS_TEST_DATA_DIR": str(tmp_root),
                    "NEXUS_AUTH_DIR": str(tmp_root / "auth"),
                    "NEXUS_LOG_DIR": str(tmp_root / "logs"),
                    "NEXUS_VAULT_DIR": str(tmp_root / "vault"),
                    "NEXUS_VAULT_DB": str(tmp_root / "vault" / "vault.db"),
                    "NEXUS_MEMORY_FILE": str(tmp_root / "memory" / "memory.json"),
                    "NEXUS_SCHEDULE_DB": str(tmp_root / "schedule" / "schedule.db"),
                },
                clear=False,
            ):
                from importlib import import_module
                _sentinel = object()
                prev_server_mod = sys.modules.get("server.server", _sentinel)
                prev_server_pkg = sys.modules.get("server", _sentinel)
                try:
                    sys.modules.pop("server.server", None)
                    if prev_server_pkg is not _sentinel and hasattr(prev_server_pkg, "server"):
                        delattr(prev_server_pkg, "server")
                    server_mod = import_module("server.server")
                    client = server_mod.app.test_client()
                    res = client.post("/api/pc/action", json={"action": "click", "x": 100, "y": 100})
                    self.assertIn(res.status_code, [401, 403])
                finally:
                    if prev_server_mod is _sentinel:
                        sys.modules.pop("server.server", None)
                        if prev_server_pkg is not _sentinel and hasattr(prev_server_pkg, "server"):
                            delattr(prev_server_pkg, "server")
                    else:
                        sys.modules["server.server"] = prev_server_mod
                        if prev_server_pkg is not _sentinel:
                            setattr(prev_server_pkg, "server", prev_server_mod)


if __name__ == "__main__":
    unittest.main()
