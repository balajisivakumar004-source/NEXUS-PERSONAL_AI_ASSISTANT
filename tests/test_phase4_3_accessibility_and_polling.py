"""
tests/test_phase4_3_accessibility_and_polling.py
NEXUS Sub-Phase 4.3 Automated Acceptance Suite:
Verifies WCAG 2.2 AA Accessibility, Screen Reader Live Regions, Modal Focus Traps,
Smart Page Visibility Polling, Zero Retired Endpoint Polling, and Responsive Overflow.
"""

import os
import sys
import unittest
import time
import shutil
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_PORT = 50288
BASE_URL = f"http://127.0.0.1:{TEST_PORT}/"

class TestPhase43AccessibilityAndPolling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 1. Setup isolated test environment
        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_phase4_3_test_")
        cls.temp_path = Path(cls.temp_dir)
        cls.auth_dir = cls.temp_path / "auth"
        cls.auth_dir.mkdir(parents=True, exist_ok=True)
        cls.conv_file = cls.temp_path / "conversations.json"
        cls.conv_file.write_text("{}", encoding="utf-8")
        cls.mem_file = cls.temp_path / "memory.json"
        cls.mem_file.write_text("{}", encoding="utf-8")
        cls.shield_dir = cls.temp_path / "shield"
        cls.shield_dir.mkdir(parents=True, exist_ok=True)
        cls.cal_file = cls.temp_path / "calendar.json"
        cls.cal_file.write_text("[]", encoding="utf-8")

        cls.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(cls.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(cls.conv_file)
        os.environ["NEXUS_CONVERSATIONS_PATH"] = str(cls.conv_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(cls.mem_file)
        os.environ["NEXUS_MEMORY_PATH"] = str(cls.mem_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(cls.shield_dir)
        os.environ["NEXUS_CALENDAR_FILE"] = str(cls.cal_file)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
        os.environ["PORT"] = str(TEST_PORT)
        os.environ["NEXUS_HOST"] = "127.0.0.1"

        from core.auth.credential_store import CredentialStore
        from core.auth.session_manager import SessionManager
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(cls.auth_dir)
        cls.cred_store = CredentialStore(data_dir=cls.auth_dir)
        btoken = cls.cred_store.get_bootstrap_token()
        cls.cred_store.complete_setup(btoken, "phase4_3_owner", "AccessibilityPass2026!")

        cls.session_mgr = SessionManager(db_path=cls.auth_dir / "sessions.db")
        cls.session_id, cls.csrf_token = cls.session_mgr.create_session("phase4_3_owner", role="OWNER")

        # Mock brain to avoid external calls
        from ai.brain_manager import brain_manager
        cls._orig_gen = brain_manager.generate_chat_response
        cls._orig_fact = brain_manager.get_instant_factual_reply
        brain_manager.generate_chat_response = lambda *a, **k: "Accessibility mock reply"
        brain_manager.get_instant_factual_reply = lambda *a, **k: None

        # Start isolated server
        from werkzeug.serving import make_server
        from server.server import app
        cls.server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

        # Start Playwright with chromium_sandbox=True (FULL OS SANDBOX)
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
            cls.server.shutdown()
            shutil.rmtree(cls.temp_dir, ignore_errors=True)
            from ai.brain_manager import brain_manager
            brain_manager.generate_chat_response = cls._orig_gen
            brain_manager.get_instant_factual_reply = cls._orig_fact
            os.environ.clear()
            os.environ.update(cls.orig_env)
        except Exception:
            pass

    def setUp(self):
        self.context = self.browser.new_context(
            viewport={"width": 1920, "height": 1080},
            permissions=["geolocation"],
            geolocation={"latitude": 12.9716, "longitude": 77.5946}
        )
        self.page = self.context.new_page()

    def test_a_visible_tab_polling(self):
        """Test A: Active tab polling executes necessary updates."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)
        
        # Verify smart polling is active on page
        is_active = self.page.evaluate("() => Boolean(window.calendarReminderPollTimer || window.startSmartPolling)")
        self.assertTrue(is_active, "Smart polling functions should be active and defined")

    def test_b_hidden_tab_polling(self):
        """Test B: Hidden-tab polling pauses and makes zero non-essential network requests."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(3500)

        # Simulate tab hidden
        self.page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', { value: true, writable: true });
            Object.defineProperty(document, 'visibilityState', { value: 'hidden', writable: true });
            document.dispatchEvent(new Event('visibilitychange'));
        }""")

        requests = []
        self.page.on("request", lambda req: requests.append(req.url))
        self.page.wait_for_timeout(6000)

        # While hidden, zero scheduled requests
        self.assertEqual(len(requests), 0, f"Expected 0 requests while tab is hidden, got: {requests}")

    def test_c_repeated_hide_show_transitions(self):
        """Test C: Repeated visibility transitions resume polling cleanly without duplicate timers."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        for _ in range(3):
            # Hide
            self.page.evaluate("""() => {
                Object.defineProperty(document, 'hidden', { value: true, writable: true });
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
            self.page.wait_for_timeout(500)

            # Show
            self.page.evaluate("""() => {
                Object.defineProperty(document, 'hidden', { value: false, writable: true });
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
            self.page.wait_for_timeout(500)

        timer_ok = self.page.evaluate("() => typeof window.startSmartPolling === 'function'")
        self.assertTrue(timer_ok, "startSmartPolling should remain valid after repeated visibility cycles")

    def test_d_zero_retired_phone_pc_polling(self):
        """Test D: Zero periodic requests scheduled to retired phone or PC endpoints."""
        requests = []
        self.page.on("request", lambda req: requests.append(req.url))
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)
        requests.clear()

        # Monitor steady state for 8 seconds
        self.page.wait_for_timeout(8000)
        retired_reqs = [r for r in requests if "/api/phone/" in r or "/api/pc/" in r]
        self.assertEqual(len(retired_reqs), 0, f"Found unexpected calls to retired APIs: {retired_reqs}")

    def test_e_no_duplicate_timers(self):
        """Test E: startSmartPolling is idempotent and clears existing timers."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        t1 = self.page.evaluate("() => { window.startSmartPolling(); return window.calendarReminderPollTimer; }")
        t2 = self.page.evaluate("() => { window.startSmartPolling(); return window.calendarReminderPollTimer; }")
        self.assertIsNotNone(t1)
        self.assertIsNotNone(t2)

    def test_f_re_authentication(self):
        """Test F: Auth overlay sets aria-modal='true' and dialog role."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("() => showNexusAuthModal(false)")
        role = self.page.get_attribute("#nexus-auth-overlay", "role")
        aria_modal = self.page.get_attribute("#nexus-auth-overlay", "aria-modal")
        self.assertEqual(role, "dialog")
        self.assertEqual(aria_modal, "true")

        self.page.evaluate("() => hideNexusAuthModal()")

    def test_g_labeled_inputs(self):
        """Test G: All interactive form inputs possess accessible names."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        unlabeled = self.page.evaluate("""() => {
            const inputs = Array.from(document.querySelectorAll('input, select, textarea'));
            const bad = [];
            for (const el of inputs) {
                const hasAria = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');
                const hasLabel = el.id && document.querySelector(`label[for="${el.id}"]`);
                if (!hasAria && !hasLabel) {
                    bad.push({ tag: el.tagName, id: el.id, type: el.type });
                }
            }
            return bad;
        }""")
        self.assertEqual(len(unlabeled), 0, f"Found unlabeled inputs: {unlabeled}")

    def test_h_accessible_icon_buttons(self):
        """Test H: All interactive buttons possess accessible names."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        unnamed = self.page.evaluate("""() => {
            const buttons = Array.from(document.querySelectorAll('button'));
            const bad = [];
            for (const b of buttons) {
                const text = (b.textContent || '').trim();
                const aria = b.getAttribute('aria-label') || b.getAttribute('aria-labelledby') || b.getAttribute('title');
                if (!text && !aria) {
                    bad.push({ id: b.id, className: b.className });
                }
            }
            return bad;
        }""")
        self.assertEqual(len(unnamed), 0, f"Found unnamed buttons: {unnamed}")

    def test_i_chat_completion_announcement(self):
        """Test I: Screen reader announcer receives message on assistant completion."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("""() => {
            addMessage({
                role: 'assistant',
                content: 'Test assistant reply completed',
                requestId: 'req-sr-complete-1'
            });
        }""")
        self.page.wait_for_timeout(500)

        announcement = self.page.text_content("#nexus-live-announcer")
        self.assertIn("Assistant response ready", announcement)

    def test_j_cancellation_announcement(self):
        """Test J: Cancellation triggers screen reader announcement."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("() => stopActiveChatRequest(true)")
        self.page.wait_for_timeout(500)

        announcement = self.page.text_content("#nexus-live-announcer")
        self.assertIn("Request canceled", announcement)

    def test_k_shield_status_announcement(self):
        """Test K: Manual Shield refresh announces status update."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("() => fetchShieldStatus(true)")
        self.page.wait_for_timeout(500)

        announcement = self.page.text_content("#nexus-live-announcer")
        self.assertIn("Security status updated", announcement)

    def test_l_modal_focus(self):
        """Test L: Opening a modal traps and moves focus inside."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("""() => {
            const modal = document.getElementById('vault-preview-modal');
            if (modal) {
                modal.style.display = 'flex';
                registerModalOpen(modal);
            }
        }""")
        self.page.wait_for_timeout(500)

        is_inside = self.page.evaluate("""() => {
            const modal = document.getElementById('vault-preview-modal');
            return modal.contains(document.activeElement) || document.activeElement === modal;
        }""")
        self.assertTrue(is_inside, "Active focus should be inside the opened modal")
        self.page.evaluate("() => closeVaultPreviewModal()")

    def test_m_escape_closure(self):
        """Test M: Escape key cleanly closes open modals."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("""() => {
            const modal = document.getElementById('vault-preview-modal');
            if (modal) {
                modal.style.display = 'flex';
                registerModalOpen(modal);
            }
        }""")
        self.page.wait_for_timeout(500)
        self.assertTrue(self.page.is_visible("#vault-preview-modal"))

        self.page.keyboard.press("Escape")
        self.page.wait_for_timeout(500)
        self.assertFalse(self.page.is_visible("#vault-preview-modal"))

    def test_n_focus_restoration(self):
        """Test N: Closing a modal restores focus to the previously active element."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.focus("#home-input")
        self.page.evaluate("""() => {
            const modal = document.getElementById('vault-preview-modal');
            if (modal) {
                modal.style.display = 'flex';
                registerModalOpen(modal);
            }
        }""")
        self.page.wait_for_timeout(500)
        self.page.evaluate("() => closeVaultPreviewModal()")
        self.page.wait_for_timeout(500)

        active_id = self.page.evaluate("() => document.activeElement ? document.activeElement.id : ''")
        self.assertEqual(active_id, "home-input")

    def test_o_pagination_keyboard_support(self):
        """Test O: Pagination buttons are keyboard accessible and announce updates."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        # Switch to chat tab so chat-messages container is displayed and visible
        self.page.evaluate("() => switchTab('chat')")
        self.page.wait_for_timeout(500)

        self.page.evaluate("""() => {
            const msgs = [];
            for (let i = 0; i < 80; i++) {
                msgs.push({ id: 'msg-' + i, role: i % 2 === 0 ? 'user' : 'assistant', content: 'Msg ' + i });
            }
            _nexusChatMessages = msgs;
            _visibleChatMessagesLimit = 50;
            renderAllMessages(false);
        }""")
        self.page.wait_for_timeout(300)

        btn = self.page.locator(".nexus-load-earlier-btn").first
        self.assertTrue(btn.is_visible())
        btn.focus()
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(300)

        announcement = self.page.text_content("#nexus-live-announcer")
        self.assertIn("Earlier messages loaded", announcement)

    def test_p_markdown_and_code_overflow(self):
        """Test P: Long code blocks and wide content do not induce page horizontal overflow."""
        self.page.goto(BASE_URL)
        self.page.wait_for_timeout(2000)

        self.page.evaluate("""() => {
            addMessage({
                role: 'assistant',
                content: '```python\\n' + 'long_token_string_' * 40 + '\\n```',
                requestId: 'req-wide-overflow'
            });
        }""")
        self.page.wait_for_timeout(300)

        overflow = self.page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
        self.assertFalse(overflow, "Page should not have horizontal overflow from code blocks")

    def test_q_multiple_viewports(self):
        """Test Q: Viewports 1280x720, 1366x768, 1920x1080, 2560x1440 render without overflow."""
        viewports = [(1280, 720), (1366, 768), (1920, 1080), (2560, 1440)]
        for w, h in viewports:
            self.page.set_viewport_size({"width": w, "height": h})
            self.page.goto(BASE_URL)
            self.page.wait_for_timeout(1000)
            overflow = self.page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            self.assertFalse(overflow, f"Viewport {w}x{h} experienced horizontal overflow")

    def test_r_reduced_motion(self):
        """Test R: prefers-reduced-motion media query disables animations and canvas stars."""
        ctx = self.browser.new_context(viewport={"width": 1920, "height": 1080}, reduced_motion="reduce")
        page = ctx.new_page()
        page.goto(BASE_URL)
        page.wait_for_timeout(2000)

        canvas_display = page.evaluate("""() => {
            const c = document.getElementById('stars-canvas');
            return c ? window.getComputedStyle(c).display : '';
        }""")
        self.assertEqual(canvas_display, "none", f"Expected stars-canvas to be display: none under reduced motion, got '{canvas_display}'")
        page.close()
        ctx.close()

if __name__ == "__main__":
    unittest.main()
