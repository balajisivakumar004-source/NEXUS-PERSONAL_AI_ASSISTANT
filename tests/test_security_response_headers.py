import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestSecurityResponseHeaders(unittest.TestCase):
    """Focused MAINT-E-01 tests for baseline HTTP security response headers."""

    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_maint_e01_")
        cls.tmp_root = Path(cls._tmp_dir.name)
        for sub in ("auth", "logs", "vault", "shield", "schedule", "memory"):
            (cls.tmp_root / sub).mkdir(parents=True, exist_ok=True)

        cls._env_patcher = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(cls.tmp_root),
                "NEXUS_AUTH_DIR": str(cls.tmp_root / "auth"),
                "NEXUS_LOG_DIR": str(cls.tmp_root / "logs"),
                "NEXUS_VAULT_DIR": str(cls.tmp_root / "vault"),
                "NEXUS_VAULT_DB": str(cls.tmp_root / "vault" / "vault.db"),
                "NEXUS_MEMORY_FILE": str(cls.tmp_root / "memory" / "memory.json"),
                "NEXUS_SCHEDULE_DB": str(cls.tmp_root / "schedule" / "schedule.db"),
            },
            clear=False,
        )
        cls._env_patcher.start()

        import server.server as srv
        cls.srv = srv
        cls.app = srv.app
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls._env_patcher.stop()
        cls._tmp_dir.cleanup()

    def _assert_security_headers(self, resp, *, frame_options="SAMEORIGIN"):
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), frame_options)
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")

    def test_hook_registered_exactly_once(self):
        hooks = self.app.after_request_funcs.get(None, [])
        matching = [fn for fn in hooks if fn.__name__ == "apply_security_response_headers"]
        self.assertEqual(len(matching), 1)

    def test_public_html_and_json_responses(self):
        html_resp = self.client.get("/", headers={"Host": "localhost:3000"})
        self.assertEqual(html_resp.status_code, 200)
        self._assert_security_headers(html_resp)
        html_resp.close()

        json_resp = self.client.get("/api/auth/status", headers={"Host": "localhost:3000"})
        self.assertEqual(json_resp.status_code, 200)
        self.assertIn("application/json", json_resp.content_type)
        self._assert_security_headers(json_resp)

    def test_auth_failure_and_before_request_early_rejections(self):
        unauth_resp = self.client.get("/api/vault/files", headers={"Host": "localhost:3000"})
        self.assertEqual(unauth_resp.status_code, 401)
        self._assert_security_headers(unauth_resp)

        bad_host_resp = self.client.get("/api/auth/status", headers={"Host": "evil.example:3000"})
        self.assertEqual(bad_host_resp.status_code, 400)
        self._assert_security_headers(bad_host_resp)

        forbidden_resp = self.client.get("/data/secret.db", headers={"Host": "localhost:3000"})
        self.assertEqual(forbidden_resp.status_code, 403)
        self._assert_security_headers(forbidden_resp)

        decomm_resp = self.client.post("/api/pc/action", headers={"Host": "localhost:3000"})
        self.assertIn(decomm_resp.status_code, (401, 403))
        self._assert_security_headers(decomm_resp)

    def test_flask_404_and_500_responses(self):
        not_found_resp = self.client.get(
            "/nonexistent_maint_e01_page.html",
            headers={"Host": "localhost:3000"},
        )
        self.assertEqual(not_found_resp.status_code, 404)
        self._assert_security_headers(not_found_resp)

        with self.app.test_request_context("/api/auth/status"):
            resp_404, status_404 = self.srv.handle_not_found(None)
            processed_404 = self.app.process_response(resp_404)
            self.assertEqual(status_404, 404)
            self._assert_security_headers(processed_404)

            resp_500, status_500 = self.srv.handle_server_error(RuntimeError("simulated"))
            processed_500 = self.app.process_response(resp_500)
            self.assertEqual(status_500, 500)
            self._assert_security_headers(processed_500)

    def test_static_200_and_304_responses(self):
        static_resp = self.client.get("/jarvis_ui.html", headers={"Host": "localhost:3000"})
        self.assertEqual(static_resp.status_code, 200)
        self._assert_security_headers(static_resp)
        etag = static_resp.headers.get("ETag")
        self.assertTrue(etag)
        static_resp.close()

        not_mod_resp = self.client.get(
            "/jarvis_ui.html",
            headers={"Host": "localhost:3000", "If-None-Match": etag},
        )
        self.assertEqual(not_mod_resp.status_code, 304)
        self._assert_security_headers(not_mod_resp)

    def test_cors_options_preflight_unchanged(self):
        preflight = self.client.options(
            "/api/auth/status",
            headers={
                "Host": "localhost:3000",
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
            },
        )
        self.assertIn(preflight.status_code, (200, 204))
        self.assertEqual(preflight.headers.get("Access-Control-Allow-Origin"), "http://localhost:3000")
        self._assert_security_headers(preflight)

    def test_same_origin_pdf_preview_retains_sameorigin(self):
        pdf_path = self.tmp_root / "vault" / "sample.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n%test\n")

        with mock.patch(
            "core.vault_service.vault_service.vault_dir",
            str(self.tmp_root / "vault"),
        ), mock.patch(
            "core.vault_service.vault_service.get_file",
            return_value={
                "id": "pdf-1",
                "original_name": "sample.pdf",
                "storage_filename": "sample.pdf",
                "mime_type": "application/pdf",
            },
        ), mock.patch(
            "core.vault_service.vault_service._validate_safe_path",
            return_value=str(pdf_path),
        ), mock.patch(
            "server.server.get_request_session",
            return_value=({"username": "tester", "csrf_token": "tok"}, "bearer"),
        ):
            pdf_resp = self.client.get(
                "/api/vault/view/pdf-1",
                headers={"Host": "localhost:3000"},
            )
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertIn("application/pdf", pdf_resp.content_type)
            self._assert_security_headers(pdf_resp, frame_options="SAMEORIGIN")
            pdf_resp.close()

    def test_setdefault_preserves_explicit_headers_and_response_identity(self):
        with self.app.test_request_context("/"):
            resp = self.app.make_response(("body-ok", 200))
            resp.set_cookie("session_test", "abc", httponly=True)
            resp.headers["X-Content-Type-Options"] = "custom-nosniff"
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["Referrer-Policy"] = "strict-origin"

            returned = self.srv.apply_security_response_headers(resp)
            self.assertIs(returned, resp)
            self.assertEqual(returned.status_code, 200)
            self.assertEqual(returned.get_data(as_text=True), "body-ok")
            self.assertIn("session_test=abc", returned.headers.get("Set-Cookie", ""))
            self.assertEqual(returned.headers.get("X-Content-Type-Options"), "custom-nosniff")
            self.assertEqual(returned.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(returned.headers.get("Referrer-Policy"), "strict-origin")


if __name__ == "__main__":
    unittest.main()
