"""
tests/test_local_dev_auth_bypass.py
Comprehensive Verification Suite: NEXUS Controlled Local Development Authentication Bypass.

Verifies:
1. Environment isolation & configuration flag enforcement (NEXUS_LOCAL_DEV_AUTH_BYPASS).
2. Production environment rejection (NEXUS_ENV, FLASK_ENV, ENVIRONMENT, ENV).
3. Network boundary enforcement (loopback bind, loopback client IP, loopback host header).
4. Ephemeral non-admin principal ("Local Developer", role="DEVELOPER", no sessions.db writes).
5. Administrative endpoint lockout (403 Forbidden on all ADMIN_PREFIXES).
6. Cross-origin attack resistance (Origin / Referer validation for mutating requests).
7. Client-side spoofing resistance (headers/parameters cannot activate bypass).
8. Preserved normal authentication (owner login, sessions, admin privileges unaffected).
9. Audit logging for bypass events without credential leakage.

Strict Data Safety: Uses isolated temporary directories; zero access to production data/.
"""
import os
import sys
import unittest
import tempfile
import shutil
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

# Enforce test isolation before any imports
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"


class TestLocalDevAuthBypass(unittest.TestCase):
    """Rigorous evaluation of controlled local development authentication bypass."""

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_dev_bypass_test_")
        cls.auth_dir = os.path.join(cls.temp_dir, "auth")
        os.makedirs(cls.auth_dir, exist_ok=True)
        cls.conv_file = os.path.join(cls.temp_dir, "conversations.json")
        cls.mem_file = os.path.join(cls.temp_dir, "nexus_memory.json")
        with open(cls.conv_file, "w", encoding="utf-8") as f:
            f.write("{}")
        with open(cls.mem_file, "w", encoding="utf-8") as f:
            f.write("{}")

        os.environ["NEXUS_AUTH_DIR"] = cls.auth_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = cls.conv_file
        os.environ["NEXUS_CONVERSATIONS_PATH"] = cls.conv_file
        os.environ["NEXUS_MEMORY_FILE"] = cls.mem_file
        os.environ["NEXUS_MEMORY_PATH"] = cls.mem_file
        os.environ["NEXUS_SHIELD_DIR"] = cls.temp_dir
        os.environ["NEXUS_SHIELD_DB_PATH"] = os.path.join(cls.temp_dir, "nexus_shield.db")

        # Import server and reset singletons
        from server.server import app
        from core.auth.decorators import reset_auth_singletons
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.auth_audit import AuthAuditLogger

        cls.app = app
        cls.app.config["TESTING"] = True
        reset_auth_singletons(cls.auth_dir)
        cls.store = CredentialStore(data_dir=cls.auth_dir)
        cls.session_db_path = Path(cls.auth_dir) / "sessions.db"
        cls.session_mgr = SessionManager(db_path=cls.session_db_path)
        cls.audit_log_path = Path(cls.auth_dir) / "auth_audit.log"
        cls.auth_audit = AuthAuditLogger(log_path=cls.audit_log_path)
        cls.client = cls.app.test_client()

        # Complete initial setup with synthetic owner
        cls.owner_user = "synth_dev_owner"
        cls.owner_pass = "P@ssw0rd!2026DevTestStrict"
        btoken = cls.store.get_bootstrap_token()
        cls.store.complete_setup(btoken, cls.owner_user, cls.owner_pass)

    @classmethod
    def tearDownClass(cls):
        # Clean up environment variables
        for key in [
            "NEXUS_LOCAL_DEV_AUTH_BYPASS",
            "NEXUS_ENV",
            "FLASK_ENV",
            "ENVIRONMENT",
            "ENV",
            "NEXUS_AUTH_DIR",
            "NEXUS_CONVERSATIONS_FILE",
            "NEXUS_CONVERSATIONS_PATH",
            "NEXUS_MEMORY_FILE",
            "NEXUS_MEMORY_PATH",
            "NEXUS_SHIELD_DB_PATH",
        ]:
            os.environ.pop(key, None)

        if os.path.exists(cls.temp_dir):
            try:
                shutil.rmtree(cls.temp_dir, ignore_errors=True)
            except Exception:
                pass

    def setUp(self):
        # Clean env state before each test
        for var in ("NEXUS_LOCAL_DEV_AUTH_BYPASS", "NEXUS_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV"):
            os.environ.pop(var, None)

    def tearDown(self):
        for var in ("NEXUS_LOCAL_DEV_AUTH_BYPASS", "NEXUS_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV"):
            os.environ.pop(var, None)

    # =========================================================================
    # 1. UNIT TESTS: dev_bypass helper functions
    # =========================================================================

    def test_01_unit_is_local_dev_auth_bypass_configured(self):
        from core.auth.dev_bypass import is_local_dev_auth_bypass_configured
        self.assertFalse(is_local_dev_auth_bypass_configured())

        for truthy in ("true", "True", "TRUE", "1", "yes", "YES"):
            os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = truthy
            self.assertTrue(is_local_dev_auth_bypass_configured(), f"Failed for {truthy}")

        for falsy in ("false", "0", "no", "", "random_string"):
            os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = falsy
            self.assertFalse(is_local_dev_auth_bypass_configured(), f"Should be false for {falsy}")

    def test_02_unit_is_production_environment(self):
        from core.auth.dev_bypass import is_production_environment
        self.assertFalse(is_production_environment())

        for var in ("NEXUS_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV"):
            for val in ("production", "prod", "Production", "PROD"):
                os.environ[var] = val
                self.assertTrue(is_production_environment(), f"Failed for {var}={val}")
                os.environ.pop(var, None)

        os.environ["NEXUS_ENV"] = "development"
        self.assertFalse(is_production_environment())

    def test_03_unit_is_loopback_ip(self):
        from core.auth.dev_bypass import is_loopback_ip
        self.assertTrue(is_loopback_ip("127.0.0.1"))
        self.assertTrue(is_loopback_ip("127.0.0.2"))
        self.assertTrue(is_loopback_ip("::1"))
        self.assertTrue(is_loopback_ip("localhost"))
        self.assertTrue(is_loopback_ip("testclient"))

        self.assertFalse(is_loopback_ip("192.168.1.100"))
        self.assertFalse(is_loopback_ip("10.0.0.1"))
        self.assertFalse(is_loopback_ip("172.16.0.1"))
        self.assertFalse(is_loopback_ip("0.0.0.0"))
        self.assertFalse(is_loopback_ip(None))
        self.assertFalse(is_loopback_ip(""))

    def test_04_unit_is_loopback_host(self):
        from core.auth.dev_bypass import is_loopback_host
        self.assertTrue(is_loopback_host("localhost"))
        self.assertTrue(is_loopback_host("localhost:5000"))
        self.assertTrue(is_loopback_host("127.0.0.1"))
        self.assertTrue(is_loopback_host("127.0.0.1:5000"))
        self.assertTrue(is_loopback_host("::1"))

        self.assertFalse(is_loopback_host("evil.com"))
        self.assertFalse(is_loopback_host("attacker.com:5000"))
        self.assertFalse(is_loopback_host("192.168.1.1:5000"))
        self.assertFalse(is_loopback_host(None))
        self.assertFalse(is_loopback_host(""))

    def test_05_unit_is_loopback_bind(self):
        from core.auth.dev_bypass import is_loopback_bind
        self.assertTrue(is_loopback_bind("127.0.0.1"))
        self.assertTrue(is_loopback_bind("localhost"))
        self.assertTrue(is_loopback_bind("::1"))

        self.assertFalse(is_loopback_bind("0.0.0.0"))
        self.assertFalse(is_loopback_bind("192.168.1.50"))
        self.assertFalse(is_loopback_bind("example.com"))

    def test_06_unit_evaluate_dev_bypass_all_reasons(self):
        from core.auth.dev_bypass import evaluate_dev_bypass

        # Not configured
        ok, reason, princ = evaluate_dev_bypass(None, "127.0.0.1")
        self.assertFalse(ok)
        self.assertEqual(reason, "DEV_BYPASS_NOT_CONFIGURED")
        self.assertIsNone(princ)

        # Configured under NEXUS_TEST_MODE=1 -> must fail closed
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            ok, reason, princ = evaluate_dev_bypass(None, "127.0.0.1")
            self.assertFalse(ok)
            self.assertEqual(reason, "DEV_BYPASS_TEST_MODE_REJECTED")
            self.assertIsNone(princ)

        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            # Configured, loopback bind -> authorized without request object
            ok, reason, princ = evaluate_dev_bypass(None, "127.0.0.1")
            self.assertTrue(ok)
            self.assertEqual(reason, "DEV_BYPASS_AUTHORIZED")
            self.assertIsNotNone(princ)
            self.assertEqual(princ["role"], "DEVELOPER")

            # Configured, but production env
            with patch.dict(os.environ, {"NEXUS_ENV": "production"}):
                ok, reason, princ = evaluate_dev_bypass(None, "127.0.0.1")
                self.assertFalse(ok)
                self.assertEqual(reason, "DEV_BYPASS_PROD_REJECTED")

            # Configured, but non-loopback bind
            ok, reason, princ = evaluate_dev_bypass(None, "0.0.0.0")
            self.assertFalse(ok)
            self.assertEqual(reason, "DEV_BYPASS_NON_LOOPBACK_BIND_REJECTED")

    def test_07_dev_csrf_token_runtime_unpredictability(self):
        """Token must be dynamically generated via secrets module, not a hardcoded constant."""
        from core.auth.dev_bypass import get_dev_csrf_token
        token = get_dev_csrf_token()
        self.assertIsInstance(token, str)
        self.assertGreaterEqual(len(token), 32)
        self.assertNotEqual(token, "dev-local-csrf-token-bypass")

    def test_08_dev_csrf_token_stability_in_process(self):
        """Token must remain identical and stable across multiple calls within the same process."""
        from core.auth.dev_bypass import get_dev_csrf_token, get_dev_principal
        t1 = get_dev_csrf_token()
        t2 = get_dev_csrf_token()
        self.assertEqual(t1, t2)
        principal = get_dev_principal()
        self.assertEqual(principal["csrf_token"], t1)

    def test_09_dev_csrf_token_changes_on_process_restart(self):
        """Token must change upon process restart / token reset."""
        from core.auth.dev_bypass import get_dev_csrf_token, reset_dev_csrf_token
        t1 = get_dev_csrf_token()
        t2 = reset_dev_csrf_token()
        self.assertNotEqual(t1, t2)
        self.assertGreaterEqual(len(t2), 32)

    # =========================================================================
    # 2. INTEGRATION TESTS: API status & protection
    # =========================================================================

    def test_10_bypass_disabled_fails_closed(self):
        """When NEXUS_LOCAL_DEV_AUTH_BYPASS is false/unset, /api/auth/status reports unauthenticated and protected endpoints return 401."""
        os.environ.pop("NEXUS_LOCAL_DEV_AUTH_BYPASS", None)

        resp = self.client.get("/api/auth/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))
        self.assertFalse(data.get("dev_bypass", False))
        self.assertIsNone(data.get("user"))

        # Protected endpoint must return 401
        res = self.client.get("/api/tasks")
        self.assertEqual(res.status_code, 401)

    def test_11_bypass_enabled_loopback_access_success(self):
        """When NEXUS_LOCAL_DEV_AUTH_BYPASS=true on loopback outside test mode, /api/auth/status returns authenticated and protected endpoints succeed."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            resp = self.client.get("/api/auth/status")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data.get("authenticated"))
            self.assertTrue(data.get("dev_bypass"))
            self.assertEqual(data["user"]["username"], "Local Developer")
            self.assertEqual(data["user"]["role"], "DEVELOPER")
            self.assertTrue(data.get("csrf_token"))

            # Protected endpoint should succeed
            res = self.client.get("/api/tasks")
            self.assertEqual(res.status_code, 200)

            # Ephemeral check: sessions.db must NOT contain any rows for dev_bypass
            conn = sqlite3.connect(str(self.session_db_path))
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM sessions WHERE username = 'Local Developer'")
            count = cursor.fetchone()[0]
            conn.close()
            self.assertEqual(count, 0, "Dev bypass must NOT persist ephemeral session to sessions.db")

    def test_12_bypass_rejected_in_production(self):
        """Bypass must fail closed if NEXUS_ENV=production, even if bypass flag is true."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"
        os.environ["NEXUS_ENV"] = "production"

        resp = self.client.get("/api/auth/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))
        self.assertFalse(data.get("dev_bypass", False))

        res = self.client.get("/api/tasks")
        self.assertEqual(res.status_code, 401)

    def test_13_bypass_rejected_in_flask_env_production(self):
        """Bypass must fail closed if FLASK_ENV=production, even if bypass flag is true."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"
        os.environ["FLASK_ENV"] = "production"

        resp = self.client.get("/api/auth/status")
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))

        res = self.client.get("/api/tasks")
        self.assertEqual(res.status_code, 401)

    def test_14_bypass_rejected_for_remote_client_ip(self):
        """Bypass must reject any client with non-loopback remote_addr."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"

        resp = self.client.get("/api/auth/status", environ_overrides={"REMOTE_ADDR": "192.168.1.150"})
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))

        res = self.client.get("/api/tasks", environ_overrides={"REMOTE_ADDR": "192.168.1.150"})
        self.assertEqual(res.status_code, 401)

    def test_15_bypass_rejected_for_untrusted_host_header(self):
        """Bypass must reject requests with an untrusted external Host header."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"

        # Host header validation kicks in early
        resp = self.client.get("/api/tasks", headers={"Host": "attacker.malicious.com"})
        self.assertIn(resp.status_code, (400, 401))

    def test_16_client_side_headers_cannot_spoof_bypass(self):
        """Client sending spoofed headers cannot activate bypass when disabled on server."""
        os.environ.pop("NEXUS_LOCAL_DEV_AUTH_BYPASS", None)

        spoof_headers = {
            "X-Dev-Bypass": "true",
            "X-Local-Dev": "1",
            "X-Nexus-Auth-Bypass": "true",
            "X-Role": "ADMIN",
        }
        resp = self.client.get("/api/tasks", headers=spoof_headers)
        self.assertEqual(resp.status_code, 401)

    def test_17_admin_endpoints_strictly_forbidden_under_dev_bypass(self):
        """Dev principal (role='DEVELOPER') must receive 403 Forbidden on all administrative endpoints."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            admin_endpoints = [
                ("/api/shield/policies", "POST", {"policy_id": "test"}),
                ("/api/shield/actions", "POST", {"action_id": "test"}),
                ("/api/shield/mode", "POST", {"mode": "enforcing"}),
                ("/api/shield/devices/enroll", "POST", {"device_id": "dev-1"}),
                ("/api/shield/devices/revoke", "POST", {"device_id": "dev-1"}),
                ("/api/auth/revoke-all", "POST", {}),
            ]

            from core.auth.dev_bypass import get_dev_csrf_token
            valid_token = get_dev_csrf_token()
            for path, method, payload in admin_endpoints:
                if method == "POST":
                    res = self.client.post(path, json=payload, headers={"X-CSRF-Token": valid_token})
                    self.assertEqual(res.status_code, 403, f"Expected 403 on admin path {path}, got {res.status_code}")
                    data = res.get_json()
                    self.assertIn("Administrative privileges required", data.get("error", ""))

    def test_18_cross_origin_mutating_requests_rejected_under_dev_bypass(self):
        """Mutating requests with an external Origin or Referer header must be rejected with 403."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            headers = {
                "Origin": "https://attacker.evil.com",
                "Referer": "https://attacker.evil.com/page",
            }
            res = self.client.post("/api/shield/refresh", json={}, headers=headers)
            self.assertEqual(res.status_code, 403)
            data = res.get_json()
            self.assertIn("Untrusted cross-origin request rejected", data.get("error", ""))

    def test_19_normal_owner_authentication_unaffected(self):
        """Existing owner login and admin functionality work completely unaffected by dev bypass."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            # Login as synthetic owner
            login_resp = self.client.post("/api/auth/login", json={
                "username": self.owner_user,
                "password": self.owner_pass,
            })
            self.assertEqual(login_resp.status_code, 200)
            login_data = login_resp.get_json()
            self.assertTrue(login_data["success"])
            csrf_token = login_data["csrf_token"]

            # Status should now report real owner session (not dev bypass)
            status_resp = self.client.get("/api/auth/status")
            status_data = status_resp.get_json()
            self.assertTrue(status_data["authenticated"])
            self.assertFalse(status_data["dev_bypass"])
            self.assertEqual(status_data["user"]["username"], self.owner_user)
            self.assertEqual(status_data["user"]["role"], "ADMIN")

            # Admin operation should succeed for real owner
            admin_res = self.client.post(
                "/api/shield/mode",
                json={"mode": "permissive"},
                headers={"X-CSRF-Token": csrf_token}
            )
            self.assertIn(admin_res.status_code, (200, 400))  # 200 or mode validation, not 403

            # Logout works
            logout_resp = self.client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token})
            self.assertEqual(logout_resp.status_code, 200)

            # After logout, falls back to dev bypass
            fallback_resp = self.client.get("/api/auth/status")
            fallback_data = fallback_resp.get_json()
            self.assertTrue(fallback_data["authenticated"])
            self.assertTrue(fallback_data["dev_bypass"])

    def test_20_audit_logging_under_dev_bypass(self):
        """Bypass activity is logged into auth audit without leaking credentials."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            # Make status and protected calls
            self.client.get("/api/auth/status")
            self.client.get("/api/tasks")

            # Check log file
            self.assertTrue(self.audit_log_path.exists())
            with open(self.audit_log_path, "r", encoding="utf-8") as f:
                log_contents = f.read()

            self.assertIn("LOCAL_DEV_AUTH_BYPASS", log_contents)
            self.assertIn("Local Developer", log_contents)
            # Verify no sensitive password leaked
            self.assertNotIn(self.owner_pass, log_contents)

    def test_21_dev_bypass_mutating_requests_require_valid_csrf(self):
        """Mutating requests under dev bypass must strictly validate X-CSRF-Token."""
        from core.auth.dev_bypass import get_dev_csrf_token
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            valid_token = get_dev_csrf_token()

            # 1. Missing token must be rejected with 403
            res_missing = self.client.post("/api/shield/refresh", json={})
            self.assertEqual(res_missing.status_code, 403)
            self.assertIn("CSRF verification failed", res_missing.get_json().get("error", ""))

            # 2. Invalid/bogus token must be rejected with 403
            res_invalid = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={"X-CSRF-Token": "invalid_bogus_token"}
            )
            self.assertEqual(res_invalid.status_code, 403)
            self.assertIn("CSRF verification failed", res_invalid.get_json().get("error", ""))

            # 3. Mismatched token must be rejected with 403
            mismatched_token = valid_token[:-1] + ("A" if valid_token[-1] != "A" else "B")
            res_mismatched = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={"X-CSRF-Token": mismatched_token}
            )
            self.assertEqual(res_mismatched.status_code, 403)
            self.assertIn("CSRF verification failed", res_mismatched.get_json().get("error", ""))

            # 4. Valid runtime token must succeed with 200
            res_valid = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={"X-CSRF-Token": valid_token}
            )
            self.assertEqual(res_valid.status_code, 200)

    def test_22_dev_bypass_missing_origin_and_referer_requires_csrf(self):
        """Omitting Origin and Referer must NOT bypass CSRF token validation."""
        from core.auth.dev_bypass import get_dev_csrf_token
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            valid_token = get_dev_csrf_token()

            # Explicitly ensure no Origin or Referer
            res_no_headers = self.client.post(
                "/api/shield/refresh",
                json={},
                environ_overrides={"HTTP_ORIGIN": "", "HTTP_REFERER": ""}
            )
            self.assertEqual(res_no_headers.status_code, 403, "Missing Origin/Referer must not bypass CSRF check")

            # Supplying valid token without Origin/Referer succeeds
            res_with_token = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={"X-CSRF-Token": valid_token},
                environ_overrides={"HTTP_ORIGIN": "", "HTTP_REFERER": ""}
            )
            self.assertEqual(res_with_token.status_code, 200)

    def test_23_dev_bypass_external_origin_rejected_even_with_valid_token(self):
        """Cross-origin requests from external origin must be rejected with 403 even if token is present."""
        from core.auth.dev_bypass import get_dev_csrf_token
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            valid_token = get_dev_csrf_token()
            res = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={
                    "Origin": "https://malicious-website.com",
                    "X-CSRF-Token": valid_token
                }
            )
            self.assertEqual(res.status_code, 403)
            self.assertIn("Untrusted cross-origin request rejected", res.get_json().get("error", ""))

    def test_24_dev_bypass_valid_local_origin_with_token_succeeds(self):
        """Valid local application request with loopback Origin and valid token succeeds."""
        from core.auth.dev_bypass import get_dev_csrf_token
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "0", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            valid_token = get_dev_csrf_token()
            res = self.client.post(
                "/api/shield/refresh",
                json={},
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "Referer": "http://127.0.0.1:3000/",
                    "X-CSRF-Token": valid_token
                }
            )
            self.assertEqual(res.status_code, 200)

    def test_25_dev_bypass_rejected_for_reverse_proxy_forwarded_for(self):
        """Bypass must reject requests with non-loopback X-Forwarded-For reverse proxy header."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"

        resp = self.client.get("/api/auth/status", headers={"X-Forwarded-For": "203.0.113.195"})
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))
        self.assertFalse(data.get("dev_bypass", False))

        res = self.client.get("/api/tasks", headers={"X-Forwarded-For": "203.0.113.195"})
        self.assertEqual(res.status_code, 401)

    def test_26_dev_bypass_rejected_for_reverse_proxy_real_ip(self):
        """Bypass must reject requests with non-loopback X-Real-IP reverse proxy header."""
        os.environ["NEXUS_LOCAL_DEV_AUTH_BYPASS"] = "true"

        resp = self.client.get("/api/auth/status", headers={"X-Real-IP": "198.51.100.22"})
        data = resp.get_json()
        self.assertFalse(data.get("authenticated"))
        self.assertFalse(data.get("dev_bypass", False))

        res = self.client.get("/api/tasks", headers={"X-Real-IP": "198.51.100.22"})
        self.assertEqual(res.status_code, 401)

    def test_27_login_route_accessible_publicly_serves_hud(self):
        """Public fallback /login route must be accessible without prior authentication and return 200."""
        os.environ.pop("NEXUS_LOCAL_DEV_AUTH_BYPASS", None)
        resp = self.client.get("/login")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"<!DOCTYPE html>", resp.data)
        self.assertIn(b"nexus-auth-overlay", resp.data)

    def test_28_test_mode_always_rejects_dev_bypass(self):
        """NEXUS_TEST_MODE=1 must fail closed even when NEXUS_LOCAL_DEV_AUTH_BYPASS=true."""
        with patch.dict(os.environ, {"NEXUS_TEST_MODE": "1", "NEXUS_LOCAL_DEV_AUTH_BYPASS": "true"}):
            resp = self.client.get("/api/auth/status")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertFalse(data.get("authenticated"))
            self.assertFalse(data.get("dev_bypass", False))

            res = self.client.get("/api/tasks")
            self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
