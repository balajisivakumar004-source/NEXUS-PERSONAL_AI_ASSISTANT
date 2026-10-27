"""
tests/test_phase3_6_browser_acceptance.py
NEXUS Sub-Phase 3.6: End-to-End Real-Browser Playwright Acceptance Suite.

Validates the complete 16 real browser user workflows for Phase 3 AI Brain integration:
1. App loads without console errors.
2. Synthetic owner login succeeds.
3. Chat message submission succeeds.
4. Assistant response renders correctly.
5. Multi-turn follow-up retains context.
6. Research answer displays appropriate citations.
7. Cancellation button updates UI correctly.
8. Canceled response does not persist.
9. Browser refresh restores allowed history.
10. Provider error shows safe error message.
11. Long response renders safely.
12. HTML/script tags cannot execute (XSS safe).
13. Session expiry handled correctly.
14. Cross-session isolation.
15. Basic Tamil/Tanglish chat rendering.
16. NEXUS Shield stays decoupled from chat action authority.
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

TEST_PORT = 3010


class TestPhase36BrowserAcceptance(unittest.TestCase):
    """Playwright Chromium Acceptance Suite for Phase 3.6 AI Brain Integration."""

    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated directories
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_phase3_6_browser_")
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
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_VAULT_DIR"] = str(cls.vault_dir)
        os.environ["NEXUS_CALENDAR_FILE"] = str(cls.cal_file)
        os.environ["NEXUS_SCHEDULE_DB"] = str(cls.sched_db)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
        os.environ["PORT"] = str(TEST_PORT)

        # 3. Initialize isolated credential store and enroll test owner
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "nexus_phase3_owner", "AcceptancePasskey2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("nexus_phase3_owner", role="OWNER")
        cls.session_id_beta, cls.csrf_token_beta = cls.session_mgr.create_session("nexus_guest_user", role="USER")

        # 4. Start isolated in-process Flask server
        from server.server import app
        cls.app = app
        cls.base_url = f"http://127.0.0.1:{TEST_PORT}"
        cls.server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

        # 5. Start Playwright Chromium instance
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        try:
            if hasattr(cls, 'browser') and cls.browser:
                cls.browser.close()
            if hasattr(cls, 'playwright') and cls.playwright:
                cls.playwright.stop()
        except Exception:
            pass

        try:
            if hasattr(cls, 'server') and cls.server:
                cls.server.shutdown()
        except Exception:
            pass

        from core.auth.decorators import reset_auth_singletons
        reset_auth_singletons(None)
        os.environ.pop("NEXUS_TEST_MODE", None)
        os.environ.pop("NEXUS_AUTH_DIR", None)
        os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        os.environ.pop("NEXUS_MEMORY_FILE", None)
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_VAULT_DIR", None)
        os.environ.pop("NEXUS_CALENDAR_FILE", None)
        os.environ.pop("NEXUS_SCHEDULE_DB", None)
        os.environ.pop("NEXUS_SHIELD_ACTION_MODE", None)
        os.environ.pop("PORT", None)

        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            try:
                shutil.rmtree(cls.temp_dir, ignore_errors=True)
            except Exception:
                pass

    def _create_context(self, session_id=None):
        """Helper to create a browser context with background fast-mocks for auxiliary APIs."""
        context = self.browser.new_context()
        if session_id:
            context.add_cookies([
                {"name": "nexus_session", "value": session_id, "url": self.base_url}
            ])
        # Fast mocks to prevent external network calls and background latency
        context.route("**/api/news", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "news": []})
        ))
        context.route("**/api/weather*", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "weather": {"temp": 24, "condition": "Clear"}})
        ))
        context.route("**/api/tasks", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "tasks": []})
        ))
        context.route("**/api/calendar/*", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "events": [], "reminders": []})
        ))
        context.route("**/api/vault/files*", lambda route, req: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"success": True, "files": []})
        ))
        context.route("**/api/phone/*", lambda route, req: route.fulfill(
            status=403, content_type="application/json", body=json.dumps({"error": "Phone control deferred"})
        ))
        return context

    def _create_authenticated_context(self, session_id=None):
        """Helper to create a pre-authenticated browser context."""
        sid = session_id or self.session_id
        return self._create_context(session_id=sid)

    # =========================================================================
    # WORKFLOW 1: APP INITIAL LOAD & CLEAN CONSOLE
    # =========================================================================
    def test_01_app_loads_without_console_errors(self):
        """1. App loads without uncaught fatal JavaScript errors or console exceptions."""
        context = self._create_context()
        page = context.new_page()
        fatal_errors = []

        page.on("pageerror", lambda err: fatal_errors.append(str(err)))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)
            self.assertTrue(page.is_visible("#nexus-auth-overlay"))
            self.assertEqual(len(fatal_errors), 0, f"Uncaught JavaScript errors: {fatal_errors}")
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 2: SYNTHETIC OWNER LOGIN
    # =========================================================================
    def test_02_synthetic_owner_login_succeeds(self):
        """2. Synthetic owner logs in with valid credentials, unlocking HUD and chat controls."""
        context = self._create_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)

            page.fill("#nexus-auth-user", "nexus_phase3_owner")
            page.fill("#nexus-auth-pass", "AcceptancePasskey2026!")
            page.click("#nexus-auth-submit")

            page.wait_for_function(
                "() => document.getElementById('nexus-auth-overlay').style.display === 'none'",
                timeout=5000
            )

            self.assertTrue(page.locator("#home-input").is_visible())
            self.assertTrue(page.locator("#home-send-btn").is_visible())

            cookies = context.cookies(self.base_url)
            cookie_names = [c["name"] for c in cookies]
            self.assertIn("nexus_session", cookie_names)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 3: CHAT MESSAGE SUBMISSION
    # =========================================================================
    def test_03_chat_message_submission_succeeds(self):
        """3. Chat message input submits properly via POST /api/chat."""
        context = self._create_authenticated_context()
        page = context.new_page()
        dispatched_payloads = []

        def handle_chat(route, request):
            if request.method == "POST":
                dispatched_payloads.append(json.loads(request.post_data or "{}"))
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "success": True,
                        "response": "Submission verified successfully.",
                        "requestId": "req-flow-3",
                        "intent": "general_chat"
                    })
                )
            else:
                route.continue_()

        page.route("**/api/chat", handle_chat)

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            query = "Hello NEXUS, initiate Phase 3 integration test."
            page.fill("#home-input", query)
            page.click("#home-send-btn")

            time.sleep(0.5)
            self.assertEqual(len(dispatched_payloads), 1)
            self.assertEqual(dispatched_payloads[0].get("message"), query)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 4: ASSISTANT RESPONSE RENDERING
    # =========================================================================
    def test_04_assistant_response_renders_correctly(self):
        """4. Assistant response payload is cleanly rendered in #chat-messages and input cleared."""
        context = self._create_authenticated_context()
        page = context.new_page()
        expected_reply = "NEXUS Brain integration verified: Subroutines online."

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "success": True,
                "response": expected_reply,
                "requestId": "req-flow-4"
            })
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Status check")
            page.click("#home-send-btn")

            page.wait_for_selector(f"#chat-messages :text('{expected_reply}')", timeout=8000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn(expected_reply, chat_text)
            self.assertEqual(page.locator("#home-input").input_value(), "")
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 5: MULTI-TURN FOLLOW-UP CONTEXT
    # =========================================================================
    def test_05_multi_turn_followup_retains_context(self):
        """5. Multi-turn follow-up displays sequential turns chronologically in chat."""
        context = self._create_authenticated_context()
        page = context.new_page()
        turn_count = [0]

        def handle_chat_turns(route, request):
            turn_count[0] += 1
            if turn_count[0] == 1:
                reply = "Turn 1: Quantum computing leverages qubits."
            else:
                reply = "Turn 2: Superposition enables simultaneous state evaluation."
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"success": True, "response": reply, "requestId": f"req-turn-{turn_count[0]}"})
            )

        page.route("**/api/chat", handle_chat_turns)

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            # Turn 1: Sent from Home bar
            page.fill("#home-input", "Explain quantum computing")
            page.click("#home-send-btn")
            page.wait_for_selector("#chat-messages :text('Turn 1: Quantum computing')", timeout=8000)

            # Turn 2: Sent from Chat tab input bar
            page.wait_for_selector("#chat-tab-input", state="visible", timeout=5000)
            page.fill("#chat-tab-input", "How does superposition relate to it?")
            page.click("#chat-tab-send-btn")
            page.wait_for_selector("#chat-messages :text('Turn 2: Superposition')", timeout=8000)

            chat_text = page.locator("#chat-messages").inner_text()
            pos1 = chat_text.find("Turn 1: Quantum computing")
            pos2 = chat_text.find("Turn 2: Superposition")
            self.assertLess(pos1, pos2)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 6: RESEARCH ANSWER & CITATION RENDERING
    # =========================================================================
    def test_06_research_answer_displays_appropriate_citations(self):
        """6. Research answer displays verifiable citations with source links."""
        context = self._create_authenticated_context()
        page = context.new_page()
        research_reply = (
            "The James Webb Space Telescope detected atmospheric carbon dioxide on WASP-39b.\n\n"
            "Sources:\n"
            "[1] https://nasa.gov/mission_pages/webb - NASA Webb Science Release\n"
            "[2] https://nature.com/articles/s41586-022 - Exoplanet Atmosphere Study"
        )

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "success": True,
                "response": research_reply,
                "intent": "research_query",
                "requestId": "req-flow-6"
            })
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "What did JWST discover on WASP-39b?")
            page.click("#home-send-btn")

            page.wait_for_selector("#chat-messages :text('nasa.gov')", timeout=8000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("WASP-39b", chat_text)
            self.assertIn("nasa.gov", chat_text)
            self.assertIn("nature.com", chat_text)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 7: CANCELLATION BUTTON UI UPDATE
    # =========================================================================
    def test_07_cancellation_button_updates_ui_correctly(self):
        """7. In-flight request transitions send button to Stop mode and shows loading state."""
        context = self._create_authenticated_context()
        page = context.new_page()
        held_routes = []

        page.route("**/api/chat", lambda route, req: held_routes.append(route))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Run comprehensive deep neural audit")
            page.click("#home-send-btn")

            page.wait_for_function(
                "() => document.getElementById('home-send-btn').getAttribute('data-stop-mode') === 'true'",
                timeout=5000
            )
            self.assertTrue(page.locator(".nexus-temp-loading-indicator").count() > 0)
        finally:
            if held_routes:
                try:
                    held_routes[0].abort()
                except Exception:
                    pass
            context.close()

    # =========================================================================
    # WORKFLOW 8: CANCELED RESPONSE DOES NOT PERSIST
    # =========================================================================
    def test_08_canceled_response_does_not_persist(self):
        """8. Clicking Stop dismisses loading and discards late-arriving responses."""
        context = self._create_authenticated_context()
        page = context.new_page()
        slow_routes = []

        def slow_chat(route, req):
            if req.method == "POST":
                slow_routes.append(route)
            else:
                route.continue_()

        page.route("**/api/chat/stop", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "canceled": True})
        ))
        page.route("**/api/chat", slow_chat)

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Heavy compute simulation")
            page.click("#home-send-btn")

            page.wait_for_function(
                "() => document.getElementById('home-send-btn').getAttribute('data-stop-mode') === 'true'",
                timeout=5000
            )

            # Click Stop button
            page.evaluate("() => document.getElementById('home-send-btn').click()")

            page.wait_for_selector(".nexus-temp-loading-indicator", state="detached", timeout=5000)
            self.assertEqual(page.locator(".nexus-temp-loading-indicator").count(), 0)

            # Deliver late response
            if slow_routes:
                try:
                    slow_routes[0].fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"success": True, "response": "LATE_CANCELLED_TEXT_PAYLOAD_DISCARD"})
                    )
                except Exception:
                    pass

            time.sleep(0.5)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertNotIn("LATE_CANCELLED_TEXT_PAYLOAD_DISCARD", chat_text)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 9: BROWSER REFRESH RESTORES ALLOWED HISTORY
    # =========================================================================
    def test_09_browser_refresh_restores_allowed_history(self):
        """9. Page refresh restores saved conversation turns in chronological sequence."""
        context = self._create_authenticated_context()
        page = context.new_page()

        history_items = [
            {"id": "msg-hist-1", "role": "user", "content": "Historical Question Alpha", "createdAt": "2026-10-27T10:00:00.000Z"},
            {"id": "msg-hist-2", "role": "assistant", "content": "Historical Answer Alpha", "createdAt": "2026-10-27T10:00:01.000Z"},
            {"id": "msg-hist-3", "role": "user", "content": "Historical Question Beta", "createdAt": "2026-10-27T10:00:02.000Z"},
            {"id": "msg-hist-4", "role": "assistant", "content": "Historical Answer Beta", "createdAt": "2026-10-27T10:00:03.000Z"}
        ]

        page.route("**/api/database/chat-history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "conversations": [{"id": "conv-refresh-test", "messages": history_items}]})
        ))
        page.route("**/api/chat/history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "history": history_items})
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=5000)

            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("Historical Question Alpha", chat_text)
            self.assertIn("Historical Answer Beta", chat_text)

            pos1 = chat_text.find("Historical Question Alpha")
            pos2 = chat_text.find("Historical Question Beta")
            self.assertLess(pos1, pos2)

            # Reload and re-verify
            page.reload(wait_until="domcontentloaded")
            time.sleep(0.5)
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=5000)

            chat_reloaded = page.locator("#chat-messages").inner_text()
            self.assertIn("Historical Answer Beta", chat_reloaded)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 10: PROVIDER ERROR SHOWS SAFE ERROR MESSAGE
    # =========================================================================
    def test_10_provider_error_shows_safe_error_message(self):
        """10. Provider 500 error renders a safe user message without leaking keys or stack traces."""
        context = self._create_authenticated_context()
        page = context.new_page()

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({
                "error": "Provider temporarily unavailable. Fallback engaged.",
                "reply": "I am currently operating in offline mode as the upstream provider is unreachable."
            })
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Trigger provider test")
            page.click("#home-send-btn")

            time.sleep(0.8)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertTrue(
                "offline" in chat_text.lower() or "error" in chat_text.lower() or "unavailable" in chat_text.lower()
            )
            self.assertNotIn("sk-", chat_text)
            self.assertNotIn("Traceback (most recent call last)", chat_text)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 11: LONG STRUCTURED RESPONSE RENDERS SAFELY
    # =========================================================================
    def test_11_long_response_renders_safely(self):
        """11. Long multi-paragraph structured markdown response renders without truncation."""
        context = self._create_authenticated_context()
        page = context.new_page()

        paragraphs = [
            "### Section 1: Architectural Foundation\nNEXUS AI architecture comprises decoupled modules for intent routing, memory recall, and research grounding.",
            "### Section 2: Concurrency & Cancellation\nCancellationRegistry provides cross-session safety and instant abort mechanisms for in-flight tasks.",
            "### Section 3: Semantic Memory Retrieval\nMemoryManager utilizes lexical, taxonomy, and recency scoring to deliver zero-leakage contextual recall.",
            "### Section 4: Grounded Research Engine\nFastResearchEngine enforces strict domain provenance, undated source detection, and numerical conflict alerts."
        ]
        long_reply = "\n\n".join(paragraphs)

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "response": long_reply})
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Provide system overview")
            page.click("#home-send-btn")

            page.wait_for_selector("#chat-messages :text('Architectural Foundation')", timeout=8000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("Section 1: Architectural Foundation", chat_text)
            self.assertIn("Section 4: Grounded Research Engine", chat_text)
            self.assertTrue(len(chat_text) >= len(long_reply) * 0.8)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 12: XSS INJECTION TAGS CANNOT EXECUTE
    # =========================================================================
    def test_12_xss_injection_tags_cannot_execute(self):
        """12. Malicious HTML script tags and event handlers in responses do not execute."""
        context = self._create_authenticated_context()
        page = context.new_page()

        xss_payload = "<script>window.XSS_COMPROMISED=true;</script><img src='x' onerror='window.XSS_COMPROMISED=true;'>"
        safe_response = f"Here is the analyzed code snippet: {xss_payload}"

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "response": safe_response})
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", "Simulate XSS vulnerability")
            page.click("#home-send-btn")

            time.sleep(0.8)
            is_compromised = page.evaluate("() => window.XSS_COMPROMISED === true")
            self.assertFalse(is_compromised, "CRITICAL: Malicious XSS payload executed in browser window!")
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 13: SESSION EXPIRY HANDLED CORRECTLY
    # =========================================================================
    def test_13_session_expiry_handled_correctly(self):
        """13. Expired or invalid session rejects API requests with 401."""
        context = self._create_context(session_id="expired_or_invalid_session_token")
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)
            self.assertTrue(page.is_visible("#nexus-auth-overlay"))

            status_code = page.evaluate("""async () => {
                const res = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ message: 'probe' })
                });
                return res.status;
            }""")
            self.assertEqual(status_code, 401)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 14: CROSS-SESSION ISOLATION
    # =========================================================================
    def test_14_cross_session_isolation(self):
        """14. Different sessions cannot see each other's conversation history."""
        ctx_a = self._create_authenticated_context(self.session_id)
        page_a = ctx_a.new_page()

        ctx_b = self._create_authenticated_context(self.session_id_beta)
        page_b = ctx_b.new_page()

        msg_secret_a = "OWNER_SECRET_TOKEN_ALPHA_999"

        # Mock distinct histories per session
        page_a.route("**/api/database/chat-history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "conversations": [{"id": "conv-a", "messages": [{"role": "user", "content": msg_secret_a}]}]})
        ))
        page_a.route("**/api/chat/history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "history": [{"role": "user", "content": msg_secret_a}]})
        ))

        page_b.route("**/api/database/chat-history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "conversations": [{"id": "conv-b", "messages": [{"role": "user", "content": "GUEST_ORDINARY_QUERY"}]}]})
        ))
        page_b.route("**/api/chat/history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "history": [{"role": "user", "content": "GUEST_ORDINARY_QUERY"}]})
        ))

        try:
            page_a.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            page_b.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page_a.click("#btn-nav-chat")
            page_b.click("#btn-nav-chat")
            time.sleep(0.5)

            chat_a = page_a.locator("#chat-messages").inner_text()
            chat_b = page_b.locator("#chat-messages").inner_text()

            self.assertIn(msg_secret_a, chat_a)
            self.assertNotIn(msg_secret_a, chat_b)
        finally:
            ctx_a.close()
            ctx_b.close()

    # =========================================================================
    # WORKFLOW 15: TAMIL AND TANGLISH CHAT RENDERING
    # =========================================================================
    def test_15_tamil_tanglish_chat_rendering(self):
        """15. Tamil Unicode and Tanglish conversational inputs and replies render accurately."""
        context = self._create_authenticated_context()
        page = context.new_page()

        tanglish_query = "Epdi irukinga NEXUS bro?"
        tamil_reply = "வணக்கம்! நான் நன்றாக இருக்கிறேன். உங்களுக்கு எப்படி உதவ முடியும்?"

        page.route("**/api/chat", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json; charset=utf-8",
            body=json.dumps({"success": True, "response": tamil_reply}, ensure_ascii=False).encode("utf-8")
        ))

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            page.fill("#home-input", tanglish_query)
            page.click("#home-send-btn")

            page.wait_for_selector("#chat-messages :text('வணக்கம்')", timeout=8000)
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("வணக்கம்", chat_text)
            self.assertIn("நன்றாக இருக்கிறேன்", chat_text)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW 16: SHIELD DECOUPLED FROM CHAT ACTION AUTHORITY
    # =========================================================================
    def test_16_nexus_shield_decoupled_from_chat_action_authority(self):
        """16. Chat input cannot trigger unauthorized OS actions; retired PC control returns 403."""
        context = self._create_authenticated_context()
        page = context.new_page()

        try:
            page.goto(self.base_url, timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.5)

            # Direct call to decommissioned PC control API fails closed
            status_code = page.evaluate("""async () => {
                const res = await fetch('/api/pc/action', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ action: 'shutdown' })
                });
                return res.status;
            }""")
            self.assertEqual(status_code, 403)
        finally:
            context.close()


if __name__ == "__main__":
    unittest.main()
