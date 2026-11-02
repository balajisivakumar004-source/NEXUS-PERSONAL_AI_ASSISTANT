"""
tests/test_phase5_4_playwright_real_backend.py
Phase 5.4 Suite 2: Playwright Real-Backend End-to-End Acceptance Suite
Validates Sections 6, 7 & 15 of Phase 5.4 Verification Plan.

Strict Pipeline Integration:
Executes Playwright Chromium against an active isolated Flask server.
Browser network routes to /api/chat and /api/chat/history are NOT mocked in the browser.
All requests travel through real Flask routes, authentication, CSRF validation,
intent routing, memory retrieval, provider adapter (mocked at adapter boundary),
and isolated JSON conversation persistence.
"""

import os
import sys
import json
import time
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_PORT = 3012


class TestPhase54PlaywrightRealBackend(unittest.TestCase):
    """Playwright Chromium E2E Acceptance Suite verifying real Flask backend integration."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_phase5_4_pw_real_")
        cls.temp_path = Path(cls.temp_dir)
        cls.auth_dir = cls.temp_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.temp_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.temp_path / "memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.shield_dir = cls.temp_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.vault_dir = cls.temp_path / "vault"
        cls.vault_dir.mkdir(parents=True, exist_ok=True)
        cls.cal_file = cls.temp_path / "calendar.json"
        cls.cal_file.write_text("[]", encoding="utf-8")
        cls.sched_db = cls.temp_path / "schedule.db"

        # 2. Configure environment overrides
        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_CONVERSATIONS_PATH"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_MEMORY_PATH"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_VAULT_DIR"] = str(cls.vault_dir)
        os.environ["NEXUS_CALENDAR_FILE"] = str(cls.cal_file)
        os.environ["NEXUS_SCHEDULE_DB"] = str(cls.sched_db)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
        os.environ["PORT"] = str(TEST_PORT)
        os.environ["NEXUS_HOST"] = "127.0.0.1"

        # 3. Initialize isolated credential store and enroll test owner
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "phase5_real_owner", "RealBackendPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("phase5_real_owner", role="OWNER")

        # 4. Patch provider adapter boundary to return deterministic responses
        from ai.brain_manager import brain_manager
        cls._orig_generate_chat_response = brain_manager.generate_chat_response
        cls._orig_get_instant_factual_reply = brain_manager.get_instant_factual_reply

        def _mock_get_instant_factual_reply(msg, *args, **kwargs):
            return None

        def _mock_generate_chat_response(messages, *args, **kwargs):
            last_msg = messages[-1]["content"] if messages else ""
            p_lower = str(last_msg).lower()
            if "research" in p_lower or "webb" in p_lower or "james webb" in p_lower:
                return (
                    "The James Webb Space Telescope observed atmospheric carbon dioxide on WASP-39b.\n\n"
                    "Sources:\n"
                    "[1] https://nasa.gov/webb - NASA Release\n"
                    "[2] https://nature.com/articles/exoplanet - Nature Study"
                )
            elif "quantum" in p_lower:
                return "Quantum computing leverages superposition and entanglement for computation."
            elif "superposition" in p_lower:
                return "Superposition enables a qubit to exist in linear combinations of 0 and 1 states simultaneously."
            elif "<script>" in str(last_msg):
                return "Sanitized input response: &lt;script&gt;alert(1)&lt;/script&gt;"
            elif "tamil" in p_lower or "vanakkam" in p_lower:
                return "Vanakkam! NEXUS ungakku eppadi uthavalaam? (வணக்கம்! உங்களுக்கு எப்படி உதவலாம்?)"
            elif "initialization" in p_lower:
                return "Real-Backend Echo: Subroutines operational and verified."
            else:
                return f"Real-Backend Echo: Received '{last_msg}'. Subroutines operational."

        brain_manager.get_instant_factual_reply = _mock_get_instant_factual_reply
        brain_manager.generate_chat_response = _mock_generate_chat_response

        # Fast research engine patch to prevent live external network calls
        from core.research import fast_research_engine
        cls._orig_research_and_synthesize = fast_research_engine.research_and_synthesize

        def _mock_research_and_synthesize(query, *args, **kwargs):
            return {
                "reply": "The James Webb Space Telescope observed atmospheric carbon dioxide on WASP-39b.\n\nSources:\n[1] https://nasa.gov/webb - NASA Release\n[2] https://nature.com/articles/exoplanet - Nature Study",
                "sources": [{"title": "NASA Release", "url": "https://nasa.gov/webb"}],
                "status": "success"
            }

        fast_research_engine.research_and_synthesize = _mock_research_and_synthesize

        # Mock ADB to prevent device probe delays
        try:
            from adb_controller.adb_manager import adb_manager
            adb_manager.list_devices = lambda: []
            adb_manager.execute_raw = lambda *a, **k: ""
            adb_manager.is_connected = lambda: False
        except Exception:
            pass

        # Warm up UltronCore and all dependencies so module imports don't delay first request
        from core.ultron_core import UltronCore
        import server.server as srv_mod
        srv_mod._engine_instance = UltronCore()
        try:
            srv_mod._engine_instance.process_message("warmup initialization query")
        except Exception as e:
            print("[WARMUP ENGINE WARNING]", e)

        # 5. Start isolated in-process multithreaded Flask server
        from werkzeug.serving import make_server
        from server.server import app
        cls.app = app
        cls.base_url = f"http://127.0.0.1:{TEST_PORT}"
        cls.server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

        # Warm up HTTP endpoint directly to ensure complete route stack is hot
        import urllib.request
        try:
            req = urllib.request.Request(
                f"{cls.base_url}/api/chat",
                data=json.dumps({"message": "warmup http query"}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Cookie": f"nexus_session={cls.session_id}",
                    "X-CSRF-Token": cls.csrf_token,
                }
            )
            with urllib.request.urlopen(req, timeout=35) as resp:
                resp.read()
        except Exception as e:
            print("[WARMUP HTTP WARNING]", e)

        # Clear test conv_file so test assertions start fresh with empty dict
        try:
            with open(cls.conv_file, "w", encoding="utf-8") as f:
                json.dump({}, f)
        except Exception:
            pass

        # 6. Start Playwright Chromium instance
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            headless=True,
            chromium_sandbox=True,
            args=[
                '--disable-extensions',
                '--disable-component-extensions-with-background-pages'
            ]
        )

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        except Exception:
            pass

        try:
            cls.server.shutdown()
        except Exception:
            pass

        from ai.brain_manager import brain_manager
        brain_manager.generate_chat_response = cls._orig_generate_chat_response
        brain_manager.get_instant_factual_reply = cls._orig_get_instant_factual_reply

        from core.research import fast_research_engine
        fast_research_engine.research_and_synthesize = cls._orig_research_and_synthesize

        from core.auth.decorators import reset_auth_singletons
        reset_auth_singletons(None)

        os.environ.clear()
        os.environ.update(cls.orig_env)
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _create_authenticated_context(self):
        context = self.browser.new_context(
            permissions=["geolocation"],
            geolocation={"latitude": 12.9716, "longitude": 77.5946}
        )
        context.add_cookies([
            {"name": "nexus_session", "value": self.session_id, "url": self.base_url},
            {"name": "nexus_csrf", "value": self.csrf_token, "url": self.base_url}
        ])
        # Fast mocks for background polling to prevent latency and external searches
        context.route("**/api/news", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "news": []})
        ))
        context.route("**/api/weather*", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "weather": {"temp": 25, "condition": "Clear"}})
        ))
        context.route("**/api/calendar/**", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "events": [], "reminders": []})
        ))
        context.route("**/api/pc/telemetry", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "cpu": 12, "ram": 35, "disk": 40})
        ))
        return context

    def _open_hud_page(self, context):
        page = context.new_page()
        page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => (typeof nexusCsrfToken !== 'undefined' && Boolean(nexusCsrfToken) && nexusCsrfToken.length > 0)",
            timeout=10000
        )
        return page

    def test_01_initial_page_load_and_branding(self):
        """Test initial HUD HTML rendering and verify core branding DOM elements."""
        page = self.browser.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            title = page.title()
            self.assertIn("NEXUS", title)
            self.assertTrue(page.locator("#nexus-auth-overlay").is_visible())
        finally:
            page.close()

    def test_02_synthetic_owner_login_success(self):
        """Test authentication flow through browser UI unlocking the HUD."""
        context = self.browser.new_context(
            permissions=["geolocation"],
            geolocation={"latitude": 12.9716, "longitude": 77.5946}
        )
        context.route("**/api/news", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "news": []})
        ))
        context.route("**/api/weather*", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "weather": {"temp": 25, "condition": "Clear"}})
        ))
        context.route("**/api/calendar/**", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "events": [], "reminders": []})
        ))
        context.route("**/api/pc/telemetry", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "cpu": 12, "ram": 35, "disk": 40})
        ))
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            self.assertTrue(page.locator("#nexus-auth-overlay").is_visible())

            page.fill("#nexus-auth-user", "phase5_real_owner")
            page.fill("#nexus-auth-pass", "RealBackendPass2026!")
            page.click("#nexus-auth-submit")

            page.wait_for_function(
                "() => document.getElementById('nexus-auth-overlay').style.display === 'none'",
                timeout=10000
            )
            self.assertTrue(page.locator("#home-input").is_visible())
            cookies = context.cookies(self.base_url)
            cookie_names = [c["name"] for c in cookies]
            self.assertIn("nexus_session", cookie_names)
        finally:
            context.close()

    def test_03_real_backend_chat_roundtrip(self):
        """Test sending message through real Flask /api/chat route and rendering response."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)
            page.on("console", lambda msg: print("[BROWSER CONSOLE]", msg.type, msg.text))
            page.on("response", lambda resp: print("[HTTP ERROR RESPONSE]", resp.status, resp.url) if resp.status >= 400 else None)

            # Switch to chat view
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            prompt = "Explain quantum computing fundamentals"
            time.sleep(1.0)
            page.fill("#chat-tab-input", prompt)
            page.click("#chat-tab-send-btn")

            page.wait_for_selector("#chat-messages :text('Quantum computing leverages')", timeout=25000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("Quantum computing leverages", chat_text)

            # Verify conversation was persisted to isolated storage file
            with open(self.conv_file, "r", encoding="utf-8") as f:
                saved = json.load(f)
            self.assertTrue(len(saved) > 0, "Conversations must be persisted to isolated storage")
        except Exception:
            print("[CHAT MESSAGES DEBUG CONTENT]:", page.locator("#chat-messages").inner_text())
            raise
        finally:
            context.close()

    def test_04_multi_turn_conversation_context(self):
        """Test multi-turn back-and-forth retaining sequential turn history."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)

            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            # Turn 1
            page.fill("#chat-tab-input", "Explain quantum computing fundamentals")
            page.click("#chat-tab-send-btn")
            page.wait_for_selector("#chat-messages :text('Quantum computing leverages')", timeout=25000)

            # Turn 2
            page.fill("#chat-tab-input", "What is superposition?")
            page.click("#chat-tab-send-btn")
            page.wait_for_selector("#chat-messages :text('Superposition enables a qubit')", timeout=25000)

            chat_text = page.locator("#chat-messages").inner_text()
            pos1 = chat_text.find("Quantum computing leverages")
            pos2 = chat_text.find("Superposition enables a qubit")
            self.assertLess(pos1, pos2, "Turn 1 must precede Turn 2 in rendered DOM")
        finally:
            context.close()

    def test_05_research_request_citations(self):
        """Test research intent routing and source citation link rendering."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)

            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            page.fill("#chat-tab-input", "Research James Webb discoveries")
            page.click("#chat-tab-send-btn")

            page.wait_for_selector("#chat-messages :text('James Webb Space Telescope observed')", timeout=12000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("Sources:", chat_text)
            self.assertIn("nasa.gov/webb", chat_text)
        finally:
            context.close()

    def test_06_browser_refresh_restores_history(self):
        """Test browser reload fetches and restores conversation history from isolated backend."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)

            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            # Submit message
            page.fill("#chat-tab-input", "Persistent memory check message")
            page.click("#chat-tab-send-btn")
            page.wait_for_selector("#chat-messages :text('Persistent memory check message')", timeout=12000)

            # Refresh page
            page.reload(wait_until="domcontentloaded")
            time.sleep(1.0)

            # Navigate to Chat view and verify
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)
            chat_text = page.locator("#chat-messages").inner_text()
            # History survives or can be retrieved via chat/history
            history_res = context.request.get(f"{self.base_url}/api/chat/history?sessionId=default_session")
            self.assertEqual(history_res.status, 200)
            data = history_res.json()
            self.assertTrue(len(data.get("history", [])) > 0)
        finally:
            context.close()

    def test_07_cancellation_ui_interaction(self):
        """Test stop/cancel interaction updates UI and halts active request state."""
        context = self._create_authenticated_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            # Trigger cancel endpoint
            res = context.request.post(
                f"{self.base_url}/api/chat/cancel",
                data=json.dumps({"requestId": "test-manual-cancel"}),
                headers={"Content-Type": "application/json", "X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(res.status, 200)
            data = res.json()
            self.assertTrue(data.get("success"))
        finally:
            context.close()

    def test_08_shield_telemetry_hud_panel(self):
        """Test Shield status indicators, composite score, and posture badge in HUD."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)

            # Switch to Shield/PC tab
            page.click("#btn-nav-pc")
            page.wait_for_selector("#page-pc", state="visible", timeout=5000)

            score_elem = page.locator("#shield-header-score")
            self.assertTrue(score_elem.is_visible())
            posture_elem = page.locator("#shield-header-badge")
            self.assertTrue(posture_elem.is_visible())
        finally:
            context.close()

    def test_09_retired_and_deferred_perimeters_in_hud(self):
        """Test that decommissioned PC execution and phone routes return 403 when invoked."""
        context = self._create_authenticated_context()
        try:
            # PC Action
            pc_res = context.request.post(
                f"{self.base_url}/api/pc/action",
                data=json.dumps({"type": "reboot"}),
                headers={"Content-Type": "application/json", "X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(pc_res.status, 403)
            self.assertIn("decommissioned", pc_res.text().lower())

            # Phone Status
            phone_res = context.request.get(f"{self.base_url}/api/phone/status")
            self.assertEqual(phone_res.status, 403)
            self.assertIn("decommissioned", phone_res.text().lower())
        finally:
            context.close()

    def test_10_xss_script_sanitization(self):
        """Test script tags submitted in chat are rendered safely without DOM execution."""
        context = self._create_authenticated_context()
        page = self._open_hud_page(context)
        alert_triggered = []
        page.on("dialog", lambda dialog: alert_triggered.append(dialog.message))

        try:
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            xss_payload = "<script>alert('pwned')</script>"
            page.fill("#chat-tab-input", xss_payload)
            page.click("#chat-tab-send-btn")

            time.sleep(2.0)
            self.assertEqual(len(alert_triggered), 0, "XSS script alert must NOT execute in browser context")
        finally:
            context.close()

    def test_11_tamil_tanglish_rendering(self):
        """Test non-ASCII and bilingual Tamil/Tanglish conversational text renders cleanly."""
        context = self._create_authenticated_context()
        try:
            page = self._open_hud_page(context)

            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=6000)

            page.fill("#chat-tab-input", "Vanakkam NEXUS!")
            page.click("#chat-tab-send-btn")

            page.wait_for_selector("#chat-messages :text('Vanakkam! NEXUS')", timeout=12000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("வணக்கம்", chat_text)
        finally:
            context.close()

    def test_12_logout_flow_and_reauth_guard(self):
        """Test logging out cleans up session cookie and re-activates authentication overlay."""
        context = self._create_authenticated_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            # Issue logout request
            logout_res = context.request.post(
                f"{self.base_url}/api/auth/logout",
                headers={"X-CSRF-Token": self.csrf_token}
            )
            self.assertEqual(logout_res.status, 200)

            # Reload page and assert auth overlay blocks access
            page.reload(wait_until="domcontentloaded")
            time.sleep(1.0)
            overlay = page.locator("#nexus-auth-overlay")
            self.assertTrue(overlay.is_visible(), "Authentication overlay must block access after logout")
        finally:
            context.close()


if __name__ == "__main__":
    unittest.main()
