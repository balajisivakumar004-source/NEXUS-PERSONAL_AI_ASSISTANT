"""
NEXUS Security Hardening: First-Run Authentication & Setup Integrity Tests.
Validates:
1. Fresh installation correctly detects unconfigured state and exposes bootstrap setup.
2. Existing installation correctly detects configured state and enforces passkey login.
3. Automated tests remain strictly isolated and never touch production auth storage.
4. Brute-force protection: failed login attempts trigger rate limiting (HTTP 429 lockout).
5. Legitimate enrollment lifecycle: one-time bootstrap token usage and post-setup hardening.
6. Session protection: valid sessions and credentials remain durable and uncorrupted.
7. Frontend HUD contract: race-condition resilience and dynamic setup modal dispatch.
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

# Base paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROD_AUTH_DIR = PROJECT_ROOT / "data" / "auth"

from core.auth.crypto_utils import hash_password, verify_password, generate_secure_token
from core.auth.credential_store import CredentialStore
from core.auth.session_manager import SessionManager
from core.auth.rate_limiter import RateLimiter
from core.auth.auth_audit import AuthAuditLogger
from core.auth.decorators import reset_auth_singletons
from server.server import app


class TestAuthFirstRun(unittest.TestCase):
    def setUp(self):
        self.orig_auth_dir = os.environ.get("NEXUS_AUTH_DIR")
        self.temp_dir = tempfile.mkdtemp(prefix="nexus_auth_test_")
        self.temp_path = Path(self.temp_dir)
        os.environ["NEXUS_AUTH_DIR"] = self.temp_dir
        reset_auth_singletons(self.temp_path)
        self.client = app.test_client()

    def tearDown(self):
        if self.orig_auth_dir:
            os.environ["NEXUS_AUTH_DIR"] = self.orig_auth_dir
            reset_auth_singletons(Path(self.orig_auth_dir))
        else:
            reset_auth_singletons(self.temp_path)
            os.environ.pop("NEXUS_AUTH_DIR", None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # 1. Fresh Installation Enters Setup
    # --------------------------------------------------------------------------
    def test_01_fresh_installation_enters_setup(self):
        """Fresh install must return configured=False, bootstrap_pending=True, and generate bootstrap token."""
        store = CredentialStore(data_dir=self.temp_path)
        self.assertFalse(store.is_configured())
        
        btoken = store.get_bootstrap_token()
        self.assertIsNotNone(btoken)
        self.assertGreaterEqual(len(btoken), 32)
        
        state = store.get_setup_state()
        self.assertFalse(state["configured"])
        self.assertTrue(state["bootstrap_pending"])
        self.assertIsNone(state["owner_username"])

        # Test via HTTP endpoint
        resp = self.client.get("/api/auth/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertFalse(data.get("configured"))
        self.assertFalse(data.get("authenticated"))
        self.assertTrue(data.get("bootstrap_pending"))
        self.assertIsNone(data.get("user"))

    # --------------------------------------------------------------------------
    # 2. Existing Installation Enters Login
    # --------------------------------------------------------------------------
    def test_02_existing_installation_enters_login(self):
        """Configured install must return configured=True, bootstrap_pending=False, and reject setup."""
        store = CredentialStore(data_dir=self.temp_path)
        btoken = store.get_bootstrap_token()
        enroll_res = store.complete_setup(btoken, "verified_owner", "MasterPasskey2026!")
        self.assertTrue(enroll_res["success"])
        self.assertTrue(store.is_configured())
        self.assertIsNone(store.get_bootstrap_token())
        self.assertEqual(store.get_owner_username(), "verified_owner")

        # HTTP status check
        resp = self.client.get("/api/auth/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertTrue(data.get("configured"))
        self.assertFalse(data.get("authenticated"))
        self.assertFalse(data.get("bootstrap_pending"))

        # Setup endpoint must be blocked
        setup_resp = self.client.post("/api/auth/setup", json={
            "bootstrap_token": btoken,
            "username": "intruder",
            "password": "IntruderPasskey123!"
        })
        self.assertEqual(setup_resp.status_code, 403)

        # Login with correct credentials succeeds
        login_resp = self.client.post("/api/auth/login", json={
            "username": "verified_owner",
            "password": "MasterPasskey2026!"
        })
        self.assertEqual(login_resp.status_code, 200)
        login_data = login_resp.get_json()
        self.assertTrue(login_data.get("success"))
        self.assertIsNotNone(login_data.get("csrf_token"))

    # --------------------------------------------------------------------------
    # 3. Tests Never Create Owners in Production Auth Storage
    # --------------------------------------------------------------------------
    def test_03_tests_never_create_owners_in_production_storage(self):
        """Verifies test executions are strictly sandboxed and do not modify production files."""
        prod_cred_file = PROD_AUTH_DIR / "user_credentials.json"
        initial_mtime = prod_cred_file.stat().st_mtime if prod_cred_file.exists() else None
        initial_size = prod_cred_file.stat().st_size if prod_cred_file.exists() else None

        # Perform test operations in test sandbox
        store = CredentialStore(data_dir=self.temp_path)
        btoken = store.get_bootstrap_token()
        store.complete_setup(btoken, "test_sandbox_user", "TestPassword123!")

        # Verify test storage has the record
        self.assertTrue((self.temp_path / "user_credentials.json").exists())

        # Verify production storage was untouched
        if initial_mtime is not None:
            self.assertEqual(prod_cred_file.stat().st_mtime, initial_mtime)
            self.assertEqual(prod_cred_file.stat().st_size, initial_size)

    # --------------------------------------------------------------------------
    # 4. Failed Login Rate Limiting
    # --------------------------------------------------------------------------
    def test_04_failed_login_rate_limiting(self):
        """Verifies 5 failed login attempts trigger HTTP 429 lockout."""
        store = CredentialStore(data_dir=self.temp_path)
        btoken = store.get_bootstrap_token()
        store.complete_setup(btoken, "rate_test_user", "ValidPassword123!")

        # 5 failed attempts
        for i in range(5):
            resp = self.client.post("/api/auth/login", json={
                "username": "rate_test_user",
                "password": f"WrongPassword_{i}"
            }, environ_overrides={"REMOTE_ADDR": "192.168.1.50"})
            self.assertEqual(resp.status_code, 401)

        # 6th attempt must be rate-limited (HTTP 429)
        locked_resp = self.client.post("/api/auth/login", json={
            "username": "rate_test_user",
            "password": "ValidPassword123!"  # Even with valid password, locked out!
        }, environ_overrides={"REMOTE_ADDR": "192.168.1.50"})
        self.assertEqual(locked_resp.status_code, 429)
        locked_data = locked_resp.get_json()
        self.assertFalse(locked_data.get("success"))
        self.assertIn("Too many failed attempts", locked_data.get("error", ""))

    # --------------------------------------------------------------------------
    # 5. Legitimate Enrollment Lifecycle
    # --------------------------------------------------------------------------
    def test_05_legitimate_enrollment_lifecycle(self):
        """Verifies complete bootstrap token lifecycle: creation, validation, usage, and destruction."""
        store = CredentialStore(data_dir=self.temp_path)
        btoken = store.get_bootstrap_token()
        bootstrap_file = self.temp_path / "bootstrap_token"
        self.assertTrue(bootstrap_file.exists())

        # Invalid token fails
        invalid_res = store.complete_setup("invalid_bootstrap_token_123", "owner", "ValidPassword123!")
        self.assertFalse(invalid_res["success"])
        self.assertEqual(invalid_res["code"], 401)

        # Short password fails
        short_res = store.complete_setup(btoken, "owner", "short")
        self.assertFalse(short_res["success"])
        self.assertEqual(short_res["code"], 400)

        # Valid setup succeeds
        valid_res = store.complete_setup(btoken, "legit_owner", "SecurePasskey2026!")
        self.assertTrue(valid_res["success"])

        # Bootstrap token file must be deleted immediately
        self.assertFalse(bootstrap_file.exists())
        self.assertIsNone(store.get_bootstrap_token())

        # Second setup attempt fails closed (HTTP 403)
        re_enroll = store.complete_setup(btoken, "second_owner", "AnotherPasskey2026!")
        self.assertFalse(re_enroll["success"])
        self.assertEqual(re_enroll["code"], 403)

    # --------------------------------------------------------------------------
    # 6. Existing Sessions and Data Remain Protected
    # --------------------------------------------------------------------------
    def test_06_existing_sessions_and_data_remain_protected(self):
        """Verifies session records and credential data remain durable across queries."""
        sm = SessionManager(db_path=self.temp_path / "sessions.db")
        sid, csrf = sm.create_session("persistent_owner", role="ADMIN")
        self.assertIsNotNone(sid)

        # Repeated validations do not corrupt or invalidate active session
        for _ in range(5):
            sess = sm.validate_session(sid)
            self.assertIsNotNone(sess)
            self.assertEqual(sess["username"], "persistent_owner")
            self.assertEqual(sess["role"], "ADMIN")
            self.assertEqual(sess["csrf_token"], csrf)

        # Revoke session removes it cleanly
        revoked = sm.revoke_session(sid)
        self.assertTrue(revoked)
        self.assertIsNone(sm.validate_session(sid))

    # --------------------------------------------------------------------------
    # 7. Frontend HUD Contract Verification
    # --------------------------------------------------------------------------
    def test_07_frontend_hud_contract(self):
        """Verifies ultron_hud.html implements race-free auth check and avoids hardcoded admin user."""
        hud_path = PROJECT_ROOT / "ultron_hud.html"
        self.assertTrue(hud_path.exists())
        hud_content = hud_path.read_text(encoding="utf-8")

        # Must have race-free status fetcher
        self.assertIn("fetchNexusAuthStatus", hud_content)
        # Must intercept 401 with async status resolution
        self.assertIn("fetchNexusAuthStatus().then", hud_content)
        # Must not hardcode value="nexus_admin" in input field
        self.assertNotIn('id="nexus-auth-user" value="nexus_admin"', hud_content)
        # Must support dynamic title and subtitle toggles
        self.assertIn("// FIRST-RUN OWNER BOOTSTRAP //", hud_content)
        self.assertIn("// NEXUS SECURITY GATE //", hud_content)



    # --------------------------------------------------------------------------
    # 8. Static File Route Sensitive Path Containment
    # --------------------------------------------------------------------------
    def test_08_static_file_route_blocks_auth_files(self):
        """Verifies web server static routes reject requests for auth files, tokens, and env configs."""
        probed_paths = [
            "/data/auth/bootstrap_token",
            "/data/auth/user_credentials.json",
            "/.env",
            "/.git/config",
            "/data/vault/secret.txt",
        ]
        for path in probed_paths:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 403, f"Expected 403 for {path}, got {resp.status_code}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
