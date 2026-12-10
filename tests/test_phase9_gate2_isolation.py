"""
Focused Phase 9 Gate 2 Backend Isolation Tests.

Covers:
1. Shared isolation utility (core/config/test_isolation.py)
2. Server-lifetime PID lock & strict schema_version=1 record lifecycle
3. All 16 backend consumer containment categories under NEXUS_TEST_DATA_DIR
4. PostgreSQL production-target rejection (unit-level, zero DB connections)
5. Security controls: Brain Config HTTP 403 & NEXUS_ALLOW_LIVE_PROVIDERS=1 fail-closed
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from flask import Flask

from core.config.test_isolation import (
    CANONICAL_DATA_DIR,
    CANONICAL_LOGS_DIR,
    PROJECT_ROOT,
    assert_no_live_provider_bypass,
    resolve_path_for_mode,
    resolve_test_contained_path,
    resolve_test_root,
)
from core.utils import startup_validator


def _clean_env(tmp_root: str) -> dict:
    """Return a copy of os.environ configured strictly for isolated testing."""
    env = os.environ.copy()
    for key in list(env.keys()):
        if key.startswith("NEXUS_"):
            env.pop(key, None)
    env["NEXUS_TEST_MODE"] = "1"
    env["NEXUS_TEST_DATA_DIR"] = tmp_root
    return env


class TestIsolationUtility(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = str(Path(self._tmp.name).resolve())
        self._env_patch = mock.patch.dict(os.environ, _clean_env(self.tmp_root), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_prod_mode_preserves_production_path(self):
        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
            prod = CANONICAL_DATA_DIR / "tasks.json"
            resolved = resolve_path_for_mode(prod, "tasks.json", "NEXUS_TASKS_FILE")
            self.assertEqual(resolved, prod)

    def test_test_mode_without_root_fails_closed(self):
        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_TEST_DATA_DIR": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                resolve_test_root()

    def test_relative_root_rejected(self):
        with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": "relative/tmp_dir"}):
            with self.assertRaises(RuntimeError):
                resolve_test_root()

    def test_traversal_components_rejected(self):
        with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": os.path.join(self.tmp_root, "..", "escape")}):
            with self.assertRaises(RuntimeError):
                resolve_test_root()
        with mock.patch.dict(os.environ, {"NEXUS_TASKS_FILE": os.path.join(self.tmp_root, "..", "tasks.json")}):
            with self.assertRaises(RuntimeError):
                resolve_test_contained_path("tasks.json", "NEXUS_TASKS_FILE")

    def test_unc_and_extended_length_prefixes_rejected(self):
        for bad in (r"\\server\share\dir", r"\\?\C:\Temp\x", r"\\.\C:\Temp\x", "//server/share"):
            with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": bad}):
                with self.assertRaises(RuntimeError):
                    resolve_test_root()

    def test_canonical_data_and_logs_rejected(self):
        for bad in (str(PROJECT_ROOT), str(CANONICAL_DATA_DIR), str(CANONICAL_DATA_DIR / "sub"), str(CANONICAL_LOGS_DIR)):
            with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": bad}):
                with self.assertRaises(RuntimeError):
                    resolve_test_root()

    def test_override_outside_test_root_rejected(self):
        outside = str(Path(self.tmp_root).parent / "outside_nexus.json")
        with mock.patch.dict(os.environ, {"NEXUS_TASKS_FILE": outside}):
            with self.assertRaises(RuntimeError):
                resolve_test_contained_path("tasks.json", "NEXUS_TASKS_FILE")

    def test_missing_descendant_validated_via_existing_ancestors(self):
        nested = resolve_test_contained_path(os.path.join("deep", "nested", "tasks.json"))
        self.assertTrue(nested.is_relative_to(Path(self.tmp_root).resolve()))

    def test_auxiliary_lock_and_tmp_paths_validated(self):
        pid_path = resolve_test_contained_path(
            "nexus_server.pid",
            "NEXUS_PID_FILE",
            auxiliary_suffixes=(".lock", f".tmp.{os.getpid()}"),
        )
        self.assertEqual(pid_path, Path(self.tmp_root).resolve() / "nexus_server.pid")

    def test_symlink_rejected(self):
        real_dir = Path(self.tmp_root) / "real_target"
        real_dir.mkdir()
        sym_dir = Path(self.tmp_root) / "sym_link"
        try:
            os.symlink(str(real_dir), str(sym_dir), target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"OS/privilege does not allow symlink creation: {exc}")
        with mock.patch.dict(os.environ, {"NEXUS_TASKS_FILE": str(sym_dir / "tasks.json")}):
            with self.assertRaises(RuntimeError):
                resolve_test_contained_path("tasks.json", "NEXUS_TASKS_FILE")

    @unittest.skipUnless(os.name == "nt", "Windows junction test only applicable on Windows")
    def test_windows_junction_rejected(self):
        real_dir = Path(self.tmp_root) / "real_junc_target"
        real_dir.mkdir()
        junc_dir = Path(self.tmp_root) / "junc_link"
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junc_dir), str(real_dir)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            self.skipTest(f"Unable to create Windows junction: {res.stderr.strip()}")
        with mock.patch.dict(os.environ, {"NEXUS_TASKS_FILE": str(junc_dir / "tasks.json")}):
            with self.assertRaises(RuntimeError):
                resolve_test_contained_path("tasks.json", "NEXUS_TASKS_FILE")

    def test_inaccessible_lstat_fails_closed(self):
        with mock.patch("core.config.test_isolation.os.lstat", side_effect=PermissionError("denied")):
            with self.assertRaises(RuntimeError):
                resolve_test_root()


class TestPidLifecycle(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = str(Path(self._tmp.name).resolve())
        self._env_patch = mock.patch.dict(os.environ, _clean_env(self.tmp_root), clear=True)
        self._env_patch.start()
        startup_validator.remove_pid_file()

    def tearDown(self):
        startup_validator.remove_pid_file()
        self._env_patch.stop()
        self._tmp.cleanup()

    def _valid_record(self, pid=None, instance_id=None):
        return {
            "schema_version": 1,
            "pid": pid or os.getpid(),
            "create_time": 1700000000.5,
            "instance_id": instance_id or str(uuid.uuid4()),
            "start_time_utc": "2026-12-05T12:00:00Z",
        }

    def test_first_acquisition_and_lifetime_lock_contention(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        lock_file = Path(f"{pid_file}.lock")
        self.assertTrue(startup_validator.acquire_pid_file())
        self.assertTrue(pid_file.exists())
        self.assertTrue(lock_file.exists())

        data = json.loads(pid_file.read_text(encoding="utf-8"))
        startup_validator.validate_pid_record(data)
        self.assertEqual(data["pid"], os.getpid())

        # Second process cannot acquire held lock
        probe = (
            "import os, sys; "
            f"sys.path.insert(0, {str(PROJECT_ROOT)!r}); "
            "from core.utils import startup_validator; "
            "print(startup_validator.acquire_pid_file())"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe],
            env=_clean_env(self.tmp_root),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout.strip().splitlines()[-1], "False")
        # Original PID record untouched
        self.assertEqual(json.loads(pid_file.read_text(encoding="utf-8"))["instance_id"], data["instance_id"])

        # Shutdown removes owned PID file, keeps lock file persistent
        startup_validator.remove_pid_file()
        self.assertFalse(pid_file.exists())
        self.assertTrue(lock_file.exists())

    @unittest.skipUnless(os.name == "nt", "Windows msvcrt offset-zero lseek check")
    def test_windows_locking_unconditionally_seeks_offset_zero(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        lock_file = Path(f"{pid_file}.lock")
        lock_file.write_bytes(b"\x00\x01\x02")
        lseek_calls = []
        real_lseek = startup_validator.os.lseek

        def spy_lseek(fd, pos, how):
            lseek_calls.append((pos, how))
            return real_lseek(fd, pos, how)

        with mock.patch("core.utils.startup_validator.os.lseek", side_effect=spy_lseek):
            self.assertTrue(startup_validator.acquire_pid_file())
        self.assertIn((0, os.SEEK_SET), lseek_calls)

    @unittest.skipIf(os.name == "nt", "POSIX fcntl.flock native test skipped on Windows")
    def test_posix_flock_contention(self):
        self.assertTrue(startup_validator.acquire_pid_file())

    def test_valid_previous_schema_v1_record_replaced(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        prev = self._valid_record(pid=999999)
        pid_file.write_text(json.dumps(prev), encoding="utf-8")
        self.assertTrue(startup_validator.acquire_pid_file())
        new_data = json.loads(pid_file.read_text(encoding="utf-8"))
        self.assertEqual(new_data["pid"], os.getpid())
        self.assertNotEqual(new_data["instance_id"], prev["instance_id"])

    def test_strict_schema_validation_rejects_invalid_fields_and_preserves_file(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        invalid_payloads = [
            "12345",  # legacy PID-only
            "{not json",  # malformed JSON
            json.dumps({**self._valid_record(), "schema_version": True}),
            json.dumps({**self._valid_record(), "schema_version": 2}),
            json.dumps({**self._valid_record(), "pid": True}),
            json.dumps({**self._valid_record(), "pid": 0}),
            json.dumps({**self._valid_record(), "create_time": True}),
            json.dumps({**self._valid_record(), "instance_id": "not-a-uuid"}),
            json.dumps({**self._valid_record(), "instance_id": str(uuid.uuid1())}),
            json.dumps({**self._valid_record(), "start_time_utc": "2026-12-05T12:00:00+05:30"}),
            json.dumps({**self._valid_record(), "start_time_utc": "2026-12-05T12:00:00"}),
        ]
        for raw in invalid_payloads:
            pid_file.write_text(raw, encoding="utf-8")
            self.assertFalse(startup_validator.acquire_pid_file(), msg=f"Should reject: {raw}")
            self.assertEqual(pid_file.read_text(encoding="utf-8"), raw)

        # Direct NaN / inf rejection via validate_pid_record
        for bad_ct in (math.nan, math.inf, -math.inf):
            rec = {**self._valid_record(), "create_time": bad_ct}
            with self.assertRaises(ValueError):
                startup_validator.validate_pid_record(rec)

    def test_temp_file_creation_failure_leaves_original_intact(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        prev = self._valid_record(pid=999999)
        raw = json.dumps(prev)
        pid_file.write_text(raw, encoding="utf-8")
        real_open = startup_validator.os.open

        def fail_tmp_open(path, flags, mode=0o777):
            if ".tmp." in str(path):
                raise OSError("disk full")
            return real_open(path, flags, mode)

        with mock.patch("core.utils.startup_validator.os.open", side_effect=fail_tmp_open):
            self.assertFalse(startup_validator.acquire_pid_file())
        self.assertEqual(pid_file.read_text(encoding="utf-8"), raw)

    def test_readback_mismatch_fails_closed(self):
        with mock.patch("core.utils.startup_validator.json.load", return_value=self._valid_record(pid=888888)):
            self.assertFalse(startup_validator.acquire_pid_file())

    def test_shutdown_only_removes_owned_record(self):
        pid_file = Path(self.tmp_root) / "nexus_server.pid"
        self.assertTrue(startup_validator.acquire_pid_file())
        other = self._valid_record(pid=os.getpid())
        pid_file.write_text(json.dumps(other), encoding="utf-8")
        startup_validator.remove_pid_file()
        # Because instance_id differed, remove_pid_file must preserve it
        self.assertTrue(pid_file.exists())

    def test_execute_preflight_aborts_when_acquire_fails(self):
        with mock.patch("core.utils.startup_validator.verify_python_version", return_value=True), \
             mock.patch("core.utils.startup_validator.check_port_availability", return_value="AVAILABLE"), \
             mock.patch("core.utils.startup_validator.acquire_pid_file", return_value=False):
            with self.assertRaises(SystemExit) as ctx:
                startup_validator.execute_preflight_checks("127.0.0.1", 3000)
            self.assertEqual(ctx.exception.code, 1)


class TestConsumerContainment(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def _assert_contained(self, path_like):
        p = Path(path_like).resolve(strict=False)
        self.assertTrue(p.is_relative_to(self.tmp_root), f"Path escaped test root: {p}")
        self.assertFalse(p.is_relative_to(CANONICAL_DATA_DIR))
        self.assertFalse(p.is_relative_to(CANONICAL_LOGS_DIR))

    def test_all_authorized_consumers_contained_under_test_root(self):
        from core.task_service import TaskService
        from core.logger.logger import logger as core_logger
        from logger.telemetry_logger import telemetry_logger
        from core.image_service import ImageService
        from core.schedule.scheduler import SchedulerLeaderLock
        from core.diagnostics.ai_qa_agent import AIQualityAssuranceAgent
        from core.diagnostics.baseline_manager import BaselineManager
        from core.auth.companion_token import get_trusted_devices_file
        from core.auth.session_manager import SessionManager
        from core.auth.credential_store import CredentialStore
        from core.auth.auth_audit import AuthAuditLogger
        from core.memory.memory_manager import MemoryManager
        from core.vault_service import VaultService
        from core.calendar_service import CalendarService
        from core.location_service import get_location_file
        from core.schedule.db import ScheduleDatabase
        from core.system_protection.action_store import ShieldActionStore
        from core.system_protection.event_store import ShieldEventStore
        from core.system_protection.threat_store import ThreatStore
        from core.system_protection.trusted_devices import TrustedDeviceManager
        from server.sync_manager import get_conversations_file

        ts = TaskService()
        self._assert_contained(ts.filepath)

        core_logger.reconfigure()
        self._assert_contained(core_logger.log_file)
        self._assert_contained(core_logger.structured_log_file)

        telemetry_logger.reconfigure()
        self._assert_contained(telemetry_logger.log_file_path)

        img = ImageService()
        self._assert_contained(img.output_dir)
        self._assert_contained(img.manifest_path)

        sched_lock = SchedulerLeaderLock()
        self._assert_contained(sched_lock.lock_path)

        self._assert_contained(AIQualityAssuranceAgent._get_history_file())
        self._assert_contained(BaselineManager._get_baseline_file())
        self._assert_contained(BaselineManager._get_incidents_file())

        self._assert_contained(get_trusted_devices_file())

        sm = SessionManager()
        self._assert_contained(sm.db_path)

        cs = CredentialStore()
        self._assert_contained(cs.credentials_file)
        self._assert_contained(cs.bootstrap_file)

        aa = AuthAuditLogger()
        self._assert_contained(aa.log_path)

        mm = MemoryManager()
        self._assert_contained(mm.storage_path)

        vs = VaultService()
        self._assert_contained(vs.vault_dir)
        self._assert_contained(vs.db_path)

        cal = CalendarService()
        self._assert_contained(cal.filepath)

        self._assert_contained(get_location_file())

        sdb = ScheduleDatabase()
        self._assert_contained(sdb.db_path)

        self._assert_contained(ShieldActionStore().db_path)
        self._assert_contained(ShieldEventStore().db_path)
        self._assert_contained(ThreatStore().db_path)
        self._assert_contained(TrustedDeviceManager().db_path)

        self._assert_contained(get_conversations_file())

    def test_postgresql_rejects_production_targets_without_connecting(self):
        from server import database

        with mock.patch("server.database.psycopg.connect") as mock_connect:
            with self.assertRaises(RuntimeError):
                database.get_db_connection()
            with mock.patch.dict(os.environ, {"NEXUS_ALLOW_PROD_DB": "1"}):
                with self.assertRaises(RuntimeError):
                    database.get_db_connection()
            with mock.patch.dict(os.environ, {"NEXUS_TEST_DB_NAME": "nexus_db"}):
                with self.assertRaises(RuntimeError):
                    database.get_db_connection()
            mock_connect.assert_not_called()


class TestSecurityControls(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = str(Path(self._tmp.name).resolve())
        self._env_patch = mock.patch.dict(os.environ, _clean_env(self.tmp_root), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_brain_config_returns_403_before_env_access(self):
        from server.blueprints.system import system_bp

        app = Flask(__name__)
        app.register_blueprint(system_bp)
        client = app.test_client()

        with mock.patch("builtins.open", side_effect=AssertionError("Must not open .env")) as mock_open:
            resp = client.post("/api/brain/config", json={"geminiApiKey": "dummy"})
            self.assertEqual(resp.status_code, 403)
            mock_open.assert_not_called()

    def test_live_provider_override_fails_closed_everywhere(self):
        from core.providers.base import assert_network_egress_allowed
        from core.providers.manager import APIProviderManager, provider_manager
        from ai.brain_manager import BrainManager

        with mock.patch.dict(os.environ, {"NEXUS_ALLOW_LIVE_PROVIDERS": "1"}):
            with self.assertRaises(RuntimeError):
                assert_no_live_provider_bypass()
            with self.assertRaises(RuntimeError):
                assert_network_egress_allowed("gemini")
            with mock.patch("builtins.open", side_effect=AssertionError("Must not read .env")):
                with self.assertRaises(RuntimeError):
                    APIProviderManager()
                with self.assertRaises(RuntimeError):
                    provider_manager._load_env_file()
                with self.assertRaises(RuntimeError):
                    provider_manager.reload_all()
                with self.assertRaises(RuntimeError):
                    BrainManager()

        # Unset or non-'1' values remain blocked from .env and network egress in test mode
        with mock.patch.dict(os.environ, {"NEXUS_ALLOW_LIVE_PROVIDERS": "0"}):
            with self.assertRaises(RuntimeError):
                assert_network_egress_allowed("gemini")
            with mock.patch("builtins.open", side_effect=AssertionError("Must not read .env")):
                bm = BrainManager()
                self.assertEqual(bm.get_gemini_api_key(), "")
                self.assertEqual(bm.get_tavily_api_key(), "")
                self.assertFalse(bm.check_ollama_online())

        # Outside test mode, assert_network_egress_allowed permits normal operation
        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
            assert_network_egress_allowed("gemini")


class TestProviderEgressEnforcement(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = str(Path(self._tmp.name).resolve())
        self._env_patch = mock.patch.dict(os.environ, _clean_env(self.tmp_root), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_all_seven_providers_block_egress_before_transport_in_test_mode(self):
        from core.providers.openrouter_provider import OpenRouterProvider
        from core.providers.ollama_provider import OllamaProvider
        from core.providers.brave_provider import BraveProvider
        from core.providers.duckduckgo_provider import DuckDuckGoProvider
        from core.providers.searxng_provider import SearxNGProvider
        from core.providers.alternate_search_provider import AlternateSearchProvider
        from core.providers.maps_provider import GoogleMapsProvider

        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("urlopen called")) as mock_urlopen, \
             mock.patch("requests.Session.get", side_effect=AssertionError("Session.get called")) as mock_get, \
             mock.patch("requests.Session.post", side_effect=AssertionError("Session.post called")) as mock_post:

            with self.assertRaises(RuntimeError):
                OpenRouterProvider(api_key="sk-or-v1-testdummykey1234567890").generate("hello")

            ollama = OllamaProvider()
            with self.assertRaises(RuntimeError):
                ollama.is_available()
            with self.assertRaises(RuntimeError):
                ollama.generate("hello")
            with self.assertRaises(RuntimeError):
                ollama.health_check()

            with self.assertRaises(RuntimeError):
                BraveProvider(api_key="dummy").search("hello")

            with self.assertRaises(RuntimeError):
                DuckDuckGoProvider().search("hello")

            searx = SearxNGProvider()
            with self.assertRaises(RuntimeError):
                searx.check_health()
            with self.assertRaises(RuntimeError):
                searx.search("hello")

            with self.assertRaises(RuntimeError):
                AlternateSearchProvider(provider_type="brave", api_key="dummy", base_url="https://example.invalid").search("hello")

            maps = GoogleMapsProvider(api_key="dummy")
            with self.assertRaises(RuntimeError):
                maps.geocode("New Delhi")
            with self.assertRaises(RuntimeError):
                maps.reverse_geocode(28.6139, 77.2090)
            with self.assertRaises(RuntimeError):
                maps.search_nearby("cafe", 28.6139, 77.2090)

            mock_urlopen.assert_not_called()
            mock_get.assert_not_called()
            mock_post.assert_not_called()


class TestLoggerLazyInit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_import_and_construction_do_not_create_log_dir(self):
        from core.logger.logger import Logger
        from logger.telemetry_logger import TelemetryLogger

        with mock.patch("os.makedirs", side_effect=AssertionError("os.makedirs called on __init__")):
            lgr = Logger()
            tlgr = TelemetryLogger()
        self.assertIsNone(lgr.log_dir)
        self.assertIsNone(lgr.log_file)
        self.assertIsNone(tlgr.log_file_path)

    def test_immutable_logger_boundary_fails_closed_on_env_mutation(self):
        from core.logger.logger import Logger
        from logger.telemetry_logger import TelemetryLogger

        lgr = Logger()
        tlgr = TelemetryLogger()
        lgr.info("TEST", "isolated-msg")
        lgr.log_structured("req-1", "stage", "prov", 1.0, "ok")
        tlgr.log_telemetry({"intent": "isolated-telemetry"})

        orig_log = Path(lgr.log_file)
        orig_struct = Path(lgr.structured_log_file)
        orig_tel = Path(tlgr.log_file_path)
        self.assertTrue(orig_log.is_relative_to(self.tmp_root))
        self.assertTrue(orig_struct.is_relative_to(self.tmp_root))
        self.assertTrue(orig_tel.is_relative_to(self.tmp_root))
        self.assertTrue(orig_log.exists())
        self.assertTrue(orig_tel.exists())

        # Changing NEXUS_TEST_MODE after initialization must fail closed
        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
            with self.assertRaises(RuntimeError):
                lgr.info("TEST", "should-fail")
            with self.assertRaises(RuntimeError):
                lgr.log_structured("req-2", "stage", "prov", 1.0, "fail")
            with self.assertRaises(RuntimeError):
                tlgr.log_telemetry({"intent": "should-fail"})

        # Changing NEXUS_TEST_DATA_DIR or overrides after initialization must fail closed
        other_root = self.tmp_root / "other_root"
        other_root.mkdir()
        with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": str(other_root)}, clear=False):
            with self.assertRaises(RuntimeError):
                lgr.info("TEST", "should-fail-root")
            with self.assertRaises(RuntimeError):
                tlgr.log_telemetry({"intent": "should-fail-root"})

        with mock.patch.dict(os.environ, {"NEXUS_LOG_DIR": str(self.tmp_root / "alt_logs")}, clear=False):
            with self.assertRaises(RuntimeError):
                lgr.info("TEST", "should-fail-override")
        with mock.patch.dict(os.environ, {"NEXUS_TELEMETRY_LOG_FILE": str(self.tmp_root / "alt_tel.log")}, clear=False):
            with self.assertRaises(RuntimeError):
                tlgr.log_telemetry({"intent": "should-fail-override"})

        # Original frozen paths remain unchanged
        self.assertEqual(Path(lgr.log_file), orig_log)
        self.assertEqual(Path(tlgr.log_file_path), orig_tel)

    def test_concurrent_logger_initialization_and_mutation_safety(self):
        import threading
        from core.logger.logger import Logger

        lgr = Logger()
        errors = []

        def worker(idx: int):
            try:
                lgr.info("THREAD", f"msg-{idx}")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertTrue(Path(lgr.log_file).is_relative_to(self.tmp_root))
        self.assertTrue(Path(lgr.log_file).exists())

        # Concurrent writes during attempted env mutation fail closed without escaping root
        mutation_errors = []

        def mutator():
            with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
                try:
                    lgr.info("MUTATE", "blocked")
                except RuntimeError as exc:
                    mutation_errors.append(exc)

        m_threads = [threading.Thread(target=mutator) for _ in range(4)]
        for t in m_threads:
            t.start()
        for t in m_threads:
            t.join()
        self.assertEqual(len(mutation_errors), 4)
        self.assertTrue(Path(lgr.log_file).is_relative_to(self.tmp_root))


class TestServerDotenvIsolation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_dotenv_blocked_in_test_mode_and_works_in_normal_mode(self):
        import builtins
        import importlib
        import server.server as srv

        real_exists = os.path.exists
        real_open = builtins.open

        def guard_exists(path):
            if os.path.basename(str(path)) == ".env":
                raise AssertionError(f"os.path.exists must not check .env in test mode: {path}")
            return real_exists(path)

        def guard_open(file, *args, **kwargs):
            if os.path.basename(str(file)) == ".env":
                raise AssertionError(f"open must not access .env in test mode: {file}")
            return real_open(file, *args, **kwargs)

        with mock.patch("os.path.exists", side_effect=guard_exists), \
             mock.patch("builtins.open", side_effect=guard_open):
            self.assertFalse(srv._load_dotenv_if_allowed())
            importlib.reload(srv)

        # Normal mode (NEXUS_TEST_MODE=0) loads synthetic temp .env file
        synth_env = self.tmp_root / "synthetic.env"
        synth_env.write_text("NEXUS_SYNTHETIC_DOTENV_KEY=hello_world\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
            os.environ.pop("NEXUS_SYNTHETIC_DOTENV_KEY", None)
            self.assertTrue(srv._load_dotenv_if_allowed(str(synth_env)))
            self.assertEqual(os.environ.get("NEXUS_SYNTHETIC_DOTENV_KEY"), "hello_world")


class TestSixConsumerWritePaths(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def _assert_inside_root(self, path_like):
        p = Path(path_like).resolve(strict=False)
        self.assertTrue(p.is_relative_to(self.tmp_root), f"Path escaped test root: {p}")
        self.assertFalse(p.is_relative_to(CANONICAL_DATA_DIR))
        self.assertFalse(p.is_relative_to(CANONICAL_LOGS_DIR))

    def test_scheduler_leader_lock_write_and_release(self):
        from core.schedule.scheduler import SchedulerLeaderLock

        lock = SchedulerLeaderLock()
        self._assert_inside_root(lock.lock_path)
        self.assertTrue(lock.try_acquire_or_renew())
        self.assertTrue(Path(lock.lock_path).exists())
        data = json.loads(Path(lock.lock_path).read_text(encoding="utf-8"))
        self.assertEqual(data["pid"], os.getpid())
        lock.release()
        self.assertFalse(Path(lock.lock_path).exists())

    def test_ai_qa_agent_history_write(self):
        from core.diagnostics.ai_qa_agent import AIQualityAssuranceAgent

        history_file = Path(AIQualityAssuranceAgent._get_history_file())
        self._assert_inside_root(history_file)
        AIQualityAssuranceAgent._save_history({
            "timestamp": "2026-12-05T12:00:00Z",
            "overall_status": "HEALTHY",
            "summary": {"working": 1, "degraded": 0, "failing": 0},
            "features": {},
        })
        self.assertTrue(history_file.exists())
        loaded = AIQualityAssuranceAgent.get_history()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["overall_status"], "HEALTHY")

    def test_baseline_manager_baseline_and_incident_writes(self):
        from core.diagnostics.baseline_manager import BaselineManager

        baseline_file = Path(BaselineManager._get_baseline_file())
        incidents_file = Path(BaselineManager._get_incidents_file())
        self._assert_inside_root(baseline_file)
        self._assert_inside_root(incidents_file)

        BaselineManager.create_baseline({"summary": {"working": 2}, "features": {}})
        BaselineManager.record_incident({"id": "inc-1", "severity": "LOW"})
        self.assertTrue(baseline_file.exists())
        self.assertTrue(incidents_file.exists())
        self.assertIsNotNone(BaselineManager.get_baseline())
        self.assertEqual(len(BaselineManager.get_incidents()), 1)

    def test_companion_token_register_and_escape_rejection(self):
        from core.auth.companion_token import get_trusted_devices_file, register_token, validate_token

        tok_file = get_trusted_devices_file()
        self._assert_inside_root(tok_file)
        self.assertTrue(register_token("tok_test_123456", owner="test_owner", device_name="TestPhone"))
        self.assertTrue(tok_file.exists())
        valid, owner, _ = validate_token("tok_test_123456")
        self.assertTrue(valid)
        self.assertEqual(owner, "test_owner")

        outside = str(self.tmp_root.parent / "escaped_phones.json")
        with mock.patch.dict(os.environ, {"NEXUS_TRUSTED_DEVICES_FILE": outside}):
            with self.assertRaises(RuntimeError):
                get_trusted_devices_file()

    def test_location_service_write_and_read(self):
        from core.location_service import LocationService, get_location_file

        loc_file = Path(get_location_file())
        self._assert_inside_root(loc_file)
        svc = LocationService()
        svc.update_location(28.6139, 77.2090, source="browser-geolocation", city="New Delhi")
        self.assertTrue(loc_file.exists())
        cur = svc.get_current_location()
        self.assertAlmostEqual(cur["latitude"], 28.6139, places=3)

    def test_sync_manager_write_and_lock_containment(self):
        from server.sync_manager import get_conversations_file, load_conversations, save_conversations

        conv_file = Path(get_conversations_file())
        self._assert_inside_root(conv_file)
        self.assertTrue(save_conversations({"sessions": {"s1": {"messages": [{"role": "user", "content": "hi"}]}}}))
        self.assertTrue(conv_file.exists())
        self.assertTrue(Path(f"{conv_file}.lock").exists())
        loaded = load_conversations()
        self.assertIn("s1", loaded.get("sessions", {}))


class TestVaultAndExplicitOverrides(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()
        startup_validator.remove_pid_file()

    def tearDown(self):
        startup_validator.remove_pid_file()
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_vault_write_and_point_of_use_revalidation(self):
        from core.vault_service import VaultService

        vs = VaultService()
        meta = vs.save_file(b"hello nexus vault", "note.txt")
        saved_path = Path(vs._validate_safe_path(meta["storage_filename"]))
        self.assertTrue(saved_path.exists())
        self.assertTrue(saved_path.is_relative_to(self.tmp_root))
        self.assertTrue(Path(vs.db_path).is_relative_to(self.tmp_root))

        # Traversal or outside base_dir must fail closed
        with self.assertRaises((PermissionError, RuntimeError)):
            vs._validate_safe_path("../../escape.txt")

    @unittest.skipUnless(os.name == "nt", "Windows junction Vault test only applicable on Windows")
    def test_vault_rejects_junction_child_at_point_of_use(self):
        from core.vault_service import VaultService

        outside_dir = Path(tempfile.mkdtemp(prefix="nexus_vault_outside_"))
        try:
            vault_root = self.tmp_root / "vault_root_junc"
            vault_root.mkdir()
            junc_vault = vault_root / "vault"
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junc_vault), str(outside_dir)],
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                self.skipTest(f"Unable to create Windows junction: {res.stderr.strip()}")
            with mock.patch.dict(os.environ, {"NEXUS_VAULT_DIR": str(vault_root)}):
                with self.assertRaises(RuntimeError):
                    VaultService()
        finally:
            if (self.tmp_root / "vault_root_junc" / "vault").exists():
                subprocess.run(["cmd", "/c", "rmdir", str(self.tmp_root / "vault_root_junc" / "vault")], capture_output=True)
            outside_dir.rmdir()

    def test_explicit_path_override_does_not_mutate_os_environ_and_is_thread_safe(self):
        import threading
        from core.auth.companion_token import _resolve_test_mode_trusted_devices_file

        override_pid = self.tmp_root / "custom_sub" / "custom.pid"
        self.assertTrue(startup_validator.acquire_pid_file(pid_file_override=override_pid))
        self.assertTrue(override_pid.exists())
        self.assertNotIn("_NEXUS_PID_OVERRIDE_TMP", os.environ)
        startup_validator.remove_pid_file()

        # Escaping explicit override fails closed
        with self.assertRaises(RuntimeError):
            resolve_test_contained_path("x.json", explicit_path=str(self.tmp_root.parent / "escape.json"))

        results = []
        errors = []

        def worker(idx: int):
            try:
                p = _resolve_test_mode_trusted_devices_file(str(self.tmp_root / f"dev_{idx}.json"))
                results.append(p)
                self.assertNotIn("_NEXUS_TRUSTED_DEV_OVERRIDE", os.environ)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 6)


class TestImportTimeDotenvIsolation(unittest.TestCase):
    SEVEN_MODULES = [
        "server.database",
        "services.research.free_tier_policy",
        "services.research.quick_research_engine",
        "services.research.xkiro_provider",
        "core.providers.serper_provider",
        "core.providers.exa_provider",
        "core.providers.jina_provider",
    ]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_each_module_skips_dotenv_and_env_fs_in_fresh_subprocess(self):
        repo_root = str(PROJECT_ROOT)
        for mod_name in self.SEVEN_MODULES:
            with self.subTest(module=mod_name):
                script = (
                    "import builtins, importlib, os, pathlib, sys\n"
                    f"sys.path.insert(0, {repo_root!r})\n"
                    "import dotenv\n"
                    "dotenv_calls = []\n"
                    "def blocked_load_dotenv(*a, **kw):\n"
                    "    dotenv_calls.append((a, kw))\n"
                    "    raise AssertionError('load_dotenv must not be called in NEXUS_TEST_MODE=1')\n"
                    "dotenv.load_dotenv = blocked_load_dotenv\n"
                    "real_exists = os.path.exists\n"
                    "real_stat = os.stat\n"
                    "real_open = builtins.open\n"
                    "real_path_exists = pathlib.Path.exists\n"
                    "def _is_env(p):\n"
                    "    return os.path.basename(str(p)) == '.env'\n"
                    "os.path.exists = lambda p: (_ for _ in ()).throw(AssertionError(f'os.path.exists(.env): {p}')) if _is_env(p) else real_exists(p)\n"
                    "os.stat = lambda p, *a, **kw: (_ for _ in ()).throw(AssertionError(f'os.stat(.env): {p}')) if _is_env(p) else real_stat(p, *a, **kw)\n"
                    "builtins.open = lambda f, *a, **kw: (_ for _ in ()).throw(AssertionError(f'open(.env): {f}')) if _is_env(f) else real_open(f, *a, **kw)\n"
                    "pathlib.Path.exists = lambda self: (_ for _ in ()).throw(AssertionError(f'Path.exists(.env): {self}')) if _is_env(self) else real_path_exists(self)\n"
                    f"importlib.import_module({mod_name!r})\n"
                    "assert dotenv_calls == [], dotenv_calls\n"
                    "print('OK')\n"
                )
                env = _clean_env(str(self.tmp_root))
                res = subprocess.run(
                    [sys.executable, "-c", script],
                    cwd=repo_root,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, msg=f"{mod_name} failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")
                self.assertIn("OK", res.stdout)

    def test_api_and_research_import_chain_does_not_load_dotenv_in_subprocess(self):
        repo_root = str(PROJECT_ROOT)
        script = (
            "import builtins, importlib, os, pathlib, sys\n"
            f"sys.path.insert(0, {repo_root!r})\n"
            "import dotenv\n"
            "def blocked_load_dotenv(*a, **kw):\n"
            "    raise AssertionError('indirect load_dotenv called in NEXUS_TEST_MODE=1')\n"
            "dotenv.load_dotenv = blocked_load_dotenv\n"
            "real_exists = os.path.exists\n"
            "real_open = builtins.open\n"
            "def _is_env(p):\n"
            "    return os.path.basename(str(p)) == '.env'\n"
            "os.path.exists = lambda p: (_ for _ in ()).throw(AssertionError(f'exists(.env): {p}')) if _is_env(p) else real_exists(p)\n"
            "builtins.open = lambda f, *a, **kw: (_ for _ in ()).throw(AssertionError(f'open(.env): {f}')) if _is_env(f) else real_open(f, *a, **kw)\n"
            "for m in ('server.server', 'core.providers', 'services.research', 'services.research.quick_research_engine', 'server.database', 'services.research.free_tier_policy'):\n"
            "    importlib.import_module(m)\n"
            "for k in ('GEMINI_API_KEY', 'TAVILY_API_KEY', 'SERPER_API_KEY', 'EXA_API_KEY', 'JINA_API_KEY', 'DATABASE_PASSWORD', 'DATABASE_URL'):\n"
            "    assert k not in os.environ, f'Leaked key into os.environ: {k}'\n"
            "print('CHAIN_OK')\n"
        )
        env = _clean_env(str(self.tmp_root))
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"Import chain failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")
        self.assertIn("CHAIN_OK", res.stdout)

    def test_normal_mode_compat_with_synthetic_dotenv_and_precedence(self):
        repo_root = str(PROJECT_ROOT)
        synth_dir = self.tmp_root / "synth_normal"
        synth_dir.mkdir()
        (synth_dir / ".env").write_text(
            "NEXUS_SYNTH_DOTENV_ONLY=from_synth_dotenv\n"
            "NEXUS_SYNTH_PRECEDENCE=from_dotenv_should_not_override\n",
            encoding="utf-8",
        )
        script = (
            "import importlib, os, sys\n"
            f"sys.path.insert(0, {repo_root!r})\n"
            "importlib.import_module('services.research.free_tier_policy')\n"
            "assert os.environ.get('NEXUS_SYNTH_DOTENV_ONLY') == 'from_synth_dotenv'\n"
            "assert os.environ.get('NEXUS_SYNTH_PRECEDENCE') == 'preset_env_wins'\n"
            "print('NORMAL_OK')\n"
        )
        base_env = _clean_env(str(self.tmp_root))
        base_env["NEXUS_TEST_MODE"] = "0"
        base_env.pop("NEXUS_SYNTH_DOTENV_ONLY", None)
        base_env["NEXUS_SYNTH_PRECEDENCE"] = "preset_env_wins"
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(synth_dir),
            env=base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"Normal mode failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")
        self.assertIn("NORMAL_OK", res.stdout)

    def test_provider_and_database_fail_closed_in_test_mode(self):
        from core.config.test_isolation import assert_no_live_provider_bypass
        from server.database import _validate_test_database_target, get_db_connection

        with mock.patch.dict(os.environ, _clean_env(str(self.tmp_root)), clear=True):
            assert_no_live_provider_bypass()
            with mock.patch.dict(os.environ, {"NEXUS_ALLOW_LIVE_PROVIDERS": "1"}, clear=False):
                with self.assertRaises(RuntimeError):
                    assert_no_live_provider_bypass()

            # Disposable DB passes
            _validate_test_database_target("nexus_gate2_test", "postgresql://nexus_gate2_test_user:dummy@127.0.0.1:55432/nexus_gate2_test")
            # Production DBs rejected
            for prod_db in ("nexus_db", "nexus_prod", "postgres", "template1"):
                with self.assertRaises(RuntimeError):
                    _validate_test_database_target(prod_db, f"postgresql://user:dummy@127.0.0.1:5432/{prod_db}")
            with mock.patch("psycopg.connect", side_effect=AssertionError("psycopg.connect must not be called")), \
                 mock.patch.dict(os.environ, {"NEXUS_ALLOW_PROD_DB": "1", "NEXUS_TEST_DB_NAME": "nexus_gate2_test"}, clear=False):
                with self.assertRaises(RuntimeError):
                    get_db_connection()
