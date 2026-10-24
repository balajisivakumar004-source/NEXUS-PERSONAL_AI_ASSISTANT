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
from core.ultron_core import UltronCore
from ai.brain_manager import brain_manager
from core.intent.intent_recognizer import intent_recognizer
from core.intent.intent_router import intent_router
from core.research.query_optimizer import QueryOptimizer
from core.research import fast_research_engine


class TestChatStopAndLifecycle(unittest.TestCase):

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
        self.session_id = f"test_lifecycle_session_{int(time.time() * 1000)}"
        sync_manager.clear_session(self.session_id)
        with server._processed_requests_lock:
            server._processed_requests.clear()
        with server._canceled_chat_requests_lock:
            server._canceled_chat_requests.clear()
        self.app = server.app.test_client()
        from core.auth import session_manager
        self.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        self.auth_headers = {"Authorization": f"Bearer {self.auth_token}", "Content-Type": "application/json"}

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

    def test_01_current_chief_minister_with_authoritative_sources(self):
        """1. Current Chief Minister question with authoritative sources:
           Routes through research pipeline and synthesizes answer using primary sources (e.g. tn.gov.in)
           including source references and verification date."""
        req_id = f"req-cm-auth-{int(time.time() * 1000)}"

        mock_search_results = {
            "success": True,
            "results": [
                {
                    "title": "Government of Tamil Nadu - Chief Minister Profile",
                    "url": "https://tn.gov.in/portal/chief-minister",
                    "content": "Official Government Portal: Hon'ble Chief Minister C. Joseph Vijay assumed office as Chief Minister of Tamil Nadu.",
                    "score": 0.95
                },
                {
                    "title": "Tamil Nadu Legislative Assembly - Council of Ministers",
                    "url": "https://assembly.tn.gov.in/ministers",
                    "content": "Hon'ble Thiru C. Joseph Vijay, Chief Minister of Tamil Nadu.",
                    "score": 0.92
                }
            ]
        }

        with patch('core.providers.provider_manager.search_web', return_value=mock_search_results), \
             patch('core.providers.provider_manager.nvidia.is_available', return_value=True), \
             patch('core.providers.provider_manager.nvidia.generate', return_value="According to official Tamil Nadu Government and Legislative Assembly records, C. Joseph Vijay serves as the Chief Minister of Tamil Nadu."):

                payload = {
                    "requestId": req_id,
                    "message": "who is the chief minister of tamil nadu"
                }

                res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                self.assertEqual(res.status_code, 200)
                data = res.get_json()
                reply = data.get("reply", "")

                self.assertIn("C. Joseph Vijay", reply)
                self.assertIn("Sources:", reply)
                self.assertIn("https://tn.gov.in", reply)
                self.assertIn("Verified as of", reply)

    def test_02_historical_chief_minister_question(self):
        """2. Historical Chief Minister question:
           Questions about former/historical leaders (e.g. first Chief Minister) are handled
           accurately without being confused with current officeholders."""
        core = UltronCore()
        q = "who was the first chief minister of tamil nadu?"

        # Should be answered either via historical facts or search
        with patch('core.research.fast_research_engine.fast_research_engine.research_and_synthesize') as mock_synth:
            mock_synth.return_value = {
                "reply": "C. N. Annadurai was the first Chief Minister of Tamil Nadu after the state was renamed in 1969.",
                "status": "success"
            }
            res = core.process_message(q)
            self.assertEqual(res.get("status"), "success")
            self.assertIn("Annadurai", res.get("reply"))

    def test_03_current_officeholder_with_unavailable_network(self):
        """3. Current officeholder with unavailable network:
           When fresh verification fails (offline / network error), NEXUS discloses uncertainty
           with the verification date rather than returning outdated cached information or guessing."""
        core = UltronCore()

        with patch('core.research.fast_research_engine.fast_research_engine.research_and_synthesize') as mock_synth:
            mock_synth.return_value = {
                "reply": "Live web search is temporarily unavailable. Please try again later.",
                "status": "search_failed"
            }

            res = core.process_message("who is the current chief minister of tamil nadu")
            reply = res.get("reply", "")

            # Must disclose uncertainty clearly
            self.assertIn("Real-time web verification is currently unavailable", reply)
            self.assertIn("Unable to independently verify", reply)
            self.assertIn("official government records", reply)
            # Must NOT state an outdated name with false confidence
            self.assertNotIn("M. K. Stalin is the Chief Minister", reply)

    def test_04_outdated_cached_information_bypassed(self):
        """4. Outdated cached information:
           QueryOptimizer.is_freshness_required causes fast_research_engine to bypass stale cache
           for time-sensitive / current officeholder queries."""
        query = "who is the current chief minister of tamil nadu"
        self.assertTrue(QueryOptimizer.is_freshness_required(query), "Current officeholder must require freshness")

        # Verify that cache is bypassed in fast_research_engine for fresh queries
        engine = fast_research_engine
        engine.cache.set("chief minister of tamil nadu", {"reply": "Outdated 2021 Data", "from_cache": True})

        with patch('core.providers.provider_manager.search_web') as mock_search:
            mock_search.return_value = {
                "success": True,
                "results": [{"title": "TN Govt", "url": "https://tn.gov.in", "content": "Chief Minister C. Joseph Vijay", "score": 0.9}]
            }
            search_pack = engine.search_and_verify(query)
            # The stale cache entry was bypassed because is_fresh is True
            self.assertFalse(search_pack.get("from_cache", False))

    def test_05_active_request_cancellation(self):
        """5. Active request cancellation:
           An in-flight request is halted via /api/chat/cancel; backend discards output and skips persistence."""
        req_id = f"req-cancel-active-{int(time.time() * 1000)}"

        # Pre-register cancellation
        cancel_res = self.app.post('/api/chat/cancel', data=json.dumps({"requestId": req_id}), headers=self.auth_headers)
        self.assertEqual(cancel_res.status_code, 200)

        with patch.object(server.sync_manager, 'append_message', wraps=sync_manager.append_message) as mock_append:
            payload = {"requestId": req_id, "message": "generate large complex data set"}
            res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertEqual(data.get("status"), "canceled")

            # Assistant response must NOT be persisted
            assistant_appends = [c for c in mock_append.call_args_list if c.args[0] == "assistant"]
            self.assertEqual(len(assistant_appends), 0)

    def test_06_cancellation_during_provider_fallback(self):
        """6. Cancellation during provider fallback:
           When cancel is issued while a provider is falling over, the fallback output is discarded."""
        req_id = f"req-cancel-fallback-{int(time.time() * 1000)}"

        def simulate_cancellation_during_fallback(*args, **kwargs):
            # Client cancels mid-execution
            with server._canceled_chat_requests_lock:
                server._canceled_chat_requests.add(req_id)
            return "This fallback response must be dropped."

        with patch.object(server.sync_manager, 'append_message', wraps=sync_manager.append_message) as mock_append:
            with patch('ai.brain_manager.brain_manager.generate_chat_response', side_effect=simulate_cancellation_during_fallback):
                payload = {"requestId": req_id, "message": "perform research failover"}
                res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                self.assertEqual(res.status_code, 200)
                data = res.get_json()
                self.assertEqual(data.get("status"), "canceled")

                # Fallback output must not be persisted
                assistant_appends = [c for c in mock_append.call_args_list if c.args[0] == "assistant"]
                self.assertEqual(len(assistant_appends), 0)

    def test_07_concurrent_requests(self):
        """7. Concurrent requests:
           Multiple simultaneous requests maintain distinct request IDs and unique responses."""
        req1 = f"req-concurrent-1-{int(time.time() * 1000)}"
        req2 = f"req-concurrent-2-{int(time.time() * 1000)}"

        with patch('ai.brain_manager.brain_manager.generate_chat_response', side_effect=["Response One", "Response Two"]):
            res1 = self.app.post('/api/chat', data=json.dumps({"requestId": req1, "message": "query one"}), headers=self.auth_headers)
            res2 = self.app.post('/api/chat', data=json.dumps({"requestId": req2, "message": "query two"}), headers=self.auth_headers)

            self.assertEqual(res1.status_code, 200)
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(res1.get_json().get("requestId"), req1)
            self.assertEqual(res2.get_json().get("requestId"), req2)
            self.assertNotEqual(res1.get_json().get("reply"), res2.get_json().get("reply"))

    def test_08_late_backend_completion_after_browser_abort(self):
        """8. Late backend completion after browser abort:
           If the client aborts and the server thread finishes later, the backend suppresses storage persistence."""
        req_id = f"req-late-abort-{int(time.time() * 1000)}"

        # Client sends cancel signal
        self.app.post('/api/chat/cancel', data=json.dumps({"requestId": req_id}), headers=self.auth_headers)

        with patch.object(server.sync_manager, 'append_message', wraps=sync_manager.append_message) as mock_append:
            with patch('ai.brain_manager.brain_manager.generate_chat_response', return_value="Late completed message"):
                payload = {"requestId": req_id, "message": "heavy background query"}
                res = self.app.post('/api/chat', data=json.dumps(payload), headers=self.auth_headers)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json().get("status"), "canceled")

                # Verify late completion was NOT appended
                assistant_appends = [c for c in mock_append.call_args_list if c.args[0] == "assistant"]
                self.assertEqual(len(assistant_appends), 0)

    def test_09_identical_messages_submitted_intentionally(self):
        """9. Identical messages submitted intentionally:
           Submitting the identical prompt with different requestIds (e.g. 2 sequential turns)
           preserves both messages in sync_manager without improper deduplication."""
        req1 = f"req-identical-1-{int(time.time() * 1000)}"
        req2 = f"req-identical-2-{int(time.time() * 1000)}"

        ok1 = sync_manager.append_message("user", "Yes, proceed with deployment.", session_id=self.session_id, request_id=req1)
        self.assertTrue(ok1)

        ok2 = sync_manager.append_message("user", "Yes, proceed with deployment.", session_id=self.session_id, request_id=req2)
        self.assertTrue(ok2, "Identical message with a new requestId must be preserved")

        history = sync_manager.get_session_history(self.session_id)
        self.assertEqual(len(history), 2, "Both user messages must exist")

    def test_10_distinct_messages_with_similar_timestamps(self):
        """10. Distinct messages with similar timestamps:
           Distinct messages sent close together in time are never dropped by deduplication."""
        now = int(time.time() * 1000)

        ok1 = sync_manager.append_message("user", "Hello", timestamp=now, session_id=self.session_id)
        ok2 = sync_manager.append_message("user", "How are you?", timestamp=now + 50, session_id=self.session_id)

        self.assertTrue(ok1)
        self.assertTrue(ok2)

        history = sync_manager.get_session_history(self.session_id)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["content"], "Hello")
        self.assertEqual(history[1]["content"], "How are you?")

    def test_11_legitimate_messages_containing_stop_not_canceled(self):
        """11. Legitimate messages containing words such as 'stop' without incorrectly canceling them:
           Messages like 'Where is the bus stop?' or 'How do I stop a leak?' must NOT be treated as system halt."""
        legitimate_queries = [
            "Where is the nearest bus stop?",
            "How do I stop a water leak?",
            "Don't stop believing",
            "Stop and smell the flowers"
        ]

        core = UltronCore()
        with patch('ai.brain_manager.brain_manager.generate_chat_response', return_value="Here is helpful information about your question."):
            with patch('task_router.device_router.device_router.execute_action', return_value={"reply": "Bus stop location found nearby."}):
                for q in legitimate_queries:
                    # Check intent recognizer
                    intent_obj = intent_recognizer.recognize(q)
                    self.assertNotEqual(intent_obj.get("intent"), "stop_or_cancel", f"Query '{q}' was mistakenly routed to stop_or_cancel!")

                    # Check UltronCore processing
                    res = core.process_message(q)
                    reply = res.get("reply", "").lower()
                    self.assertNotIn("operations halted", reply, f"Query '{q}' received operational halt reply: {res.get('reply')}")


if __name__ == '__main__':
    unittest.main()
