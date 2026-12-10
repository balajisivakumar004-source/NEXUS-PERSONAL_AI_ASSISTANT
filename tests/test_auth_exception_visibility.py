import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.datastore_guard import capture_pre_test_baseline, verify_post_test_integrity


class TestAuthExceptionVisibility(unittest.TestCase):
    """Focused MAINT-B-02-AUTH tests for safe auth exception diagnostics."""

    @classmethod
    def setUpClass(cls):
        cls._pre_baseline = capture_pre_test_baseline()
        cls._class_tmp = tempfile.TemporaryDirectory(prefix="nexus_auth_vis_import_")
        cls._class_env = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": cls._class_tmp.name,
                "NEXUS_AUTH_DIR": str(Path(cls._class_tmp.name) / "auth"),
                "NEXUS_LOG_DIR": str(Path(cls._class_tmp.name) / "logs"),
            },
            clear=False,
        )
        cls._class_env.start()

        from core.auth import companion_token
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager

        cls.companion_token = companion_token
        cls.CredentialStore = CredentialStore
        cls.SessionManager = SessionManager

    @classmethod
    def tearDownClass(cls):
        cls._class_env.stop()
        cls._class_tmp.cleanup()
        verify_post_test_integrity(cls._pre_baseline)

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_auth_vis_")
        self.tmp_root = Path(self._tmp_dir.name)
        self.auth_dir = self.tmp_root / "auth"
        self.auth_dir.mkdir(parents=True, exist_ok=True)
        self.env_patcher = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(self.tmp_root),
                "NEXUS_AUTH_DIR": str(self.auth_dir),
                "NEXUS_TRUSTED_DEVICES_FILE": str(self.auth_dir / "trusted_phones.json"),
                "NEXUS_LOG_DIR": str(self.tmp_root / "logs"),
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()
        self._tmp_dir.cleanup()

    def test_companion_expired_cleanup_failure_logs_safely_and_fails_closed(self):
        tok_file = self.auth_dir / "trusted_phones.json"
        raw_tok = "cmp_secret_expired_tok_123456"
        tok_file.write_text(
            json.dumps({raw_tok: {"owner": "alice", "expires_at": int(time.time()) - 60}}),
            encoding="utf-8",
        )
        with mock.patch.object(
            self.companion_token, "_write_tokens_unlocked", side_effect=OSError("disk-readonly-secret-path")
        ):
            with self.assertLogs("nexus.companion_token", level="WARNING") as cm:
                valid, owner, meta = self.companion_token.validate_token(raw_tok)
        self.assertEqual((valid, owner, meta), (False, None, None))
        joined = "\n".join(cm.output)
        self.assertIn("expired-token cleanup", joined)
        self.assertIn("OSError", joined)
        self.assertNotIn(raw_tok, joined)
        self.assertNotIn("disk-readonly-secret-path", joined)

    def test_companion_last_used_failure_logs_safely_and_preserves_valid_result(self):
        tok_file = self.auth_dir / "trusted_phones.json"
        raw_tok = "cmp_secret_valid_tok_987654"
        tok_file.write_text(
            json.dumps({raw_tok: {"owner": "alice", "expires_at": int(time.time()) + 3600}}),
            encoding="utf-8",
        )
        with mock.patch.object(
            self.companion_token, "_write_tokens_unlocked", side_effect=PermissionError("perm-secret")
        ):
            with self.assertLogs("nexus.companion_token", level="WARNING") as cm:
                valid, owner, meta = self.companion_token.validate_token(raw_tok)
        self.assertTrue(valid)
        self.assertEqual(owner, "alice")
        self.assertIsInstance(meta, dict)
        joined = "\n".join(cm.output)
        self.assertIn("last_used update", joined)
        self.assertIn("PermissionError", joined)
        self.assertNotIn(raw_tok, joined)
        self.assertNotIn("perm-secret", joined)

    def test_credential_bootstrap_read_failure_logs_safely_and_regenerates(self):
        store = self.CredentialStore(data_dir=self.auth_dir)
        old_tok = store.bootstrap_file.read_text(encoding="utf-8").strip()
        with mock.patch.object(Path, "read_text", side_effect=OSError("unreadable-bootstrap-secret")):
            with self.assertLogs("nexus.credential_store", level="WARNING") as cm:
                new_tok = store._ensure_bootstrap_token_unlocked()
        self.assertTrue(new_tok)
        self.assertNotEqual(new_tok, old_tok)
        joined = "\n".join(cm.output)
        self.assertIn("_ensure_bootstrap_token_unlocked", joined)
        self.assertIn("OSError", joined)
        self.assertNotIn(old_tok, joined)
        self.assertNotIn(new_tok, joined)
        self.assertNotIn("unreadable-bootstrap-secret", joined)

    def test_credential_file_corrupt_logs_safely_and_fails_closed(self):
        store = self.CredentialStore(data_dir=self.auth_dir)
        store.credentials_file.write_text("{CORRUPT_SECRET_JSON_PAYLOAD", encoding="utf-8")

        with self.assertLogs("nexus.credential_store", level="WARNING") as cm:
            self.assertFalse(store.is_configured())
            self.assertIsNone(store.authenticate("alice", "SuperSecretPassword!123"))
            self.assertIsNone(store.get_owner_username())

        joined = "\n".join(cm.output)
        self.assertIn("JSONDecodeError", joined)
        self.assertNotIn("SuperSecretPassword!123", joined)
        self.assertNotIn("CORRUPT_SECRET_JSON_PAYLOAD", joined)

    def test_credential_setup_state_owner_lookup_failure_logs_safely(self):
        store = self.CredentialStore(data_dir=self.auth_dir)
        valid_payload = json.dumps({"username": "owner_secret_name", "password_record": {"hash": "x"}})
        # First call (_is_configured_unlocked) succeeds; second call (owner lookup) raises
        with mock.patch.object(store, "_is_configured_unlocked", return_value=True), mock.patch.object(
            Path, "read_text", side_effect=OSError("transient-read-err")
        ):
            with self.assertLogs("nexus.credential_store", level="WARNING") as cm:
                state = store.get_setup_state()
        self.assertTrue(state["configured"])
        self.assertIsNone(state["owner_username"])
        joined = "\n".join(cm.output)
        self.assertIn("get_setup_state", joined)
        self.assertIn("OSError", joined)
        self.assertNotIn("owner_secret_name", joined)
        self.assertNotIn("transient-read-err", joined)

    def test_session_pruning_failure_logs_safely_and_preserves_session_ops(self):
        db_path = self.auth_dir / "sessions.db"
        mgr = self.SessionManager(db_path=db_path)

        orig_get_conn = mgr._get_connection

        class _FailingDeleteConn:
            def __init__(self, inner):
                self._inner = inner

            def execute(self, sql, *args, **kwargs):
                if "DELETE FROM sessions" in sql:
                    raise RuntimeError("sqlite-prune-err")
                return self._inner.execute(sql, *args, **kwargs)

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def __enter__(self):
                return self._inner.__enter__()

            def __exit__(self, *args):
                return self._inner.__exit__(*args)

        def fail_delete_conn():
            return _FailingDeleteConn(orig_get_conn())

        with mock.patch.object(mgr, "_get_connection", side_effect=fail_delete_conn):
            with self.assertLogs("nexus.session_manager", level="WARNING") as cm:
                sid, csrf = mgr.create_session("alice")
                count = mgr.get_active_session_count()

        self.assertTrue(sid)
        self.assertTrue(csrf)
        self.assertEqual(count, 1)
        joined = "\n".join(cm.output)
        self.assertIn("_prune_unlocked", joined)
        self.assertIn("RuntimeError", joined)
        self.assertNotIn(sid, joined)
        self.assertNotIn(csrf, joined)
        self.assertNotIn("sqlite-prune-err", joined)


if __name__ == "__main__":
    unittest.main()
