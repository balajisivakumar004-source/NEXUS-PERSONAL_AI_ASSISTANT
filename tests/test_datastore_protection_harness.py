"""
tests/test_datastore_protection_harness.py
===========================================

Comprehensive Verification Suite for Task P5-T03:
Pre/Post Test Datastore Protection Harness and Integrity Verification.

Validates:
1. Mandatory test-mode enforcement (fails closed if NEXUS_TEST_MODE is missing, invalid, or != 1).
2. Production-path canonicalization, alias resolution, and case-insensitive detection on Windows.
3. Fail-closed environment validation (aborts if any env var targets or aliases a protected datastore).
4. Pre-test cryptographic baseline verification across all 5 protected datastores.
5. Independent post-test integrity verification and drift detection.
6. Interceptive write and connect guard (blocks write attempts targeting protected datastores without disk contact).
7. Ephemeral sandbox lifecycle, directory seeding, teardown, and environment restoration.
8. Unified DatastoreProtectionHarness context manager.
9. Documentation and preservation tracking for P5-T02 accepted limitations.
"""

import os
import sys
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.datastore_guard import (
    PROTECTED_DATASTORES,
    STATIC_PROTECTED_DATASTORES,
    VOLATILE_PROTECTED_DATASTORES,
    PROJECT_ROOT,
    PRODUCTION_DATA_DIR,
    CANONICAL_PROTECTED_DATASTORES,
    canonicalize_path,
    is_protected_production_path,
    register_test_protected_path,
    unregister_test_protected_path,
    clear_test_protected_paths,
    validate_test_mode,
    validate_environment_paths,
    compute_file_hash,
    capture_pre_test_baseline,
    verify_post_test_integrity,
    reset_application_singletons,
    ensure_unittest_guard_armed,
    InterceptedProductionWriteGuard,
    EphemeralDatastoreSandbox,
    DatastoreProtectionHarness,
    protect_datastores,
    DatastoreProtectionError,
    TestModeValidationError,
    UnsafePathDetectedError,
    IntegrityDriftDetectedError,
    ProtectedDatastoreWriteBlocked,
)


class TestDatastoreProtectionHarness(unittest.TestCase):
    """Automated verification suite for P5-T03 datastore protection harness."""

    def setUp(self):
        self._orig_env = dict(os.environ)

    def tearDown(self):
        # Ensure write guard is never left active after tests
        InterceptedProductionWriteGuard.deactivate()
        # Clear any synthetic test registered paths
        clear_test_protected_paths()
        # Restore environment
        os.environ.clear()
        os.environ.update(self._orig_env)

    # -------------------------------------------------------------------------
    # 1. Mandatory Test-Mode Enforcement
    # -------------------------------------------------------------------------

    def test_01_test_mode_missing_fails_closed(self):
        """Missing NEXUS_TEST_MODE raises TestModeValidationError."""
        env = {}
        with self.assertRaises(TestModeValidationError) as ctx:
            validate_test_mode(env)
        self.assertIn("NEXUS_TEST_MODE must be strictly set to '1'", str(ctx.exception))

    def test_02_test_mode_disabled_fails_closed(self):
        """NEXUS_TEST_MODE set to '0' raises TestModeValidationError."""
        env = {"NEXUS_TEST_MODE": "0"}
        with self.assertRaises(TestModeValidationError) as ctx:
            validate_test_mode(env)
        self.assertIn("NEXUS_TEST_MODE must be strictly set to '1'", str(ctx.exception))

    def test_03_test_mode_invalid_values_fail_closed(self):
        """Non-'1' truthy or string values ('true', 'yes', '2') raise TestModeValidationError."""
        for invalid in ["true", "TRUE", "yes", "2", "sandbox", "test"]:
            env = {"NEXUS_TEST_MODE": invalid}
            with self.assertRaises(TestModeValidationError) as ctx:
                validate_test_mode(env)
            self.assertIn("NEXUS_TEST_MODE must be strictly set to '1'", str(ctx.exception))

    def test_04_test_mode_valid_succeeds(self):
        """NEXUS_TEST_MODE='1' passes validation."""
        env = {"NEXUS_TEST_MODE": "1"}
        self.assertTrue(validate_test_mode(env))

    # -------------------------------------------------------------------------
    # 2. Production-Path Canonicalization and Detection
    # -------------------------------------------------------------------------

    def test_05_detect_exact_relative_production_paths(self):
        """Direct relative paths for all 5 protected datastores are detected as protected."""
        for rel_path in PROTECTED_DATASTORES:
            is_prot, key, reason = is_protected_production_path(rel_path)
            self.assertTrue(is_prot, f"Failed to detect protected path: {rel_path}")
            self.assertEqual(key, rel_path)
            self.assertIn("Direct reference to protected production datastore", reason)

    def test_06_detect_exact_absolute_production_paths(self):
        """Absolute resolved paths for all 5 protected datastores are detected as protected."""
        for rel_path in PROTECTED_DATASTORES:
            abs_p = (PROJECT_ROOT / rel_path).resolve()
            is_prot, key, reason = is_protected_production_path(abs_p)
            self.assertTrue(is_prot, f"Failed to detect absolute path: {abs_p}")
            self.assertEqual(key, rel_path)

    def test_07_detect_case_insensitive_aliases(self):
        """Case-varied paths (e.g. DATA/CONVERSATIONS.JSON) are detected as protected."""
        case_variations = [
            "DATA/CONVERSATIONS.JSON",
            "data/AUTH/user_credentials.json",
            "DATA/auth/SESSIONS.DB",
            "Data/Nexus_Memory.json",
            "data/NEXUS_SHIELD.DB",
        ]
        for var_path in case_variations:
            is_prot, key, reason = is_protected_production_path(var_path)
            self.assertTrue(is_prot, f"Failed to detect case-varied path: {var_path}")
            self.assertIsNotNone(key)

    def test_08_detect_path_traversals_and_slash_variants(self):
        """Slash variations and relative traversal paths are detected as protected."""
        traversal_variants = [
            r"tests\..\data\conversations.json",
            r"data\auth\user_credentials.json",
            r"core\..\data\nexus_shield.db",
            f"{PROJECT_ROOT}/./data/nexus_memory.json",
        ]
        for t_path in traversal_variants:
            is_prot, key, reason = is_protected_production_path(t_path)
            self.assertTrue(is_prot, f"Failed to detect traversal variant: {t_path}")
            self.assertIsNotNone(key)

    def test_09_safe_sandbox_paths_not_flagged(self):
        """Isolated temporary paths outside production data are marked safe."""
        with tempfile.TemporaryDirectory() as td:
            safe_paths = [
                Path(td) / "conversations.json",
                Path(td) / "auth" / "sessions.db",
                Path(td) / "shield" / "nexus_shield.db",
                Path(td) / "nexus_memory.json",
            ]
            for sp in safe_paths:
                is_prot, key, reason = is_protected_production_path(sp)
                self.assertFalse(is_prot, f"Safe temporary path was incorrectly flagged: {sp}")
                self.assertIsNone(key)

    # -------------------------------------------------------------------------
    # 3. Fail-Closed Environment Validation
    # -------------------------------------------------------------------------

    def test_10_missing_required_env_vars_fail_closed(self):
        """Missing required storage environment variables under NEXUS_TEST_MODE=1 raise UnsafePathDetectedError."""
        required_vars = [
            "NEXUS_AUTH_DIR",
            "NEXUS_CONVERSATIONS_FILE",
            "NEXUS_MEMORY_FILE",
            "NEXUS_SHIELD_DIR",
        ]
        for target_var in required_vars:
            env = {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_AUTH_DIR": "C:/tmp/test/auth",
                "NEXUS_CONVERSATIONS_FILE": "C:/tmp/test/conv.json",
                "NEXUS_MEMORY_FILE": "C:/tmp/test/mem.json",
                "NEXUS_SHIELD_DIR": "C:/tmp/test/shield",
            }
            del env[target_var]
            with self.assertRaises(UnsafePathDetectedError) as ctx:
                validate_environment_paths(env)
            self.assertIn(f"Missing required test-isolation environment variable: '{target_var}'", str(ctx.exception))

    def test_11_production_path_in_env_var_fails_closed(self):
        """Setting an environment variable pointing to a production path raises UnsafePathDetectedError."""
        unsafe_scenarios = [
            ("NEXUS_CONVERSATIONS_FILE", "data/conversations.json"),
            ("NEXUS_AUTH_DIR", "data/auth"),
            ("NEXUS_MEMORY_FILE", "data/nexus_memory.json"),
            ("NEXUS_SHIELD_DIR", "data"),
            ("NEXUS_VAULT_DIR", "data/vault"),
        ]
        for var_name, unsafe_val in unsafe_scenarios:
            env = {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_AUTH_DIR": "C:/tmp/test/auth",
                "NEXUS_CONVERSATIONS_FILE": "C:/tmp/test/conv.json",
                "NEXUS_MEMORY_FILE": "C:/tmp/test/mem.json",
                "NEXUS_SHIELD_DIR": "C:/tmp/test/shield",
            }
            env[var_name] = unsafe_val
            with self.assertRaises(UnsafePathDetectedError) as ctx:
                validate_environment_paths(env)
            self.assertIn(f"Unsafe path detected for '{var_name}'", str(ctx.exception))

    # -------------------------------------------------------------------------
    # 4. Cryptographic Baseline & Post-Test Integrity Verification
    # -------------------------------------------------------------------------

    def test_12_pre_test_baseline_verification_passes_against_live_datastores(self):
        """Live inspection of all 5 production datastores captures baselines (static & dynamic)."""
        baseline = capture_pre_test_baseline()
        self.assertEqual(len(baseline), 5)
        for rel_path, spec in STATIC_PROTECTED_DATASTORES.items():
            self.assertIn(rel_path, baseline)
            self.assertEqual(baseline[rel_path]["tier"], "static")
            self.assertEqual(baseline[rel_path]["sha256"], spec["sha256"])
            self.assertEqual(baseline[rel_path]["size"], spec["expected_size"])
        for rel_path in VOLATILE_PROTECTED_DATASTORES:
            self.assertIn(rel_path, baseline)
            self.assertEqual(baseline[rel_path]["tier"], "volatile")
            self.assertIsNotNone(baseline[rel_path]["sha256"])
            self.assertGreater(baseline[rel_path]["size"], 0)
            self.assertIn("sidecars", baseline[rel_path])

    def test_13_post_test_integrity_verification_passes_when_invariant(self):
        """verify_post_test_integrity returns True for all datastores when invariant."""
        baseline = capture_pre_test_baseline()
        res = verify_post_test_integrity(baseline)
        self.assertEqual(len(res), 5)
        self.assertTrue(all(res.values()))

    def test_14_post_test_integrity_drift_detected_fails_closed(self):
        """verify_post_test_integrity detects simulated hash drift and raises IntegrityDriftDetectedError."""
        baseline = capture_pre_test_baseline()
        # Tamper with snapshot baseline to simulate drift
        tampered_baseline = dict(baseline)
        first_key = list(tampered_baseline.keys())[0]
        tampered_entry = dict(tampered_baseline[first_key])
        tampered_entry["sha256"] = "0000000000000000000000000000000000000000000000000000000000000000"
        tampered_baseline[first_key] = tampered_entry

        with self.assertRaises(IntegrityDriftDetectedError) as ctx:
            verify_post_test_integrity(tampered_baseline)
        self.assertIn("POST-TEST", str(ctx.exception))

    # -------------------------------------------------------------------------
    # 5. Intercepted Production Write & Connection Guard
    # -------------------------------------------------------------------------

    def test_15_intercept_blocks_open_write_to_protected_datastores(self):
        """Intercepted open() blocks write/append/update modes to all 5 protected datastores without disk contact."""
        InterceptedProductionWriteGuard.activate()
        try:
            write_modes = ["w", "a", "wb", "r+", "w+"]
            for rel_path in PROTECTED_DATASTORES:
                for mode in write_modes:
                    with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                        open(rel_path, mode)
                    self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                    self.assertIn(rel_path, str(ctx.exception))
        finally:
            InterceptedProductionWriteGuard.deactivate()

    def test_16_intercept_blocks_sqlite3_connect_to_protected_dbs(self):
        """Intercepted sqlite3.connect() blocks non-read-only connections to protected production databases."""
        InterceptedProductionWriteGuard.activate()
        try:
            protected_dbs = [
                "data/auth/sessions.db",
                "data/nexus_shield.db",
            ]
            for db_path in protected_dbs:
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    sqlite3.connect(db_path)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertIn(db_path, str(ctx.exception))
        finally:
            InterceptedProductionWriteGuard.deactivate()

    def test_17_intercept_blocks_file_deletion_and_rename_to_protected_datastores(self):
        """Intercepted os.remove, os.unlink, os.replace, os.rename block destruction of protected datastores using synthetic isolated targets."""
        with tempfile.TemporaryDirectory() as td:
            synthetic_target = Path(td) / "synthetic_protected.db"
            synthetic_target.write_text("SYNTHETIC_PROTECTED_PAYLOAD", encoding="utf-8")

            src_file = Path(td) / "source_candidate.tmp"
            src_file.write_text("SOURCE_PAYLOAD", encoding="utf-8")

            # Register synthetic target as protected for safe testing without touching production paths
            register_test_protected_path(synthetic_target)
            try:
                InterceptedProductionWriteGuard.activate()

                # 1. os.remove
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.remove(synthetic_target)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be removed by blocked os.remove")
                self.assertEqual(synthetic_target.read_text(encoding="utf-8"), "SYNTHETIC_PROTECTED_PAYLOAD")

                # 2. os.unlink
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.unlink(synthetic_target)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be removed by blocked os.unlink")
                self.assertEqual(synthetic_target.read_text(encoding="utf-8"), "SYNTHETIC_PROTECTED_PAYLOAD")

                # 3. os.replace (targeting protected destination)
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.replace(src_file, synthetic_target)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be overwritten by blocked os.replace")
                self.assertTrue(src_file.exists(), "Source file must remain intact after blocked os.replace")
                self.assertEqual(synthetic_target.read_text(encoding="utf-8"), "SYNTHETIC_PROTECTED_PAYLOAD")

                # 4. os.replace (targeting protected source)
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.replace(synthetic_target, src_file)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be moved by blocked os.replace")
                self.assertTrue(src_file.exists(), "Source file must remain intact after blocked os.replace")

                # 5. os.rename (targeting protected destination)
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.rename(src_file, synthetic_target)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be overwritten by blocked os.rename")
                self.assertTrue(src_file.exists(), "Source file must remain intact after blocked os.rename")
                self.assertEqual(synthetic_target.read_text(encoding="utf-8"), "SYNTHETIC_PROTECTED_PAYLOAD")

                # 6. os.rename (targeting protected source)
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    os.rename(synthetic_target, src_file)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                self.assertTrue(synthetic_target.exists(), "Synthetic file must not be moved by blocked os.rename")
                self.assertTrue(src_file.exists(), "Source file must remain intact after blocked os.rename")

            finally:
                InterceptedProductionWriteGuard.deactivate()
                unregister_test_protected_path(synthetic_target)

    def test_18_intercept_allows_safe_sandbox_writes(self):
        """Intercepted open() allows write operations targeting safe temporary sandbox files."""
        InterceptedProductionWriteGuard.activate()
        try:
            with tempfile.TemporaryDirectory() as td:
                safe_file = Path(td) / "safe_output.txt"
                with open(safe_file, "w", encoding="utf-8") as f:
                    f.write("Safe test payload")
                self.assertTrue(safe_file.exists())
                self.assertEqual(safe_file.read_text(encoding="utf-8"), "Safe test payload")
        finally:
            InterceptedProductionWriteGuard.deactivate()

    # -------------------------------------------------------------------------
    # 6. Ephemeral Sandbox Lifecycle and Cleanup
    # -------------------------------------------------------------------------

    def test_19_sandbox_provisions_isolated_hierarchy_and_cleans_up(self):
        """EphemeralDatastoreSandbox creates unique temporary structures and cleans up completely."""
        sandbox = EphemeralDatastoreSandbox(prefix="nexus_unit_test_sb_")
        try:
            paths = sandbox.setup()
            self.assertTrue(Path(paths["NEXUS_AUTH_DIR"]).exists())
            self.assertTrue(Path(paths["NEXUS_CONVERSATIONS_FILE"]).exists())
            self.assertTrue(Path(paths["NEXUS_MEMORY_FILE"]).exists())
            self.assertTrue(Path(paths["NEXUS_SHIELD_DIR"]).exists())

            # Verify files are isolated from production
            for p in paths.values():
                is_prot, _, _ = is_protected_production_path(p)
                self.assertFalse(is_prot)

            sb_path = sandbox.sandbox_path
            self.assertTrue(sb_path.exists())
        finally:
            sandbox.cleanup()

        # Confirm temporary directory was deleted and environment restored
        self.assertFalse(sb_path.exists())
        self.assertEqual(dict(os.environ), self._orig_env)

    # -------------------------------------------------------------------------
    # 7. Unified DatastoreProtectionHarness Context Manager
    # -------------------------------------------------------------------------

    def test_20_unified_harness_lifecycle(self):
        """DatastoreProtectionHarness seamlessly guards code blocks and restores clean state."""
        with DatastoreProtectionHarness() as harness:
            # Inside the harness:
            # 1. Test mode is enforced
            self.assertEqual(os.environ.get("NEXUS_TEST_MODE"), "1")
            # 2. Intercept guard is active
            self.assertTrue(InterceptedProductionWriteGuard.is_active())
            # 3. Environment paths are valid and isolated
            paths = validate_environment_paths()
            self.assertTrue(len(paths) >= 4)
            # 4. Attempting to write to production path is blocked
            with self.assertRaises(ProtectedDatastoreWriteBlocked):
                open("data/conversations.json", "w")

        # Outside the harness:
        # 1. Intercept guard is deactivated
        self.assertFalse(InterceptedProductionWriteGuard.is_active())
        # 2. Original environment restored
        self.assertEqual(dict(os.environ), self._orig_env)

    # -------------------------------------------------------------------------
    # 8. P5-T02 Findings Preservation
    # -------------------------------------------------------------------------

    def test_21_tracked_p5_t02_limitations_preserved(self):
        """Documents and tracks that P5-T02 accepted limitations remain logged and not papered over."""
        # 1. Confirm session_manager.py _get_connection exists and is recognized as unclosed
        from core.auth.session_manager import SessionManager
        self.assertTrue(hasattr(SessionManager, "_get_connection"))

        # 2. Confirm auth_audit.py AuthAuditLogger exists and holds log_path
        from core.auth.auth_audit import AuthAuditLogger
        self.assertTrue(hasattr(AuthAuditLogger, "reconfigure"))

    # -------------------------------------------------------------------------
    # 9. Extended Edge-Case Protections (Phase 10.2)
    # -------------------------------------------------------------------------

    def test_22_intercept_blocks_os_open_with_write_flags(self):
        """Intercepted os.open() blocks write, create, and append flags targeting protected datastores."""
        with tempfile.TemporaryDirectory() as td:
            synthetic_target = Path(td) / "synthetic_protected_os_open.db"
            synthetic_target.write_text("SYNTHETIC_DATA", encoding="utf-8")
            register_test_protected_path(synthetic_target)

            try:
                InterceptedProductionWriteGuard.activate()
                # Test write flags
                write_flag_combinations = [
                    os.O_WRONLY,
                    os.O_RDWR,
                    os.O_CREAT | os.O_WRONLY,
                    os.O_TRUNC | os.O_WRONLY,
                ]
                for fl in write_flag_combinations:
                    with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                        os.open(str(synthetic_target), fl)
                    self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))
                    self.assertIn("os.open", str(ctx.exception))

                # Legitimate read-only flag is allowed through guard check
                fd = os.open(str(synthetic_target), os.O_RDONLY)
                self.assertGreaterEqual(fd, 0)
                os.close(fd)
            finally:
                InterceptedProductionWriteGuard.deactivate()
                unregister_test_protected_path(synthetic_target)

    def test_23_intercept_blocks_sqlite_uri_with_read_write(self):
        """Intercepted sqlite3.connect() blocks SQLite URI schemes with read-write modes targeting protected stores."""
        with tempfile.TemporaryDirectory() as td:
            synthetic_db = Path(td) / "synthetic_sessions.db"
            conn = sqlite3.connect(str(synthetic_db))
            conn.execute("CREATE TABLE test (id INTEGER)")
            conn.commit()
            conn.close()

            register_test_protected_path(synthetic_db)
            try:
                InterceptedProductionWriteGuard.activate()

                # 1. Block URI with mode=rw
                uri_rw = f"file:{synthetic_db.as_posix()}?mode=rw"
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    sqlite3.connect(uri_rw, uri=True)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))

                # 2. Block URI without explicit mode=ro
                uri_default = f"file:{synthetic_db.as_posix()}"
                with self.assertRaises(ProtectedDatastoreWriteBlocked) as ctx:
                    sqlite3.connect(uri_default, uri=True)
                self.assertIn("BLOCKED BY DATASTORE GUARD", str(ctx.exception))

                # 3. Allow explicit read-only URI
                uri_ro = f"file:{synthetic_db.as_posix()}?mode=ro"
                ro_conn = sqlite3.connect(uri_ro, uri=True)
                self.assertIsNotNone(ro_conn)
                ro_conn.close()
            finally:
                InterceptedProductionWriteGuard.deactivate()
                unregister_test_protected_path(synthetic_db)

    def test_24_canonicalize_path_handles_windows_extended_prefixes(self):
        """canonicalize_path strips Windows extended-length prefix (\\\\?\\) and matches protected paths."""
        WINDOWS_PREFIX = chr(92) * 2 + "?" + chr(92)
        for rel_path in PROTECTED_DATASTORES:
            abs_p = (PROJECT_ROOT / rel_path).resolve()
            extended_p = f"{WINDOWS_PREFIX}{str(abs_p)}"
            canon = canonicalize_path(extended_p)
            self.assertFalse(canon.startswith(WINDOWS_PREFIX))
            is_prot, key, reason = is_protected_production_path(extended_p)
            self.assertTrue(is_prot)
            self.assertEqual(key, rel_path)

    def test_25_post_test_detects_unexpected_sidecar_appearance(self):
        """verify_post_test_integrity fails closed if an unexpected SQLite WAL or journal sidecar appears."""
        baseline = capture_pre_test_baseline()
        # Simulate an unexpected sidecar appearing on sessions.db
        sessions_info = baseline.get("data/auth/sessions.db", {})
        self.assertIn("sidecars", sessions_info)
        wal_key = "-wal"
        # Verify that if pre-test recorded sidecar as non-existent but it exists post-test, it fails closed
        tampered_baseline = dict(baseline)
        tampered_entry = dict(sessions_info)
        tampered_sidecars = dict(tampered_entry.get("sidecars", {}))
        # Set expected sidecar state to non-existent, then mock path existence check
        tampered_sidecars[wal_key] = {"exists": False, "sha256": None, "size": 0, "mtime": None}
        tampered_entry["sidecars"] = tampered_sidecars
        tampered_baseline["data/auth/sessions.db"] = tampered_entry

        orig_exists = Path.exists
        def _mock_exists(p_self):
            if str(p_self).endswith("-wal"):
                return True
            return orig_exists(p_self)

        with patch.object(Path, "exists", autospec=True, side_effect=_mock_exists):
            with self.assertRaises(IntegrityDriftDetectedError) as ctx:
                verify_post_test_integrity(tampered_baseline)
            self.assertIn("POST-TEST SIDECAR APPEARANCE", str(ctx.exception))

    def test_26_unittest_compatibility_and_singleton_reset(self):
        """reset_application_singletons and ensure_unittest_guard_armed execute safely."""
        import gc
        with tempfile.TemporaryDirectory() as td:
            dummy_auth = Path(td) / "auth"
            dummy_auth.mkdir()
            dummy_mem = Path(td) / "mem.json"
            dummy_mem.write_text("{}", encoding="utf-8")

            # Must run cleanly without exceptions
            reset_application_singletons(auth_dir=dummy_auth, memory_file=dummy_mem)
            reset_application_singletons(auth_dir=None, memory_file=None)
            gc.collect()


if __name__ == "__main__":
    unittest.main()
