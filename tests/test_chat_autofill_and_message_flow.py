import os
import sys
import re
import json
import time
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

import sync_manager
import server


class TestChatAutofillAndMessageFlow(unittest.TestCase):
    """
    Comprehensive verification for:
    1. Browser autofill isolation & prevention on chat inputs
    2. Proper form scoping on Security Gate modal
    3. Backend & Frontend credential leak prevention (nexus_admin, tokens)
    4. Chat history sanitization
    5. Clean request termination and state cleanup
    """

    @classmethod
    def setUpClass(cls):
        import tempfile
        from pathlib import Path
        from core.auth.decorators import reset_auth_singletons

        cls.temp_dir = tempfile.mkdtemp(prefix="nexus_autofill_")
        cls.auth_dir = os.path.join(cls.temp_dir, "auth")
        cls.conv_file = os.path.join(cls.temp_dir, "conversations.json")
        with open(cls.conv_file, "w", encoding="utf-8") as f:
            f.write("{}")
        os.makedirs(cls.auth_dir, exist_ok=True)

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = cls.auth_dir
        os.environ["NEXUS_CONVERSATIONS_FILE"] = cls.conv_file

        reset_auth_singletons(Path(cls.auth_dir))

        hud_path = os.path.abspath("ultron_hud.html")
        with open(hud_path, "r", encoding="utf-8") as f:
            cls.hud_html = f.read()

    @classmethod
    def tearDownClass(cls):
        import shutil
        from core.auth.decorators import reset_auth_singletons

        reset_auth_singletons(None)
        os.environ.pop("NEXUS_TEST_MODE", None)
        os.environ.pop("NEXUS_AUTH_DIR", None)
        os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.session_id = f"test_session_flow_{int(time.time() * 1000)}"
        sync_manager.clear_session(self.session_id)
        with server._processed_requests_lock:
            server._processed_requests.clear()
        self.app = server.app.test_client()
        from core.auth import session_manager
        self.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        self.auth_headers = {"Authorization": f"Bearer {self.auth_token}", "Content-Type": "application/json"}

    def tearDown(self):
        sync_manager.delete_session(self.session_id)
        from core.auth import session_manager
        if hasattr(self, 'auth_token') and self.auth_token:
            session_manager.revoke_session(self.auth_token)

    # --------------------------------------------------------------------------
    # 1. DOM & FORM SCOPING VERIFICATION
    # --------------------------------------------------------------------------
    def test_01_security_gate_modal_has_dedicated_form_with_autofill(self):
        """Verify Security Gate modal is wrapped in a dedicated <form> with explicit autocomplete attributes."""
        self.assertIn('<form id="nexus-auth-form"', self.hud_html)
        self.assertIn('autocomplete="on"', self.hud_html)
        
        # Username field
        self.assertRegex(self.hud_html, r'<input[^>]+id="nexus-auth-user"[^>]+name="username"[^>]+autocomplete="username"')
        
        # Password field
        self.assertRegex(self.hud_html, r'<input[^>]+id="nexus-auth-pass"[^>]+name="password"[^>]+autocomplete="current-password"')
        
        # Bootstrap token field
        self.assertRegex(self.hud_html, r'<input[^>]+id="nexus-auth-bootstrap"[^>]+name="bootstrap_token"[^>]+autocomplete="off"')
        
        # Submit button
        self.assertIn('type="submit" id="nexus-auth-submit"', self.hud_html)

    def test_02_home_chat_input_is_isolated_search_form(self):
        """Verify Home command bar is an isolated <form role='search'> with full autofill suppression."""
        self.assertIn('<form id="home-command-form" class="command-bar-wrapper" role="search" autocomplete="off"', self.hud_html)
        
        # Home input attributes
        self.assertIn('id="home-input"', self.hud_html)
        self.assertIn('name="nexus_command_query"', self.hud_html)
        self.assertIn('type="search"', self.hud_html)
        self.assertIn('data-lpignore="true"', self.hud_html)
        self.assertIn('data-form-type="other"', self.hud_html)
        self.assertIn('autocorrect="off"', self.hud_html)
        self.assertIn('autocapitalize="off"', self.hud_html)
        self.assertIn('spellcheck="false"', self.hud_html)

    def test_03_chat_tab_input_is_isolated_search_form(self):
        """Verify Chat tab input bar is an isolated <form role='search'> with full autofill suppression."""
        self.assertIn('<form id="chat-tab-form" role="search" autocomplete="off"', self.hud_html)
        self.assertIn('id="chat-tab-input"', self.hud_html)
        self.assertIn('name="nexus_chat_query"', self.hud_html)
        self.assertIn('type="search"', self.hud_html)

    def test_04_auxiliary_inputs_have_autofill_suppression(self):
        """Verify auxiliary inputs (intel, vault, maps, image, research) suppress browser autofill."""
        inputs_to_check = [
            'id="shield-intel-input"',
            'id="vault-chat-input"',
            'id="maps-chat-input"',
            'id="image-gen-prompt"',
            'id="research-question-input"'
        ]
        for inp in inputs_to_check:
            self.assertIn(inp, self.hud_html, f"{inp} must exist in ultron_hud.html")
            
        self.assertIn('name="nexus_shield_query"', self.hud_html)
        self.assertIn('name="nexus_vault_query"', self.hud_html)
        self.assertIn('name="nexus_maps_query"', self.hud_html)
        self.assertIn('name="nexus_image_prompt"', self.hud_html)
        self.assertIn('name="nexus_research_topic"', self.hud_html)

    # --------------------------------------------------------------------------
    # 2. CREDENTIAL LEAK PREVENTION IN CHAT
    # --------------------------------------------------------------------------
    def test_05_backend_blocks_accidental_admin_username_submission(self):
        """Verify backend /api/chat intercepts standalone 'nexus_admin' and does not store it in history."""
        req_id = f"req-guard-user-{int(time.time() * 1000)}"
        payload = {
            "requestId": req_id,
            "message": "nexus_admin"
        }

        with patch.object(server.sync_manager, 'append_message') as mock_append:
            res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            
            # Guard response returned
            self.assertIn("reply", data)
            self.assertIn("Operator session verified", data["reply"])
            
            # Crucial: NOT appended to chat sync history
            mock_append.assert_not_called()

    def test_06_backend_blocks_accidental_bootstrap_token_submission(self):
        """Verify backend /api/chat intercepts 64-char hex tokens and does not forward to AI or sync."""
        fake_token = "a" * 64
        req_id = f"req-guard-token-{int(time.time() * 1000)}"
        payload = {
            "requestId": req_id,
            "message": fake_token
        }

        with patch.object(server.sync_manager, 'append_message') as mock_append:
            res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            
            self.assertIn("Operator session verified", data["reply"])
            mock_append.assert_not_called()

    def test_07_conversations_json_has_no_nexus_admin_messages(self):
        """Verify data/conversations.json contains 0 accidental 'nexus_admin' user messages."""
        conv_path = os.path.abspath("data/conversations.json")
        if os.path.exists(conv_path):
            with open(conv_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for session_key, session_obj in data.items():
                if isinstance(session_obj, dict) and "messages" in session_obj:
                    for m in session_obj["messages"]:
                        role = m.get("role") or m.get("sender") or ""
                        content = (m.get("content") or m.get("message_content") or "").strip().lower()
                        self.assertFalse(role == "user" and content == "nexus_admin",
                                        f"Found forbidden nexus_admin user message in {session_key}: {m}")

    # --------------------------------------------------------------------------
    # 3. JAVASCRIPT LOGIC INTEGRITY
    # --------------------------------------------------------------------------
    def test_08_hud_contains_credential_guard_and_sanitization_functions(self):
        """Verify ultron_hud.html defines isAuthCredentialOrUsername, sanitizeAllChatInputs, and guardInputAgainstAutofill."""
        self.assertIn('function isAuthCredentialOrUsername', self.hud_html)
        self.assertIn('function sanitizeAllChatInputs', self.hud_html)
        self.assertIn('function guardInputAgainstAutofill', self.hud_html)
        self.assertIn("if (role === 'user' && isAuthCredentialOrUsername(content)) continue;", self.hud_html)

    def test_09_hud_contains_thinking_indicator_cleanup_guarantees(self):
        """Verify ultron_hud.html thoroughly cleans up all temp loading indicators on success, abort, and error."""
        self.assertIn('document.querySelectorAll(\'[id^="temp-loading-"]\').forEach(el => el.remove());', self.hud_html)
        self.assertIn('document.querySelectorAll(\'.nexus-temp-loading-indicator\').forEach(el => el.remove());', self.hud_html)
        self.assertIn('timeoutDuration = (isNearbyQuery || isSearch) ? 25000 : 20000;', self.hud_html)
        self.assertIn('if (res.status === 401)', self.hud_html)


if __name__ == '__main__':
    unittest.main()
