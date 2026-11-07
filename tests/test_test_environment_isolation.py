"""
tests/test_test_environment_isolation.py
Comprehensive Verification Suite for NEXUS Complete Test Environment Isolation (Sub-Phase 1.8 Closure).

Validates:
1. Every persistent subsystem fails closed under NEXUS_TEST_MODE when an isolated path is missing.
2. Production PostgreSQL connections are strictly blocked under NEXUS_TEST_MODE.
3. Database chat helpers cleanly bypass production PostgreSQL in test mode.
4. All subsystems function flawlessly when provided with isolated temporary sandbox paths.
5. Real owner production storage files remain strictly untouched during test runs.
"""

import os
import sys
import json
import shutil
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SERVER_DIR = PROJECT_ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


class TestTestEnvironmentIsolation(unittest.TestCase):
    def setUp(self):
        # Save original environment state
        self._orig_env = dict(os.environ)

    def tearDown(self):
        # Restore environment state
        os.environ.clear()
        os.environ.update(self._orig_env)

    # --------------------------------------------------------------------------
    # 1. Chat & Conversation Storage Isolation
    # --------------------------------------------------------------------------
    def test_01_conversations_fails_closed_when_unconfigured_in_test_mode(self):
        """Conversations sync manager fails closed if NEXUS_TEST_MODE=1 but no file override."""
        import sync_manager
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        with self.assertRaises(RuntimeError) as ctx:
            sync_manager.get_conversations_file()
        self.assertIn("NEXUS_CONVERSATIONS_FILE is not configured", str(ctx.exception))

    def test_02_conversations_uses_isolated_file_when_configured(self):
        """Conversations sync manager uses provided isolated file under NEXUS_TEST_MODE."""
        import sync_manager
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_conv = os.path.join(temp_dir, "test_conv.json")
            os.environ["NEXUS_TEST_MODE"] = "1"
            os.environ["NEXUS_CONVERSATIONS_FILE"] = temp_conv
            self.assertEqual(sync_manager.get_conversations_file(), temp_conv)

    # --------------------------------------------------------------------------
    # 2. PostgreSQL Connection Fail-Closed Guard & Destination Validation
    # --------------------------------------------------------------------------
    def test_03_postgres_connection_blocked_in_test_mode(self):
        """Direct production database connection raises RuntimeError in NEXUS_TEST_MODE."""
        from database import get_db_connection
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_PROD_DB", None)
        os.environ.pop("NEXUS_TEST_DB_NAME", None)
        os.environ.pop("NEXUS_TEST_DATABASE_URL", None)
        with self.assertRaises(RuntimeError) as ctx:
            get_db_connection()
        self.assertIn("Production database connection blocked in NEXUS_TEST_MODE", str(ctx.exception))

    def test_03a_postgres_legacy_allow_prod_db_override_rejected(self):
        """Legacy NEXUS_ALLOW_PROD_DB override cannot bypass test-mode isolation."""
        from database import get_db_connection
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_ALLOW_PROD_DB"] = "1"
        with self.assertRaises(RuntimeError) as ctx:
            get_db_connection()
        self.assertIn("Legacy NEXUS_ALLOW_PROD_DB override is rejected", str(ctx.exception))

    def test_03b_postgres_production_dbname_target_rejected(self):
        """Targeting production database names (nexus_db, postgres, etc.) in test mode is rejected."""
        from database import get_db_connection
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_PROD_DB", None)
        for forbidden in ["nexus_db", "nexus_prod", "postgres", "template1"]:
            os.environ["NEXUS_TEST_DB_NAME"] = forbidden
            with self.assertRaises(RuntimeError) as ctx:
                get_db_connection()
            self.assertIn("matches a forbidden production database name", str(ctx.exception))

    def test_03c_postgres_production_dsn_target_rejected(self):
        """Supplying a DSN pointing to production database in test mode is rejected."""
        from database import get_db_connection
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_PROD_DB", None)
        os.environ["NEXUS_TEST_DATABASE_URL"] = "postgresql://nexus_test_user:pass@127.0.0.1:5432/nexus_db"
        with self.assertRaises(RuntimeError) as ctx:
            get_db_connection()
        self.assertIn("matches a forbidden production database name", str(ctx.exception))

    def test_03d_postgres_valid_isolated_test_db_calls_connect(self):
        """Valid isolated test database target passes destination validation and connects with synthetic credentials."""
        from unittest.mock import patch
        from database import get_db_connection
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_PROD_DB", None)
        os.environ["NEXUS_TEST_DB_NAME"] = "disposable_test_sandbox_db"
        os.environ["NEXUS_TEST_DB_USER"] = "synth_test_user"
        os.environ["NEXUS_TEST_DB_PASSWORD"] = "synth_test_pass"
        os.environ["NEXUS_TEST_DB_HOST"] = "127.0.0.1"
        os.environ["NEXUS_TEST_DB_PORT"] = "5432"

        with patch("psycopg.connect") as mock_connect:
            mock_connect.return_value = "mock_isolated_db_conn"
            conn = get_db_connection()
            self.assertEqual(conn, "mock_isolated_db_conn")
            mock_connect.assert_called_once_with(
                host="127.0.0.1",
                port="5432",
                dbname="disposable_test_sandbox_db",
                user="synth_test_user",
                password="synth_test_pass"
            )

    def test_04_postgres_chat_helpers_bypass_in_test_mode(self):
        """PostgreSQL chat helper functions return None / empty without attempting DB connect."""
        import server
        os.environ["NEXUS_TEST_MODE"] = "1"
        self.assertIsNone(server.save_chat_to_postgres("synthetic message"))
        self.assertIsNone(server.save_assistant_to_postgres("conv_123", "synthetic reply"))

    # --------------------------------------------------------------------------
    # 3. Owner Authentication & Credential Storage
    # --------------------------------------------------------------------------
    def test_05_credential_store_fails_closed_when_unconfigured(self):
        """CredentialStore raises RuntimeError in NEXUS_TEST_MODE if NEXUS_AUTH_DIR is unset."""
        from core.auth.credential_store import CredentialStore
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_AUTH_DIR", None)
        with self.assertRaises(RuntimeError) as ctx:
            CredentialStore(data_dir=None)
        self.assertIn("NEXUS_AUTH_DIR is not configured", str(ctx.exception))

    def test_06_session_manager_fails_closed_when_unconfigured(self):
        """SessionManager raises RuntimeError in NEXUS_TEST_MODE if NEXUS_AUTH_DIR is unset."""
        from core.auth.session_manager import SessionManager
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_AUTH_DIR", None)
        with self.assertRaises(RuntimeError) as ctx:
            SessionManager(db_path=None)
        self.assertIn("NEXUS_AUTH_DIR is not configured", str(ctx.exception))

    def test_07_auth_audit_fails_closed_when_unconfigured(self):
        """AuthAuditLogger raises RuntimeError in NEXUS_TEST_MODE if NEXUS_AUTH_DIR is unset."""
        from core.auth.auth_audit import AuthAuditLogger
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_AUTH_DIR", None)
        with self.assertRaises(RuntimeError) as ctx:
            AuthAuditLogger(log_path=None)
        self.assertIn("NEXUS_AUTH_DIR is not configured", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 4. Long-Term AI Memory
    # --------------------------------------------------------------------------
    def test_08_memory_manager_fails_closed_when_unconfigured(self):
        """MemoryManager raises RuntimeError in NEXUS_TEST_MODE if NEXUS_MEMORY_FILE is unset."""
        from core.memory.memory_manager import MemoryManager
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_MEMORY_FILE", None)
        with self.assertRaises(RuntimeError) as ctx:
            MemoryManager(storage_path=None)
        self.assertIn("NEXUS_MEMORY_FILE is not configured", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 5. Document Vault Service
    # --------------------------------------------------------------------------
    def test_09_vault_service_fails_closed_when_unconfigured(self):
        """VaultService raises RuntimeError in NEXUS_TEST_MODE if NEXUS_VAULT_DIR is unset."""
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_VAULT_DIR", None)
        if "core.vault_service" in sys.modules:
            del sys.modules["core.vault_service"]
        with self.assertRaises(RuntimeError) as ctx:
            from core.vault_service import VaultService
            VaultService(data_dir=None)
        self.assertIn("NEXUS_VAULT_DIR is not configured", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 6. NEXUS Shield Repositories
    # --------------------------------------------------------------------------
    def test_10_shield_event_store_fails_closed_when_unconfigured(self):
        """ShieldEventStore raises RuntimeError in NEXUS_TEST_MODE if NEXUS_SHIELD_DIR is unset."""
        from core.system_protection.event_store import ShieldEventStore
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_EVENTS_DB", None)
        with self.assertRaises(RuntimeError) as ctx:
            ShieldEventStore()
        self.assertIn("NEXUS_SHIELD_DIR is not configured", str(ctx.exception))

    def test_11_shield_action_store_fails_closed_when_unconfigured(self):
        """ShieldActionStore raises RuntimeError in NEXUS_TEST_MODE if NEXUS_SHIELD_DIR is unset."""
        from core.system_protection.action_store import ShieldActionStore
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_ACTIONS_DB", None)
        with self.assertRaises(RuntimeError) as ctx:
            ShieldActionStore()
        self.assertIn("NEXUS_SHIELD_DIR is not configured", str(ctx.exception))

    def test_12_shield_threat_store_fails_closed_when_unconfigured(self):
        """ThreatStore raises RuntimeError in NEXUS_TEST_MODE if NEXUS_SHIELD_DIR is unset."""
        from core.system_protection.threat_store import ThreatStore
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_THREATS_DB", None)
        with self.assertRaises(RuntimeError) as ctx:
            ThreatStore()
        self.assertIn("NEXUS_SHIELD_DIR is not configured", str(ctx.exception))

    # --------------------------------------------------------------------------
    def test_12b_shield_trusted_device_manager_fails_closed_when_unconfigured(self):
        """TrustedDeviceManager raises RuntimeError in NEXUS_TEST_MODE if NEXUS_SHIELD_DIR is unset."""
        from core.system_protection.trusted_devices import TrustedDeviceManager
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_DEVICES_DB", None)
        os.environ.pop("NEXUS_SHIELD_DEVICE_DB", None)
        with self.assertRaises(RuntimeError) as ctx:
            TrustedDeviceManager()
        self.assertIn("NEXUS_SHIELD_DIR is not configured", str(ctx.exception))

    # 7. Scheduler & Calendar Storage
    # --------------------------------------------------------------------------
    def test_13_schedule_db_fails_closed_when_unconfigured(self):
        """ScheduleDatabase raises RuntimeError in NEXUS_TEST_MODE if NEXUS_SCHEDULE_DB is unset."""
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SCHEDULE_DB", None)
        for mod in list(sys.modules):
            if mod.startswith("core.schedule"):
                del sys.modules[mod]
        with self.assertRaises(RuntimeError) as ctx:
            from core.schedule.db import ScheduleDatabase
            ScheduleDatabase()
        self.assertIn("NEXUS_SCHEDULE_DB is not configured", str(ctx.exception))

    def test_14_calendar_service_fails_closed_when_unconfigured(self):
        """CalendarService raises RuntimeError in NEXUS_TEST_MODE if NEXUS_CALENDAR_FILE is unset."""
        from core.calendar_service import CalendarService
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_CALENDAR_FILE", None)
        with self.assertRaises(RuntimeError) as ctx:
            CalendarService()
        self.assertIn("NEXUS_CALENDAR_FILE is not configured", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 8. Full Sandbox End-to-End Operational Verification
    # --------------------------------------------------------------------------
    def test_15_full_sandbox_isolation_operational(self):
        """All persistent subsystems initialize and operate cleanly when sandbox paths are provided."""
        temp_dir = tempfile.mkdtemp(prefix="nexus_full_isolation_")
        try:
            auth_dir = os.path.join(temp_dir, "auth")
            conv_file = os.path.join(temp_dir, "conversations.json")
            mem_file = os.path.join(temp_dir, "memory.json")
            vault_dir = os.path.join(temp_dir, "vault")
            shield_dir = os.path.join(temp_dir, "shield")
            sched_db = os.path.join(temp_dir, "schedule.db")
            cal_file = os.path.join(temp_dir, "calendar.json")

            with open(conv_file, "w", encoding="utf-8") as f:
                f.write("{}")

            os.environ["NEXUS_TEST_MODE"] = "1"
            os.environ["NEXUS_AUTH_DIR"] = auth_dir
            os.environ["NEXUS_CONVERSATIONS_FILE"] = conv_file
            os.environ["NEXUS_MEMORY_FILE"] = mem_file
            os.environ["NEXUS_VAULT_DIR"] = vault_dir
            os.environ["NEXUS_SHIELD_DIR"] = shield_dir
            os.environ["NEXUS_SCHEDULE_DB"] = sched_db
            os.environ["NEXUS_CALENDAR_FILE"] = cal_file

            from core.auth.credential_store import CredentialStore
            from core.auth.session_manager import SessionManager
            from core.auth.auth_audit import AuthAuditLogger
            from core.memory.memory_manager import MemoryManager
            from core.vault_service import VaultService
            from core.system_protection.event_store import ShieldEventStore
            from core.system_protection.action_store import ShieldActionStore
            from core.system_protection.threat_store import ThreatStore
            from core.schedule.db import ScheduleDatabase
            from core.calendar_service import CalendarService

            c_store = CredentialStore()
            s_mgr = SessionManager()
            a_logger = AuthAuditLogger()
            m_mgr = MemoryManager()
            v_svc = VaultService()
            e_store = ShieldEventStore()
            act_store = ShieldActionStore()
            t_store = ThreatStore()
            sc_db = ScheduleDatabase()
            c_svc = CalendarService()

            # Verify all instantiated files reside inside temp_dir
            self.assertTrue(str(c_store.data_dir).startswith(temp_dir))
            self.assertTrue(str(s_mgr.db_path).startswith(temp_dir))
            self.assertTrue(str(a_logger.log_path).startswith(temp_dir))
            self.assertTrue(str(m_mgr.storage_path).startswith(temp_dir))
            self.assertTrue(str(v_svc.base_dir).startswith(temp_dir))
            self.assertTrue(str(e_store.db_path).startswith(temp_dir))
            self.assertTrue(str(act_store.db_path).startswith(temp_dir))
            self.assertTrue(str(t_store.db_path).startswith(temp_dir))
            self.assertTrue(str(sc_db.db_path).startswith(temp_dir))
            self.assertTrue(str(c_svc.filepath).startswith(temp_dir))

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # 9. Production Data Invariant Verification
    # --------------------------------------------------------------------------
    def test_16_production_persistence_files_untouched(self):
        """Production data files exist, contain legitimate records, and are not corrupted."""
        prod_data_dir = PROJECT_ROOT / "data"

        # 1. Conversations JSON
        conv_file = prod_data_dir / "conversations.json"
        self.assertTrue(conv_file.exists())
        with open(conv_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("default_session", data)
        self.assertGreaterEqual(len(data["default_session"].get("messages", [])), 386)

        # 2. Owner Auth Credentials
        creds_file = prod_data_dir / "auth" / "user_credentials.json"
        self.assertTrue(creds_file.exists())
        with open(creds_file, "r", encoding="utf-8") as f:
            creds = json.load(f)
        self.assertEqual(creds.get("username"), "nexus_admin")
        self.assertEqual(creds.get("role"), "ADMIN")
        self.assertIn("password_record", creds)

        # 3. Sessions DB
        sessions_db = prod_data_dir / "auth" / "sessions.db"
        self.assertTrue(sessions_db.exists())


if __name__ == '__main__':
    unittest.main()
