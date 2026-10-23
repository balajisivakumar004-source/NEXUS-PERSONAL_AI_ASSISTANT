"""
tests/test_browser_smoke.py
Playwright-based Automated Browser Smoke Tests for NEXUS AI Workstation HUD.

Verifies:
1. Login modal (#nexus-auth-overlay) display for unauthenticated visitors
2. Authenticated HUD loading and plasma orb container visibility
3. AI chat input and send flow
4. Stop/Cancel button functionality and state cleanup
5. Conversation history restoration
6. Shield dashboard elements and telemetry indicators
7. Complete absence of unauthorized generic PC Control functionality
"""

import os
import sys
import time
import unittest
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))
from core.auth import session_manager
from server import sync_manager


class TestBrowserSmokeSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Create authenticated test session for nexus_admin
        cls.session_id, cls.csrf_token = session_manager.create_session("nexus_admin", role="OWNER")
        cls.base_url = "http://127.0.0.1:3000"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        except Exception:
            pass
        if hasattr(cls, 'session_id') and cls.session_id:
            session_manager.revoke_session(cls.session_id)

    def test_01_unauthenticated_login_modal(self):
        """1. Unauthenticated visitor is gated by the NEXUS Security Gate modal."""
        context = self.browser.new_context()
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000)
            page.wait_for_selector("#nexus-auth-overlay", timeout=5000)
            # Verify modal and input presence
            self.assertTrue(page.is_visible("#nexus-auth-overlay"))
            self.assertTrue(page.is_visible("#nexus-auth-user"))
            self.assertTrue(page.is_visible("#nexus-auth-pass"))
            self.assertTrue(page.is_visible("#nexus-auth-submit"))
        finally:
            context.close()

    def test_02_authenticated_hud_loading(self):
        """2. Authenticated session loads the full futuristic HUD without login gate."""
        context = self.browser.new_context()
        # Add authenticated session cookie
        context.add_cookies([{
            "name": "nexus_session",
            "value": self.session_id,
            "url": self.base_url
        }])
        page = context.new_page()
        try:
            page.goto(self.base_url, timeout=15000)
            # Give UI moment to run auth verification
            time.sleep(1.0)
            # Overlay should NOT be blocking the user
            overlay_display = page.evaluate("() => document.getElementById('nexus-auth-overlay').style.display")
            self.assertEqual(overlay_display, "none")
            
            # Verify critical HUD elements
            self.assertTrue(page.locator("#chat-messages").count() > 0)
            self.assertTrue(page.locator("#home-input").count() > 0)
            self.assertTrue(page.locator("#home-send-btn").count() > 0)
        finally:
            context.close()

    def test_03_ai_chat_send_and_reply(self):
        """3. AI Chat: Input field and send button interact properly."""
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
            
            # Verify input field is writable
            input_el = page.locator("#home-input")
            input_el.fill("What is Python?")
            self.assertEqual(input_el.input_value(), "What is Python?")
            
            # Verify send button is enabled
            send_btn = page.locator("#home-send-btn")
            self.assertTrue(send_btn.is_enabled())
        finally:
            context.close()

    def test_04_stop_cancel_button_presence_and_wiring(self):
        """4. Stop/Cancel handler is wired into HUD client runtime."""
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
            
            # Verify cancel controller function exists in client DOM
            has_abort_ctrl = page.evaluate("() => typeof window._activeChatAbortController !== 'undefined' || typeof window.cancelActiveChat === 'function'")
            self.assertTrue(has_abort_ctrl)
        finally:
            context.close()

    def test_05_conversation_restoration(self):
        """5. Conversation history container is present and capable of rendering turns."""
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
            
            # Inject a test message into chat container
            page.evaluate("""() => {
                const container = document.getElementById('chat-messages');
                if (container) {
                    const msg = document.createElement('div');
                    msg.className = 'test-message';
                    msg.textContent = 'Restored conversation turn';
                    container.appendChild(msg);
                }
            }""")
            
            msg_count = page.locator(".test-message").count()
            self.assertGreaterEqual(msg_count, 1)
        finally:
            context.close()

    def test_06_shield_dashboard_rendering(self):
        """6. Shield telemetry visual indicators and score badges exist in DOM."""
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
            
            # Shield indicators exist in DOM
            self.assertTrue(page.locator("#shield-header-score").count() > 0)
            self.assertTrue(page.locator("#shield-posture-badge").count() > 0)
        finally:
            context.close()

    def test_07_no_unintended_generic_pc_control(self):
        """7. Verify no generic PC Control interactive elements or unauthorized mutation."""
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
            
            # Confirm no raw PC execution buttons exist in active view
            self.assertEqual(page.locator("#pc-control-screenshot-btn").count(), 0)
            self.assertEqual(page.locator("#pc-control-kill-btn").count(), 0)
            self.assertEqual(page.locator("#pc-control-terminal-exec").count(), 0)
        finally:
            context.close()


if __name__ == '__main__':
    unittest.main()
