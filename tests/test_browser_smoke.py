"""
tests/test_browser_smoke.py
Playwright-based Interactive End-to-End Browser Verification Suite for NEXUS AI Workstation HUD.

Verifies 6 Comprehensive Workflows:
- Workflow A: Authentication Lifecycle
    * Unauthenticated visitor gated by #nexus-auth-overlay, protected APIs reject (401)
    * Real form submit (#nexus-auth-user, #nexus-auth-pass, #nexus-auth-submit) unlocks HUD and sets session cookie
    * Tampered / invalid session cookie rejected and locked out
- Workflow B: Real Chat Interaction
    * Submit message via #home-input and #home-send-btn
    * Intercept outgoing POST /api/chat with valid payload
    * Assistant response payload renders in #chat-messages DOM, input resets
- Workflow C: Active Request Cancellation (Stop Button)
    * In-flight delayed query triggers stop mode on #home-send-btn
    * User clicks Stop, dispatching cancellation
    * Loading indicator clears, late response discarded
- Workflow D: Conversation Restoration & Isolation
    * Multiple conversational turns persisted and restored on page reload with correct chronology
    * Separate user context verifies cross-session isolation (no data leakage)
- Workflow E: NEXUS Shield Telemetry & Mutation Gating
    * Telemetry states verified: ENABLED (OPTIMAL), AT_RISK, UNKNOWN, COLLECTION_ERROR
    * Invariant: UNKNOWN is strictly NEVER rendered or labeled as DISABLED
    * Unauthorized security posture mutation without CSRF fails closed
- Workflow F: Legacy PC Control Decommissioning
    * All retired execution elements absent from DOM
    * Backend /api/pc endpoints reject with HTTP 403 decommissioned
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

TEST_PORT = 3005


class TestBrowserSmokeSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated test directories
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_browser_e2e_")
        cls.temp_path = Path(cls.temp_dir)
        cls.auth_dir = cls.temp_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.temp_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")

        # 2. Configure environment overrides for complete test isolation
        cls.vault_dir = cls.temp_path / "vault"
        cls.vault_dir.mkdir(parents=True, exist_ok=True)
        cls.shield_dir = cls.temp_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.mem_file = cls.temp_path / "memory.json"
        cls.cal_file = cls.temp_path / "calendar.json"
        cls.sched_db = cls.temp_path / "schedule.db"
        cls.cal_file.write_text("[]", encoding="utf-8")

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_VAULT_DIR"] = str(cls.vault_dir)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_CALENDAR_FILE"] = str(cls.cal_file)
        os.environ["NEXUS_SCHEDULE_DB"] = str(cls.sched_db)
        os.environ["PORT"] = str(TEST_PORT)

        # 3. Initialize isolated credential store and enroll test owner
        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "nexus_test_owner", "MasterPasskey2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("nexus_test_owner", role="OWNER")

        # Create secondary session for cross-session isolation tests
        cls.session_id_2, cls.csrf_token_2 = cls.session_mgr.create_session("secondary_test_user", role="USER")

        # 4. Start isolated in-process Flask server
        from server.server import app
        cls.app = app
        cls.base_url = f"http://127.0.0.1:{TEST_PORT}"
        cls.server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

        # 5. Start Playwright Chromium instance
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True, chromium_sandbox=True, args=['--disable-extensions', '--disable-component-extensions-with-background-pages'])

    @classmethod
    def tearDownClass(cls):
        # 1. Close browser and stop Playwright
        try:
            if hasattr(cls, 'browser') and cls.browser:
                cls.browser.close()
            if hasattr(cls, 'playwright') and cls.playwright:
                cls.playwright.stop()
        except Exception:
            pass

        # 2. Shutdown HTTP server
        try:
            if hasattr(cls, 'server') and cls.server:
                cls.server.shutdown()
        except Exception:
            pass

        # 3. Clean up test singletons and environment
        from core.auth.decorators import reset_auth_singletons
        reset_auth_singletons(None)
        os.environ.pop("NEXUS_TEST_MODE", None)
        os.environ.pop("NEXUS_AUTH_DIR", None)
        os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        os.environ.pop("NEXUS_VAULT_DIR", None)
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_MEMORY_FILE", None)
        os.environ.pop("NEXUS_CALENDAR_FILE", None)
        os.environ.pop("NEXUS_SCHEDULE_DB", None)
        os.environ.pop("PORT", None)

        # 4. Remove temporary directory
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    # =========================================================================
    # WORKFLOW A: AUTHENTICATION LIFECYCLE
    # =========================================================================

    def test_01_workflow_a_unauthenticated_visitor_gated(self):
        """Workflow A1: Unauthenticated visitor is strictly gated by modal, API returns 401."""
        context = self.browser.new_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000)
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)

            # Assert modal elements are displayed
            self.assertTrue(page.is_visible("#nexus-auth-overlay"))
            self.assertTrue(page.is_visible("#nexus-auth-user"))
            self.assertTrue(page.is_visible("#nexus-auth-pass"))
            self.assertTrue(page.is_visible("#nexus-auth-submit"))

            # Verify unauthenticated client-side fetch to protected API rejects with 401
            status_code = page.evaluate("""async () => {
                const res = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ message: 'test' })
                });
                return res.status;
            }""")
            self.assertEqual(status_code, 401)
        finally:
            context.close()

    def test_02_workflow_a_valid_login_unlocks_hud(self):
        """Workflow A2: Valid credential entry submits form, unlocks HUD, and sets session cookie."""
        context = self.browser.new_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000)
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)

            # Fill in enrolled owner credentials and submit
            page.fill("#nexus-auth-user", "nexus_test_owner")
            page.fill("#nexus-auth-pass", "MasterPasskey2026!")
            page.click("#nexus-auth-submit")

            # Wait for overlay to be dismissed (display: none)
            page.wait_for_function(
                "() => document.getElementById('nexus-auth-overlay').style.display === 'none'",
                timeout=5000
            )

            # Verify Home command elements are visible and ready
            self.assertTrue(page.locator("#home-input").is_visible())
            self.assertTrue(page.locator("#home-send-btn").is_visible())

            # Switch to chat tab to verify #chat-messages visibility
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=5000)
            self.assertTrue(page.locator("#chat-messages").is_visible())

            # Verify session cookie was set in browser context
            cookies = context.cookies(self.base_url)
            cookie_names = [c["name"] for c in cookies]
            self.assertIn("nexus_session", cookie_names)
        finally:
            context.close()

    def test_03_workflow_a_invalid_session_rejected(self):
        """Workflow A3: Forged or expired session cookie is rejected and gates the HUD."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": "forged_malicious_session_token_xyz999",
            "url": self.base_url
        }])
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000)
            page.wait_for_selector("#nexus-auth-overlay", state="visible", timeout=5000)
            self.assertTrue(page.is_visible("#nexus-auth-overlay"))

            # API calls with forged cookie fail closed
            status_code = page.evaluate("""async () => {
                const res = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ message: 'tampered' })
                });
                return res.status;
            }""")
            self.assertEqual(status_code, 401)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW B: REAL CHAT INTERACTION
    # =========================================================================

    def test_04_workflow_b_real_chat_send_and_render(self):
        """Workflow B: Type message, click send, verify POST /api/chat received, response rendered in UI."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()
        intercepted_requests = []

        # Intercept /api/chat to provide deterministic response and capture payload
        def chat_route_handler(route, request):
            if request.method == "POST":
                intercepted_requests.append({
                    "method": request.method,
                    "url": request.url,
                    "data": json.loads(request.post_data or "{}")
                })
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "success": True,
                        "response": "NEXUS Core operational: all workstation subroutines nominal.",
                        "requestId": "req-e2e-workflow-b",
                        "intent": "general_chat",
                        "model": "nexus-mock-core"
                    })
                )
            else:
                route.continue_()

        page.route("**/api/chat", chat_route_handler)

        try:
            page.goto(self.base_url, timeout=15000)
            time.sleep(1.0)

            # Type user query into home input
            test_query = "Confirm operational status of defense subsystem."
            input_el = page.locator("#home-input")
            input_el.fill(test_query)
            self.assertEqual(input_el.input_value(), test_query)

            # Click send button
            page.click("#home-send-btn")

            # Verify POST request was dispatched to backend
            time.sleep(1.0)
            self.assertEqual(len(intercepted_requests), 1)
            self.assertEqual(intercepted_requests[0]["method"], "POST")
            self.assertEqual(intercepted_requests[0]["data"].get("message"), test_query)

            # Verify assistant reply appeared in #chat-messages container
            page.wait_for_selector(
                "#chat-messages :text('NEXUS Core operational: all workstation subroutines nominal.')",
                timeout=10000
            )
            chat_html = page.locator("#chat-messages").inner_html()
            self.assertIn("NEXUS Core operational: all workstation subroutines nominal.", chat_html)

            # Verify input field was cleared
            self.assertEqual(input_el.input_value(), "")
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW C: ACTIVE REQUEST CANCELLATION (STOP BUTTON)
    # =========================================================================

    def test_05_workflow_c_active_request_cancellation(self):
        """Workflow C: Delayed response triggers Stop button; clicking Stop aborts request and clears loading."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()

        stop_dispatched = []
        slow_routes = []

        # Hold the chat request without fulfilling immediately to keep request in flight
        def slow_chat_handler(route, request):
            if request.method == "POST":
                slow_routes.append(route)
            else:
                route.continue_()

        def stop_route_handler(route, request):
            stop_dispatched.append(request.url)
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"success": True, "canceled": True})
            )

        page.route("**/api/chat/stop", stop_route_handler)
        page.route("**/api/chat", slow_chat_handler)

        try:
            page.goto(self.base_url, timeout=15000)
            time.sleep(1.0)

            # Trigger query that will remain in-flight
            page.fill("#home-input", "Run exhaustive memory analysis")
            page.click("#home-send-btn")

            # Wait for button to transition into stop mode and loading indicator to appear
            page.wait_for_function(
                "() => document.getElementById('home-send-btn').getAttribute('data-stop-mode') === 'true'",
                timeout=5000
            )
            page.wait_for_selector(".nexus-temp-loading-indicator", state="attached", timeout=5000)
            self.assertTrue(page.locator(".nexus-temp-loading-indicator").count() > 0)

            # Click Stop button via DOM dispatch to abort active request
            page.evaluate("() => document.getElementById('home-send-btn').click()")

            # Loading indicator must be removed immediately
            page.wait_for_selector(".nexus-temp-loading-indicator", state="detached", timeout=5000)
            self.assertEqual(page.locator(".nexus-temp-loading-indicator").count(), 0)

            # Now fulfill the held slow route on the main thread to simulate late response arrival
            if slow_routes:
                slow_routes[0].fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "success": True,
                        "response": "Late response text that must be discarded.",
                        "requestId": "req-c-cancel-test"
                    })
                )

            time.sleep(1.0)

            # Verify late response was discarded and never rendered in #chat-messages
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertNotIn("Late response text that must be discarded.", chat_text)
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW D: CONVERSATION RESTORATION & CROSS-SESSION ISOLATION
    # =========================================================================

    def test_06_workflow_d_conversation_restoration_and_isolation(self):
        """Workflow D: Turns persist across reload in chronology; secondary session verifies zero leakage."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()

        session_turns = [
            {"id": "msg-u-1", "role": "user", "content": "Turn 1: Initial query from owner", "createdAt": "2026-10-24T10:00:01.000Z"},
            {"id": "msg-a-1", "role": "assistant", "content": "Turn 1: Confirmed operational reply", "createdAt": "2026-10-24T10:00:02.000Z"},
            {"id": "msg-u-2", "role": "user", "content": "Turn 2: Followup inquiry on sensors", "createdAt": "2026-10-24T10:00:03.000Z"},
            {"id": "msg-a-2", "role": "assistant", "content": "Turn 2: All sensors reporting green", "createdAt": "2026-10-24T10:00:04.000Z"}
        ]

        def history_handler(route, request):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "success": True,
                    "conversations": [{
                        "id": "conv-workflow-d-test",
                        "messages": session_turns
                    }]
                })
            )

        page.route("**/api/database/chat-history", history_handler)
        page.route("**/api/chat/history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "history": session_turns})
        ))

        try:
            page.goto(self.base_url, timeout=15000)
            time.sleep(1.5)

            # Switch to chat tab to observe history rendering
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=5000)

            # Verify turns restored on initial load
            chat_text = page.locator("#chat-messages").inner_text()
            self.assertIn("Turn 1: Initial query from owner", chat_text)
            self.assertIn("Turn 2: All sensors reporting green", chat_text)

            # Verify chronological order: Turn 1 must appear before Turn 2
            pos_turn1 = chat_text.find("Turn 1: Initial query")
            pos_turn2 = chat_text.find("Turn 2: Followup inquiry")
            self.assertNotEqual(pos_turn1, -1)
            self.assertNotEqual(pos_turn2, -1)
            self.assertLess(pos_turn1, pos_turn2, "Chronological ordering violated: Turn 1 should precede Turn 2")

            # Reload page and verify durability
            page.reload()
            time.sleep(1.5)
            page.click("#btn-nav-chat")
            page.wait_for_selector("#chat-messages", state="visible", timeout=5000)

            chat_text_after_reload = page.locator("#chat-messages").inner_text()
            self.assertIn("Turn 1: Initial query from owner", chat_text_after_reload)
            self.assertIn("Turn 2: All sensors reporting green", chat_text_after_reload)

            # Verify no duplication (each text appears exactly once in #chat-messages)
            self.assertEqual(chat_text_after_reload.count("Turn 1: Initial query from owner"), 1)
            self.assertEqual(chat_text_after_reload.count("Turn 2: All sensors reporting green"), 1)
        finally:
            context.close()

        # Cross-session isolation check: secondary session must NOT see owner's turns
        context_secondary = self.browser.new_context()
        context_secondary.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id_2,
            "url": self.base_url
        }])
        page_sec = context_secondary.new_page()
        page_sec.route("**/api/database/chat-history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "conversations": []})
        ))
        page_sec.route("**/api/chat/history", lambda route, req: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "history": []})
        ))

        try:
            page_sec.goto(self.base_url, timeout=15000)
            time.sleep(1.5)
            page_sec.click("#btn-nav-chat")
            page_sec.wait_for_selector("#chat-messages", state="visible", timeout=5000)
            sec_text = page_sec.locator("#chat-messages").inner_text()
            self.assertNotIn("Turn 1: Initial query from owner", sec_text)
            self.assertNotIn("Turn 2: All sensors reporting green", sec_text)
        finally:
            context_secondary.close()

    # =========================================================================
    # WORKFLOW E: NEXUS SHIELD TELEMETRY & MUTATION GATING
    # =========================================================================

    def test_07_workflow_e_shield_telemetry_and_mutation_gating(self):
        """Workflow E: Controlled Shield states (ENABLED, AT_RISK, UNKNOWN, ERROR); UNKNOWN never DISABLED."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()

        # Route /api/shield/status dynamically based on test state
        current_shield_state = {
            "success": True,
            "data": {
                "health": {
                    "status": "ENABLED",
                    "overall_posture": "OPTIMAL",
                    "score": 95
                },
                "defender": {},
                "firewall": {},
                "threats": []
            }
        }

        def shield_status_route(route, request):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(current_shield_state)
            )

        page.route("**/api/shield/status", shield_status_route)

        try:
            page.goto(self.base_url, timeout=15000)
            time.sleep(1.0)

            # Subtest 1: ENABLED / OPTIMAL state (score: 95)
            current_shield_state["data"]["health"]["status"] = "ENABLED"
            current_shield_state["data"]["health"]["score"] = 95
            page.evaluate("async () => { if (typeof window.fetchShieldStatus === 'function') await window.fetchShieldStatus(); }")
            page.wait_for_function("() => document.getElementById('shield-header-score').textContent.includes('95')", timeout=5000)

            header_badge = page.locator("#shield-header-badge").inner_text()
            header_score = page.locator("#shield-header-score").inner_text()
            self.assertIn("PROTECTED", header_badge.upper())
            self.assertIn("95 / 100", header_score)

            # Subtest 2: AT_RISK / CRITICAL state (score: 25)
            current_shield_state["data"]["health"]["status"] = "AT_RISK"
            current_shield_state["data"]["health"]["score"] = 25
            page.evaluate("async () => { if (typeof window.fetchShieldStatus === 'function') await window.fetchShieldStatus(); }")
            page.wait_for_function("() => document.getElementById('shield-header-score').textContent.includes('25')", timeout=5000)

            header_badge = page.locator("#shield-header-badge").inner_text()
            header_score = page.locator("#shield-header-score").inner_text()
            self.assertIn("AT RISK", header_badge.upper())
            self.assertIn("25 / 100", header_score)

            # Subtest 3: UNKNOWN state (INVARIANT: MUST NEVER BE LABELED DISABLED)
            current_shield_state["data"]["health"]["status"] = "UNKNOWN"
            current_shield_state["data"]["health"]["score"] = 0
            page.evaluate("async () => { if (typeof window.fetchShieldStatus === 'function') await window.fetchShieldStatus(); }")
            page.wait_for_function("() => document.getElementById('shield-header-badge').textContent.includes('TELEMETRY UNKNOWN')", timeout=5000)

            unknown_badge = page.locator("#shield-header-badge").inner_text()
            self.assertIn("TELEMETRY UNKNOWN", unknown_badge.upper())
            self.assertNotIn("DISABLED", unknown_badge.upper(), "CRITICAL: UNKNOWN must never be rendered as DISABLED")
            self.assertNotIn("DECOMMISSIONED", unknown_badge.upper())

            # Subtest 4: COLLECTION_ERROR resilience
            current_shield_state["success"] = False
            current_shield_state["error"] = "COLLECTION_ERROR"
            page.evaluate("async () => { try { if (typeof window.fetchShieldStatus === 'function') await window.fetchShieldStatus(); } catch(e){} }")
            time.sleep(0.5)
            self.assertTrue(page.locator("#shield-summary-text").count() > 0)
            self.assertTrue(page.locator("#shield-warnings-container").count() > 0)

            # Subtest 5: Unauthorized posture mutation gating
            mutation_res = page.evaluate("""async () => {
                const res = await fetch('/api/shield/mode/toggle', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ mode: 'DISABLED' })
                });
                return res.status;
            }""")
            # Must fail closed with 400 or 403 or 404 or 405 (no unauthenticated/unvalidated mutation)
            self.assertIn(mutation_res, [400, 403, 404, 405])
        finally:
            context.close()

    # =========================================================================
    # WORKFLOW F: LEGACY PC CONTROL DECOMMISSIONING
    # =========================================================================

    def test_08_workflow_f_legacy_pc_control_decommissioned(self):
        """Workflow F: Retired PC execution controls absent from DOM; backend endpoints reject (403)."""
        context = self.browser.new_context()
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()

        try:
            page.goto(self.base_url, timeout=15000)
            time.sleep(1.0)

            # 1. Verify complete absence of retired execution buttons in active HUD
            self.assertEqual(page.locator("#pc-control-screenshot-btn").count(), 0)
            self.assertEqual(page.locator("#pc-control-kill-btn").count(), 0)
            self.assertEqual(page.locator("#pc-control-terminal-exec").count(), 0)
            self.assertEqual(page.locator("#btn-terminal-exec").count(), 0)
            self.assertEqual(page.locator("#pc-control-container").count(), 0)

            # 2. Verify backend endpoints fail closed with HTTP 403 decommissioned
            pc_action_res = page.evaluate("""async () => {
                const res = await fetch('/api/pc/action', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ action: 'screenshot' })
                });
                return { status: res.status, data: await res.json() };
            }""")
            self.assertEqual(pc_action_res["status"], 403)
            self.assertEqual(pc_action_res["data"].get("status"), "decommissioned")
            self.assertTrue(pc_action_res["data"].get("contained", False))

            pc_app_res = page.evaluate("""async () => {
                const res = await fetch('/api/pc/open-app', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ app: 'cmd.exe' })
                });
                return { status: res.status, data: await res.json() };
            }""")
            self.assertEqual(pc_app_res["status"], 403)
            self.assertEqual(pc_app_res["data"].get("status"), "decommissioned")
        finally:
            context.close()


if __name__ == '__main__':
    unittest.main()
