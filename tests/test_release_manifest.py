"""
Unit tests for NEXUS Release Manifest and Validator
Phase 3.3 — Controlled Deployment Remediation & Packaging Hardening (DEP-M03)
"""

import os
import sys
import json
import tempfile
import unittest
import subprocess
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.validate_release_manifest import (
    load_manifest,
    validate_manifest_syntax_and_rules,
    validate_target_directory,
    is_traversal,
    is_absolute_path,
    matches_pattern
)


class TestReleaseManifest(unittest.TestCase):
    """Test suite for release manifest validation logic and rules."""

    def setUp(self):
        self.manifest_path = PROJECT_ROOT / "packaging" / "release_manifest.json"

    def test_actual_manifest_validity(self):
        """Verify the actual repository packaging/release_manifest.json is valid."""
        self.assertTrue(self.manifest_path.is_file(), f"Manifest file missing: {self.manifest_path}")
        manifest = load_manifest(str(self.manifest_path))
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertTrue(is_valid, f"Actual manifest failed validation: {errors}")
        self.assertEqual(len(errors), 0)
        self.assertEqual(manifest.get("package_name"), "NEXUS")
        self.assertEqual(manifest.get("version"), "1.0.0-rc1")

    def test_missing_required_fields(self):
        """Verify validator flags missing required fields."""
        incomplete = {
            "manifest_version": "1.0.0",
            "package_name": "NEXUS"
        }
        is_valid, errors = validate_manifest_syntax_and_rules(incomplete)
        self.assertFalse(is_valid)
        self.assertTrue(any("allowed_directories" in e for e in errors))

    def test_reject_path_traversal(self):
        """Verify validator flags path traversal attempts."""
        manifest = load_manifest(str(self.manifest_path))
        manifest["allowed_directories"].append("../evil_dir")
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertFalse(is_valid)
        self.assertTrue(any("Directory traversal" in e for e in errors))

    def test_reject_absolute_paths_windows(self):
        """Verify validator flags Windows absolute paths."""
        manifest = load_manifest(str(self.manifest_path))
        manifest["allowed_directories"].append(r"C:\Windows\System32")
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertFalse(is_valid)
        self.assertTrue(any("Absolute path" in e for e in errors))

    def test_reject_absolute_paths_posix(self):
        """Verify validator flags POSIX absolute paths."""
        manifest = load_manifest(str(self.manifest_path))
        manifest["allowed_directories"].append("/usr/local/bin")
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertFalse(is_valid)
        self.assertTrue(any("Absolute path" in e for e in errors))

    def test_reject_forbidden_pattern_in_allowed_files(self):
        """Verify validator flags forbidden file types placed in allowed_root_files."""
        manifest = load_manifest(str(self.manifest_path))
        manifest["allowed_root_files"].append("dangerous_release.apk")
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertFalse(is_valid)
        self.assertTrue(any("violates forbidden pattern" in e for e in errors))

    def test_reject_env_in_allowed_files(self):
        """Verify validator flags .env file in allowed_root_files."""
        manifest = load_manifest(str(self.manifest_path))
        manifest["allowed_root_files"].append(".env")
        is_valid, errors = validate_manifest_syntax_and_rules(manifest)
        self.assertFalse(is_valid)
        self.assertTrue(any("violates forbidden pattern" in e for e in errors))

    def test_target_directory_clean(self):
        """Verify a clean directory structure passes target validation."""
        manifest = load_manifest(str(self.manifest_path))
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create valid allowed files and directories
            Path(tmpdir, "Launch_NEXUS_App.bat").write_text("@echo off", encoding="utf-8")
            Path(tmpdir, "requirements.txt").write_text("flask>=2.0.0", encoding="utf-8")
            Path(tmpdir, ".env.example").write_text("HOST=127.0.0.1", encoding="utf-8")
            core_dir = Path(tmpdir, "core")
            core_dir.mkdir()
            Path(core_dir, "assistant.py").write_text("# core", encoding="utf-8")

            is_valid, violations = validate_target_directory(manifest, tmpdir)
            self.assertTrue(is_valid, f"Clean directory failed validation: {violations}")
            self.assertEqual(len(violations), 0)

    def test_target_directory_detects_forbidden_apk(self):
        """Verify validator detects an APK in candidate release directory."""
        manifest = load_manifest(str(self.manifest_path))
        with tempfile.TemporaryDirectory() as tmpdir:
            Path(tmpdir, "Launch_NEXUS_App.bat").write_text("@echo off", encoding="utf-8")
            Path(tmpdir, "NEXUS_debug.apk").write_text("fake-apk", encoding="utf-8")

            is_valid, violations = validate_target_directory(manifest, tmpdir)
            self.assertFalse(is_valid)
            self.assertTrue(any("*.apk" in v for v in violations))

    def test_target_directory_detects_forbidden_env(self):
        """Verify validator detects .env credential file in candidate directory."""
        manifest = load_manifest(str(self.manifest_path))
        with tempfile.TemporaryDirectory() as tmpdir:
            Path(tmpdir, "Launch_NEXUS_App.bat").write_text("@echo off", encoding="utf-8")
            Path(tmpdir, ".env").write_text("SECRET_KEY=12345", encoding="utf-8")

            is_valid, violations = validate_target_directory(manifest, tmpdir)
            self.assertFalse(is_valid)
            self.assertTrue(any(".env" in v for v in violations))

    def test_target_directory_detects_root_test_script(self):
        """Verify validator detects loose root test scripts (e.g. test_temp.py)."""
        manifest = load_manifest(str(self.manifest_path))
        with tempfile.TemporaryDirectory() as tmpdir:
            Path(tmpdir, "Launch_NEXUS_App.bat").write_text("@echo off", encoding="utf-8")
            Path(tmpdir, "test_quick_check.py").write_text("print('test')", encoding="utf-8")

            is_valid, violations = validate_target_directory(manifest, tmpdir)
            self.assertFalse(is_valid)
            self.assertTrue(any("test_*.py" in v for v in violations))

    def test_cli_execution_success(self):
        """Verify CLI execution on valid manifest returns exit code 0."""
        cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / "validate_release_manifest.py"), str(self.manifest_path), "--json-output"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"CLI failed: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertEqual(data.get("overall_status"), "PASSED")
        self.assertTrue(data.get("manifest_valid"))

    def test_cli_execution_invalid_file(self):
        """Verify CLI execution on non-existent file returns exit code 1."""
        cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / "validate_release_manifest.py"), "non_existent_manifest.json"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)


if __name__ == "__main__":
    unittest.main()
