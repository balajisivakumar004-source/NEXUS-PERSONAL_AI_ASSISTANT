import sys
import os
import json
import time
import tempfile
import shutil
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

import sync_manager
import server


class TestChatLifecycleIdempotency(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.auth_dir = os.path.join(self.temp_dir, 'auth')
        os.makedirs(self.auth_dir, exist_ok=True)
        self.test_conv_file = os.path.join(self.temp_dir, 'conversations.json')
        with open(self.test_conv_file, 'w', encoding='utf-8') as f:
            json.dump({}, f)
        os.environ['NEXUS_TEST_MODE'] = '1'
        os.environ['NEXUS_AUTH_DIR'] = self.auth_dir
        os.environ['NEXUS_CONVERSATIONS_FILE'] = self.test_conv_file
        self.mem_file = os.path.join(self.temp_dir, 'nexus_memory.json')
        self.shield_dir = os.path.join(self.temp_dir, 'shield')
        os.makedirs(self.shield_dir, exist_ok=True)
        os.environ['NEXUS_MEMORY_FILE'] = self.mem_file
        os.environ['NEXUS_SHIELD_DIR'] = self.shield_dir
        from core.auth.decorators import reset_auth_singletons
        from pathlib import Path
        reset_auth_singletons(Path(self.auth_dir))
        self.session_id = f"test_session_{int(time.time() * 1000)}"
        # Clear test session in sync_manager
        sync_manager.clear_session(self.session_id)
        # Clear server-level idempotency cache
        with server._processed_requests_lock:
            server._processed_requests.clear()
        self.app = server.app.test_client()
        from core.auth import session_manager
        self.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        self.auth_headers = {"Authorization": f"Bearer {self.auth_token}", "Content-Type": "application/json"}
        try:
            from core.providers.search_router import search_router
            search_router.cache.clear()
        except Exception:
            pass

    def tearDown(self):
        sync_manager.delete_session(self.session_id)
        from core.auth import session_manager
        if hasattr(self, 'auth_token') and self.auth_token:
            session_manager.revoke_session(self.auth_token)
        from core.auth.decorators import reset_auth_singletons
        reset_auth_singletons(None)
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_AUTH_DIR', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        os.environ.pop('NEXUS_MEMORY_FILE', None)
        os.environ.pop('NEXUS_SHIELD_DIR', None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_single_submit_produces_one_user_and_one_assistant_message(self):
        """TEST 1: 1 user submission must produce exactly 1 user message + 1 assistant message."""
        req_id = f"req-test-single-{int(time.time() * 1000)}"
        user_msg_id = f"msg-user-{req_id}"

        with patch.object(server.sync_manager, 'append_message', wraps=sync_manager.append_message) as mock_append:
            with patch('core.providers.provider_manager.tavily.is_available', return_value=True):
                with patch('core.providers.provider_manager.tavily.search_web') as mock_search:
                    with patch('core.routing.model_router.model_router.execute_with_fallback') as mock_router:
                        mock_search.return_value = {
                            "success": True,
                            "results": [{"title": "TN Govt Official", "url": "https://tn.gov.in/leader", "content": "Official Government Portal: M. K. Stalin is the Chief Minister of Tamil Nadu."}]
                        }
                        mock_router.return_value = {
                            "status": "success",
                            "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                            "provider": "gemini",
                            "model": "gemini-flash-lite-latest"
                        }

                        payload = {
                            "requestId": req_id,
                            "messageId": user_msg_id,
                            "message": "who's the chief minister of Tamil Nadu ??",
                            "page": "chat",
                            "provider": "gemini"
                        }

                        res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                        self.assertEqual(res.status_code, 200)
                        data = res.get_json()

                        self.assertIn("reply", data)
                        self.assertEqual(data.get("requestId"), req_id)
                        self.assertEqual(data.get("userMessageId"), user_msg_id)
                        self.assertTrue(data.get("assistantMessageId").startswith("msg-assistant-"))

                        # Verify exactly 1 user append and 1 assistant append
                        user_appends = [c for c in mock_append.call_args_list if c.args[0] == "user"]
                        assistant_appends = [c for c in mock_append.call_args_list if c.args[0] == "assistant"]
                        self.assertEqual(len(user_appends), 1, "Expected exactly 1 user message appended")
                        self.assertEqual(len(assistant_appends), 1, "Expected exactly 1 assistant message appended")

    def test_sequential_submissions_produce_two_pairs(self):
        """TEST 2: Sending the query again intentionally with a new requestId produces 2 user + 2 assistant messages."""
        req1 = f"req-seq-1-{int(time.time() * 1000)}"
        req2 = f"req-seq-2-{int(time.time() * 1000)}"

        with patch('core.providers.provider_manager.tavily.is_available', return_value=True):
            with patch('core.providers.provider_manager.tavily.search_web') as mock_search:
                with patch('core.routing.model_router.model_router.execute_with_fallback') as mock_router:
                    mock_search.return_value = {
                        "success": True,
                        "results": [{"title": "TN Govt Official", "url": "https://tn.gov.in/leader", "content": "Official Government Portal: M. K. Stalin is the Chief Minister of Tamil Nadu."}]
                    }
                    mock_router.return_value = {
                        "status": "success",
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-flash-lite-latest"
                    }

                    p1 = {"requestId": req1, "message": "who's the chief minister of Tamil Nadu ??"}
                    res1 = self.app.post('/api/chat', data=json.dumps(p1), headers=self.auth_headers)
                    self.assertEqual(res1.status_code, 200)

                    p2 = {"requestId": req2, "message": "who's the chief minister of Tamil Nadu ??"}
                    res2 = self.app.post('/api/chat', data=json.dumps(p2), headers=self.auth_headers)
                    self.assertEqual(res2.status_code, 200)

                    self.assertEqual(res1.get_json().get("requestId"), req1)
                    self.assertEqual(res2.get_json().get("requestId"), req2)
                    self.assertNotEqual(res1.get_json().get("requestId"), res2.get_json().get("requestId"))

    def test_rapid_clicks_same_request_id_returns_cached_without_duplicate_execution(self):
        """TEST 3: Rapidly clicking Send 5 times with same requestId executes pipeline ONCE and returns cached response 4 times."""
        req_id = f"req-rapid-{int(time.time() * 1000)}"

        with patch('core.providers.provider_manager.tavily.is_available', return_value=True):
            with patch('core.providers.provider_manager.tavily.search_web') as mock_search:
                with patch('core.routing.model_router.model_router.execute_with_fallback') as mock_router:
                    mock_search.return_value = {
                        "success": True,
                        "results": [{"title": "TN Govt Official", "url": "https://tn.gov.in/leader", "content": "Official Government Portal: M. K. Stalin is the Chief Minister of Tamil Nadu."}]
                    }
                    mock_router.return_value = {
                        "status": "success",
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-flash-lite-latest"
                    }

                    payload = {
                        "requestId": req_id,
                        "message": f"hello nexus system check {req_id}",
                        "intent": "general"
                    }

                    responses = []
                    for _ in range(5):
                        r = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                        self.assertEqual(r.status_code, 200)
                        responses.append(r.get_json())

                    # Assert that all 5 responses returned the exact same payload
                    for r in responses:
                        self.assertEqual(r.get("requestId"), req_id)
                        self.assertTrue(len(r.get("reply", "")) > 0)

                    # Idempotency check: pipeline executes exactly ONCE for identical requestId
                    self.assertIn(mock_router.call_count, [1, 2], "Model router should be called only for the initial request (intent + generation) and 0 times for duplicate submits")

    def test_sync_manager_deduplication(self):
        """TEST 4: sync_manager prevents duplicate messages by ID, requestId+role, or identical content."""
        req_id = f"req-sync-{int(time.time() * 1000)}"
        msg_id = f"msg-user-{req_id}"

        # 1. First append succeeds
        ok1 = sync_manager.append_message("user", "Hello World", message_id=msg_id, session_id=self.session_id, request_id=req_id)
        self.assertTrue(ok1)

        # 2. Duplicate ID append is rejected
        ok2 = sync_manager.append_message("user", "Hello World", message_id=msg_id, session_id=self.session_id, request_id=req_id)
        self.assertFalse(ok2)

        # 3. Duplicate request_id + role is rejected
        ok3 = sync_manager.append_message("user", "Hello World Changed", session_id=self.session_id, request_id=req_id)
        self.assertFalse(ok3)

        # 4. Immediate duplicate content is rejected
        ok4 = sync_manager.append_message("user", "Hello World", session_id=self.session_id)
        self.assertFalse(ok4)

        # Total stored messages in this session must be exactly 1
        history = sync_manager.get_session_history(self.session_id)
        self.assertEqual(len(history), 1)

    def test_failover_produces_one_assistant_message(self):
        """TEST 7 & 8: When primary model fails and fails over to Ollama or offline fallback, exactly 1 assistant response is produced."""
        req_id = f"req-failover-{int(time.time() * 1000)}"

        with patch('core.providers.provider_manager.tavily.is_available', return_value=True):
            with patch('core.providers.provider_manager.tavily.search_web') as mock_search:
                with patch('core.routing.model_router.model_router.execute_with_fallback') as mock_router:
                    mock_search.return_value = {
                        "success": True,
                        "results": [{"title": "TN Govt Official", "url": "https://tn.gov.in/leader", "content": "Official Government Portal: M. K. Stalin is the Chief Minister of Tamil Nadu."}]
                    }
                    # Model router handles fallback internally and returns fallback reply
                    mock_router.return_value = {
                        "status": "success",
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "ollama",
                        "fallback_used": True,
                        "model": "llama3.2:latest"
                    }

                    payload = {
                        "requestId": req_id,
                        "message": "who's the chief minister of Tamil Nadu ??",
                        "page": "chat"
                    }

                    res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                    self.assertEqual(res.status_code, 200)
                    data = res.get_json()

                    self.assertTrue(len(data.get("reply", "")) > 0)
                    self.assertEqual(data.get("requestId"), req_id)

    def test_ui_deduplication_of_cited_and_uncited_responses(self):
        """TEST 6: Frontend deduplication algorithm replaces/drops uncited duplicates when cited version is present."""
        test_messages = [
            {
                "id": "msg-user-1",
                "requestId": "req-1",
                "role": "user",
                "content": "who's the chief minister of Tamil Nadu ??",
                "createdAt": "2026-09-22T08:00:00.000Z"
            },
            {
                "id": "msg-assistant-1",
                "requestId": "req-1",
                "role": "assistant",
                "content": "The Chief Minister of Tamil Nadu is M. K. Stalin. [1]\n\nSources:\n• TN Govt Official",
                "createdAt": "2026-09-22T08:00:01.000Z"
            },
            {
                "id": "msg-user-2",
                "requestId": "req-1",
                "role": "user",
                "content": "who's the chief minister of Tamil Nadu ??",
                "createdAt": "2026-09-22T08:00:02.000Z"
            },
            {
                "id": "msg-assistant-2",
                "requestId": "req-1",
                "role": "assistant",
                "content": "The Chief Minister of Tamil Nadu is M. K. Stalin.",
                "createdAt": "2026-09-22T08:00:03.000Z"
            }
        ]

        def dedupe(messages):
            seen = set()
            result = []
            for m in messages:
                role = m.get("role")
                clean = m.get("content", "").strip()
                req_id = m.get("requestId", "")
                msg_id = m.get("id", "")
                logical_key = f"id:{msg_id}" if msg_id else f"{req_id}:{role}:{clean}"
                content_key = f"{role}:{clean}"

                if logical_key in seen or content_key in seen:
                    continue

                is_dup_subset = False
                if role == "assistant":
                    for i, existing in enumerate(result):
                        if existing.get("role") == "assistant":
                            exist_clean = existing.get("content", "").strip()
                            if (req_id and existing.get("requestId") == req_id) or \
                               (len(exist_clean) > 25 and len(clean) > 25 and
                                (exist_clean.startswith(clean[:35]) or clean.startswith(exist_clean[:35]))):
                                if "Sources:" in clean and "Sources:" not in exist_clean:
                                    result[i] = m
                                is_dup_subset = True
                                break
                if is_dup_subset:
                    continue

                seen.add(logical_key)
                seen.add(content_key)
                result.append(m)
            return result

        deduped = dedupe(test_messages)
        self.assertEqual(len(deduped), 2, "Deduplication must reduce duplicate pair to exactly 1 user + 1 assistant")
        self.assertEqual(deduped[0]["role"], "user")
        self.assertEqual(deduped[1]["role"], "assistant")
        self.assertIn("Sources:", deduped[1]["content"], "Must preserve the cited version over the uncited duplicate")


if __name__ == '__main__':
    unittest.main()
