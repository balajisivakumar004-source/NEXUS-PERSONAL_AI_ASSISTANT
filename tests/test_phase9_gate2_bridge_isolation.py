"""
Focused Phase 9 Gate 2 Bridge & Scheduler Isolation Tests.

Covers all 15 mandatory test areas without starting live Bridge/API listeners,
without binding ports 3000/3001, and without accessing canonical data/, logs/, or .env.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CANONICAL_DATA_DIR = (PROJECT_ROOT / "data").resolve()
CANONICAL_LOGS_DIR = (PROJECT_ROOT / "logs").resolve()


def _clean_bridge_env(tmp_root: str) -> dict:
    env = os.environ.copy()
    for k in list(env.keys()):
        if k.startswith("NEXUS_"):
            env.pop(k, None)
    env["NEXUS_TEST_MODE"] = "1"
    env["NEXUS_TEST_DATA_DIR"] = tmp_root
    env["NEXUS_AUTH_DIR"] = str(Path(tmp_root) / "auth")
    env["NEXUS_TRUSTED_DEVICES_FILE"] = str(Path(tmp_root) / "trusted_phones.json")
    return env


def _reset_scheduler_freeze_state():
    import server.scheduler as sched
    with sched._bridge_path_lock:
        sched._frozen = False
        sched._frozen_in_test_mode = None
        sched._frozen_test_root = None
        sched._frozen_log_override = ""
        sched._frozen_reminders_override = ""
        sched._frozen_pid_override = ""


class TestBridgeImportAndPathIsolation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_01_fresh_subprocess_import_does_not_create_canonical_data(self):
        script = (
            "import importlib, os, pathlib, sys\n"
            f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
            "real_makedirs = os.makedirs\n"
            "def guard_makedirs(p, *a, **kw):\n"
            "    rp = pathlib.Path(p).resolve()\n"
            f"    if rp == pathlib.Path({str(CANONICAL_DATA_DIR)!r}) or rp.is_relative_to(pathlib.Path({str(CANONICAL_DATA_DIR)!r})):\n"
            "        raise AssertionError(f'Canonical data makedirs attempted on import: {rp}')\n"
            "    return real_makedirs(p, *a, **kw)\n"
            "os.makedirs = guard_makedirs\n"
            "importlib.import_module('server.scheduler')\n"
            "importlib.import_module('server.pc_bridge')\n"
            "import server.pc_bridge as pb\n"
            "assert pb._bridge_session_manager is None\n"
            "print('IMPORT_OK')\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT),
            env=_clean_bridge_env(str(self.tmp_root)),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"STDOUT:{res.stdout}\nSTDERR:{res.stderr}")
        self.assertIn("IMPORT_OK", res.stdout)

    def test_02_all_paths_contained_under_disposable_root(self):
        with mock.patch.dict(os.environ, _clean_bridge_env(str(self.tmp_root)), clear=True):
            _reset_scheduler_freeze_state()
            import server.scheduler as sched
            import server.pc_bridge as pb

            log_p = sched.resolve_bridge_log_file()
            rem_p = sched.resolve_reminders_file()
            pid_p = sched.resolve_bridge_pid_file()
            tok_p = Path(pb.companion_token.get_trusted_devices_file()).resolve()
            sess_mgr = pb.get_bridge_session_manager()

            for p in (log_p, rem_p, pid_p, tok_p, Path(sess_mgr.db_path).resolve()):
                self.assertTrue(p.is_relative_to(self.tmp_root), f"Path escaped test root: {p}")
                self.assertFalse(p.is_relative_to(CANONICAL_DATA_DIR))
                self.assertFalse(p.is_relative_to(CANONICAL_LOGS_DIR))

    def test_03_traversal_unc_and_junction_escapes_rejected(self):
        with mock.patch.dict(os.environ, _clean_bridge_env(str(self.tmp_root)), clear=True):
            for bad in ("../escape.log", r"\\server\share\escape.log", str(self.tmp_root.parent / "outside.log")):
                _reset_scheduler_freeze_state()
                with mock.patch.dict(os.environ, {"NEXUS_BRIDGE_LOG_FILE": bad}, clear=False):
                    import server.scheduler as sched
                    with self.assertRaises(RuntimeError):
                        sched.resolve_bridge_log_file()

        if os.name == "nt":
            outside = Path(tempfile.mkdtemp(prefix="nexus_brg_outside_"))
            junc = self.tmp_root / "junc_logs"
            try:
                res = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(outside)], capture_output=True, text=True)
                if res.returncode != 0:
                    self.skipTest(f"Unable to create Windows junction: {res.stderr.strip()}")
                _reset_scheduler_freeze_state()
                with mock.patch.dict(os.environ, {**_clean_bridge_env(str(self.tmp_root)), "NEXUS_BRIDGE_LOG_FILE": str(junc / "pc_bridge.log")}, clear=True):
                    import server.scheduler as sched
                    with self.assertRaises(RuntimeError):
                        sched.resolve_bridge_log_file()
            finally:
                if junc.exists():
                    subprocess.run(["cmd", "/c", "rmdir", str(junc)], capture_output=True)
                outside.rmdir()

    def test_04_concurrent_first_init_resolves_one_shared_frozen_root(self):
        with mock.patch.dict(os.environ, _clean_bridge_env(str(self.tmp_root)), clear=True):
            _reset_scheduler_freeze_state()
            import server.scheduler as sched
            import server.pc_bridge as pb

            paths = []
            errors = []

            def worker(idx: int):
                try:
                    if idx % 2 == 0:
                        paths.append(sched.resolve_reminders_file().parent)
                    else:
                        paths.append(pb.resolve_bridge_log_file().parent.parent)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            self.assertTrue(all(p == self.tmp_root for p in paths))

    def test_05_post_init_env_mutation_fails_closed(self):
        with mock.patch.dict(os.environ, _clean_bridge_env(str(self.tmp_root)), clear=True):
            _reset_scheduler_freeze_state()
            import server.scheduler as sched
            import server.pc_bridge as pb

            pb.log_event("TEST", "initial write")
            other_root = self.tmp_root / "other_root"
            other_root.mkdir()

            with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
                with self.assertRaises(RuntimeError):
                    sched.resolve_reminders_file()
                with self.assertRaises(RuntimeError):
                    pb.log_event("TEST", "should fail")

            with mock.patch.dict(os.environ, {"NEXUS_TEST_DATA_DIR": str(other_root)}, clear=False):
                with self.assertRaises(RuntimeError):
                    sched.load_reminders()

    def test_06_production_mode_preserves_canonical_paths_with_mocked_fs(self):
        prod_env = {k: v for k, v in os.environ.items() if not k.startswith("NEXUS_")}
        with mock.patch.dict(os.environ, prod_env, clear=True):
            _reset_scheduler_freeze_state()
            import server.scheduler as sched
            self.assertEqual(sched.resolve_bridge_log_file(), Path(sched.LOG_FILE))
            self.assertEqual(sched.resolve_reminders_file(), Path(sched.REMINDERS_FILE))


class TestBridgeSchedulerLifecycleAndSecurity(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name).resolve()
        self._env_patch = mock.patch.dict(os.environ, _clean_bridge_env(str(self.tmp_root)), clear=True)
        self._env_patch.start()
        _reset_scheduler_freeze_state()

    def tearDown(self):
        import server.pc_bridge as pb
        pb.release_bridge_pid_file()
        _reset_scheduler_freeze_state()
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_07_concurrent_reminder_writes_atomic_and_valid(self):
        import server.scheduler as sched

        errors = []

        def writer(idx: int):
            try:
                sched.create_reminder(f"Task {idx}", "2026-12-31", f"10:00:{idx:02d}", "none")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        loaded = sched.load_reminders()
        self.assertEqual(len(loaded), 6)

    def test_08_malformed_reminders_json_fails_closed(self):
        import server.scheduler as sched

        rpath = sched.resolve_reminders_file()
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text("{corrupt json", encoding="utf-8")
        with self.assertRaises(ValueError):
            sched.load_reminders()

    def test_09_notification_suppressed_in_test_mode_no_temp_no_popen(self):
        import server.scheduler as sched

        with mock.patch("subprocess.Popen", side_effect=AssertionError("Popen must not be called")), \
             mock.patch.dict(os.environ, {"TEMP": str(self.tmp_root / "forbidden_temp")}, clear=False):
            sched.show_desktop_notification("Test", "Hello")
        self.assertFalse((self.tmp_root / "forbidden_temp").exists())

    def test_10_bridge_pid_lock_contention_and_owner_cleanup(self):
        import server.pc_bridge as pb

        self.assertTrue(pb.acquire_bridge_pid_file())
        pid_path = pb.resolve_bridge_pid_file()
        self.assertTrue(pid_path.exists())
        rec = json.loads(pid_path.read_text(encoding="utf-8"))
        self.assertEqual(rec["schema_version"], 1)
        self.assertEqual(rec["pid"], os.getpid())

        # Second process cannot acquire the same Bridge PID lock
        script = (
            "import os, sys\n"
            f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
            "import server.pc_bridge as pb\n"
            "try:\n"
            "    pb.acquire_bridge_pid_file()\n"
            "    sys.exit(2)\n"
            "except RuntimeError:\n"
            "    print('CONTENTION_BLOCKED')\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT),
            env=_clean_bridge_env(str(self.tmp_root)),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("CONTENTION_BLOCKED", res.stdout)

        # Owner cleanup removes PID file
        pb.release_bridge_pid_file()
        self.assertFalse(pid_path.exists())

    def test_11_scheduler_stop_event_terminates_promptly(self):
        import server.scheduler as sched

        stop_ev = threading.Event()
        t = threading.Thread(target=sched.run_scheduler_loop, args=(stop_ev,), daemon=True)
        t.start()
        stop_ev.set()
        t.join(timeout=2.0)
        self.assertFalse(t.is_alive())

    def test_12_pairing_logs_redact_raw_six_digit_code(self):
        import server.pc_bridge as pb

        handler = pb.BridgeHTTPHandler.__new__(pb.BridgeHTTPHandler)
        handler.client_address = ("127.0.0.1", 55555)
        handler.headers = {"Content-Length": "25"}
        handler.path = "/pairing-code"
        handler.wfile = io.BytesIO()
        handler.send_response = mock.MagicMock()
        handler.send_header = mock.MagicMock()
        handler.end_headers = mock.MagicMock()

        handler.do_GET()
        resp = json.loads(handler.wfile.getvalue().decode("utf-8"))
        raw_code = resp["code"]

        # Bad pairing attempt also must not log raw code
        handler_pair = pb.BridgeHTTPHandler.__new__(pb.BridgeHTTPHandler)
        handler_pair.client_address = ("127.0.0.1", 55556)
        bad_code = "987654"
        body = json.dumps({"code": bad_code}).encode("utf-8")
        handler_pair.headers = {"Content-Length": str(len(body)), "Authorization": "Bearer dummy"}
        handler_pair.rfile = io.BytesIO(body)
        handler_pair.wfile = io.BytesIO()
        handler_pair.path = "/pair"
        handler_pair.send_response = mock.MagicMock()
        handler_pair.send_header = mock.MagicMock()
        handler_pair.end_headers = mock.MagicMock()
        with mock.patch.object(handler_pair, "check_auth", return_value=True):
            handler_pair.do_POST()

        log_text = pb.resolve_bridge_log_file().read_text(encoding="utf-8")
        self.assertNotIn(raw_code, log_text)
        self.assertNotIn(bad_code, log_text)

    def test_13_invalid_content_length_returns_400(self):
        import server.pc_bridge as pb

        for bad_len in ("abc", "-5", str(pb.MAX_REQUEST_BODY_BYTES + 1)):
            handler = pb.BridgeHTTPHandler.__new__(pb.BridgeHTTPHandler)
            handler.client_address = ("127.0.0.1", 55557)
            handler.headers = {"Content-Length": bad_len}
            handler.rfile = io.BytesIO(b"")
            handler.wfile = io.BytesIO()
            handler.path = "/scheduler/create"
            handler.send_response = mock.MagicMock()
            handler.send_header = mock.MagicMock()
            handler.end_headers = mock.MagicMock()
            with mock.patch.object(handler, "check_auth", return_value=True):
                handler.do_POST()
            handler.send_response.assert_called_with(400)

    def test_14_missing_or_invalid_tls_prevents_bridge_startup(self):
        import server.pc_bridge as pb
        from core.config.tls_config import TlsConfigurationError

        with mock.patch.dict(os.environ, {"NEXUS_TLS_CERT": str(self.tmp_root / "missing.crt")}, clear=False):
            with self.assertRaises(TlsConfigurationError):
                pb.run_bridge_server(start_scheduler=False)

    def test_15_absolute_and_relative_reminder_parsing_timezone_aware(self):
        from datetime import datetime
        import server.scheduler as sched

        aware_now = datetime(2026, 12, 6, 18, 0, 0, tzinfo=sched.IST)
        for cmd in (
            "at 11:50 PM to late night test",
            "at 12:00 AM to midnight test",
            "at 7:00 AM to past rollover test",
            "every Monday at 8 PM to weekly test",
            "every day at 8 PM to daily test",
            "tomorrow at 8 AM to tomorrow test",
            "in 5 minutes to relative test",
        ):
            parsed = sched.parse_reminder_command(cmd, aware_now)
            self.assertIsNotNone(parsed, msg=f"Failed to parse: {cmd}")

        # Naive now_ist also handled safely without TypeError
        naive_now = datetime(2026, 12, 6, 18, 0, 0)
        self.assertIsNotNone(sched.parse_reminder_command("at 11:50 PM to naive test", naive_now))

    def test_16_non_owner_cannot_delete_bridge_pid_record(self):
        import server.pc_bridge as pb

        pid_path = pb.resolve_bridge_pid_file()
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        foreign = {
            "schema_version": 1,
            "pid": 999999,
            "instance_id": "11111111-1111-4111-8111-111111111111",
            "start_time_utc": "2026-12-06T00:00:00Z",
        }
        pid_path.write_text(json.dumps(foreign), encoding="utf-8")
        pb._bridge_pid_owner = (pid_path, "22222222-2222-4222-8222-222222222222", os.getpid())
        pb.release_bridge_pid_file()
        self.assertTrue(pid_path.exists())
        pid_path.unlink()


if __name__ == "__main__":
    unittest.main()
