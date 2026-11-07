import unittest
from unittest.mock import patch, MagicMock
import requests
import json
import time
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.providers.tavily_provider import TavilyProvider
from core.providers.failure_classifier import FailureClassifier
from core.research.fast_research_engine import FastResearchEngine
from core.diagnostics.api_checker import APIChecker
from core.providers import provider_manager
from core.routing import model_router


class TestTavilyQuotaHandling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.temp_dir = tempfile.mkdtemp()
        cls.auth_dir = os.path.join(cls.temp_dir, 'auth')
        os.makedirs(cls.auth_dir, exist_ok=True)
        cls.mem_file = os.path.join(cls.temp_dir, 'nexus_memory.json')
        cls.shield_dir = os.path.join(cls.temp_dir, 'shield')
        os.makedirs(cls.shield_dir, exist_ok=True)
        cls.test_conv_file = os.path.join(cls.temp_dir, 'conversations.json')
        with open(cls.test_conv_file, 'w', encoding='utf-8') as f:
            f.write("{}")
        os.environ['NEXUS_TEST_MODE'] = '1'
        os.environ['NEXUS_AUTH_DIR'] = cls.auth_dir
        os.environ['NEXUS_MEMORY_FILE'] = cls.mem_file
        os.environ['NEXUS_SHIELD_DIR'] = cls.shield_dir
        os.environ['NEXUS_CONVERSATIONS_FILE'] = cls.test_conv_file
        from core.auth.decorators import reset_auth_singletons
        from pathlib import Path
        reset_auth_singletons(Path(cls.auth_dir))

    @classmethod
    def tearDownClass(cls):
        import shutil
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        os.environ.pop('NEXUS_AUTH_DIR', None)
        os.environ.pop('NEXUS_MEMORY_FILE', None)
        os.environ.pop('NEXUS_SHIELD_DIR', None)
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.tavily = TavilyProvider(api_key='tvly-mock-test-key-12345678')
        self._orig_pm_tavily = getattr(provider_manager.search_router, 'tavily', None)
        provider_manager.search_router.tavily = self.tavily
        self.egress_patcher = patch("core.providers.base.assert_network_egress_allowed")
        self.egress_patcher.start()
        self.engine = FastResearchEngine()
        self._orig_nvidia_avail = provider_manager.nvidia.is_available
        provider_manager.nvidia.is_available = lambda: False
        router = provider_manager.search_router
        self._orig_router_state = (router.brave, router.serper, router.duckduckgo, router.searxng)
        router.brave = None
        router.serper = None
        router.duckduckgo = None
        router.searxng = None
        try:
            self.engine.cache.clear()
            provider_manager.search_router.cache.clear()
        except Exception:
            pass

    def tearDown(self):
        self.egress_patcher.stop()
        provider_manager.search_router.tavily = self._orig_pm_tavily
        provider_manager.nvidia.is_available = self._orig_nvidia_avail
        router = provider_manager.search_router
        router.brave, router.serper, router.duckduckgo, router.searxng = self._orig_router_state

    def test_failure_classifier_432(self):
        err_type, retryable, reason = FailureClassifier.classify('Quota limit', status_code=432)
        self.assertEqual(err_type, 'NON_RETRYABLE_QUOTA_ERROR')
        self.assertFalse(retryable)
        self.assertIn('432', reason)

        state = FailureClassifier.classify_state('tavily', 'This request exceeds your plan set usage limit.', status_code=432)
        self.assertEqual(state, 'SEARCH_QUOTA_EXCEEDED')

    def test_tavily_search_http_432_zero_retries(self):
        mock_response = MagicMock()
        mock_response.status_code = 432
        mock_response.text = json.dumps({'detail': {'error': "This request exceeds your plan's set usage limit. Please upgrade your plan or contact support."}})

        with patch.object(requests.Session, 'post', return_value=mock_response) as mock_post:
            res = self.tavily.search('who is the chief minister of Tamil Nadu?')
            self.assertEqual(mock_post.call_count, 1)
            self.assertFalse(res['success'])
            self.assertEqual(res['status'], 
                              'QUOTA_EXCEEDED')
            self.assertEqual(res['status_code'], 432)
            self.assertEqual(res['attempts'], 1)
            self.assertFalse(res['retryable'])
            self.assertIn('search provider usage limit has been reached', res['error'])
            self.assertNotIn('{detail', res['error'])

    def test_fast_research_engine_blocks_gemini_on_quota(self):
        mock_response = MagicMock()
        mock_response.status_code = 432
        mock_response.text = json.dumps({'detail': {'error': 'This request exceeds your plan set usage limit.'}})

        with patch.object(requests.Session, 'post', return_value=mock_response):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                res = self.engine.research_and_synthesize(
                    'who is the chief minister of Tamil Nadu?',
                    bypass_cache=True
                )

                self.assertEqual(mock_llm.call_count, 0)
                self.assertFalse(res.get('gemini_called', True))
                self.assertEqual(res.get('status'), 'quota_exceeded')
                self.assertEqual(res.get('sources'), [])

                expected_msg = 'Live web search is temporarily unavailable because the search provider usage limit has been reached.'
                self.assertEqual(res.get('reply'), expected_msg)

                breakdown = res.get('latency_breakdown', {})
                self.assertEqual(breakdown.get('llm_ms'), 'NOT EXECUTED')
                self.assertEqual(breakdown.get('verification_ms'), 'NOT EXECUTED')

    def test_alternate_search_provider_failover(self):
        mock_alt_provider = MagicMock()
        mock_alt_provider.search_web.return_value = {
            'success': True,
            'results': [
                {
                    'title': 'Government of Tamil Nadu Official Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'source': 'tn.gov.in',
                    'domain': 'tn.gov.in',
                    'published_at': '2026-01-10',
                    'score': 0.95
                }
            ]
        }

        mock_tavily_response = MagicMock()
        mock_tavily_response.status_code = 432
        mock_tavily_response.text = json.dumps({'detail': {'error': 'Usage limit exceeded'}})

        provider_manager.alternate_search = mock_alt_provider
        provider_manager.search_router.alternate_search = mock_alt_provider
        provider_manager.search_router.alternate_provider = mock_alt_provider

        try:
            with patch.object(requests.Session, 'post', return_value=mock_tavily_response):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        'reply': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                        'provider': 'gemini',
                        'model': 'gemini-2.5-flash',
                        'fallback_used': False,
                        'status': 'success'
                    }

                    res = self.engine.research_and_synthesize(
                        'who is the chief minister of Tamil Nadu?',
                        bypass_cache=True
                    )

                    mock_alt_provider.search_web.assert_called_once()
                    self.assertEqual(mock_llm.call_count, 1)
                    self.assertTrue(res.get('gemini_called'))
                    self.assertEqual(len(res.get('sources')), 1)
                    self.assertIn('M. K. Stalin', res.get('reply'))
        finally:
            provider_manager.alternate_search = None
            provider_manager.search_router.alternate_search = None
            provider_manager.search_router.alternate_provider = None

    def test_exact_three_request_sequence(self):
        """
        Tests the exact sequence:
        REQUEST 1: Tavily succeeds, Gemini succeeds -> 1 user msg, 1 assistant msg, citation displayed.
        REQUEST 2: Tavily quota 432 -> Tavily retries = 0, Gemini calls = 0, clean unavailable message, previous answer untouched.
        REQUEST 3: Tavily quota 432 again -> same controlled behavior, no duplicate messages, no retry loop.
        """
        try:
            import sync_manager
        except ImportError:
            from server import sync_manager
        append_message = sync_manager.append_message
        get_session_history = sync_manager.get_session_history
        session_id = f"test_seq_session_{int(time.time() * 1000)}"

        # REQUEST 1: Success
        mock_success_resp = MagicMock()
        mock_success_resp.status_code = 200
        mock_success_resp.json.return_value = {
            "results": [
                {
                    "title": "TN Govt Official",
                    "url": "https://tn.gov.in",
                    "content": "M. K. Stalin is the Chief Minister of Tamil Nadu.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_success_resp):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {
                    "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin. [1]",
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "fallback_used": False,
                    "status": "success"
                }
                res1 = self.engine.research_and_synthesize("who's the chief minister of Tamil Nadu ??", bypass_cache=True)
                self.assertEqual(res1["status"], "success")
                self.assertIn("M. K. Stalin", res1["reply"])
                self.assertTrue(res1["gemini_called"])

                # Save turn 1
                append_message("user", "who's the chief minister of Tamil Nadu ??", session_id=session_id, request_id="req-seq-1")
                append_message("assistant", res1["reply"], session_id=session_id, request_id="req-seq-1")

        # REQUEST 2: Quota Exceeded (HTTP 432)
        mock_quota_resp = MagicMock()
        mock_quota_resp.status_code = 432
        mock_quota_resp.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        with patch.object(requests.Session, 'post', return_value=mock_quota_resp) as mock_post2:
            with patch.object(model_router, 'execute_with_fallback') as mock_llm2:
                res2 = self.engine.research_and_synthesize("who's the chief minister of Tamil Nadu ??", bypass_cache=True)
                self.assertEqual(mock_post2.call_count, 1) # 0 RETRIES
                self.assertEqual(mock_llm2.call_count, 0) # 0 GEMINI CALLS
                self.assertFalse(res2.get("gemini_called", True))
                self.assertEqual(res2["reply"], "Live web search is temporarily unavailable because the search provider usage limit has been reached.")
                self.assertNotIn("raw JSON", res2["reply"])
                self.assertNotIn("HTTP 432", res2["reply"])

                # Save turn 2
                append_message("user", "who's the chief minister of Tamil Nadu ??", session_id=session_id, request_id="req-seq-2")
                append_message("assistant", res2["reply"], session_id=session_id, request_id="req-seq-2")

        # REQUEST 3: Quota Exceeded Again
        with patch.object(requests.Session, 'post', return_value=mock_quota_resp) as mock_post3:
            with patch.object(model_router, 'execute_with_fallback') as mock_llm3:
                res3 = self.engine.research_and_synthesize("who's the chief minister of Tamil Nadu ??", bypass_cache=True)
                self.assertEqual(mock_post3.call_count, 1) # 0 RETRIES
                self.assertEqual(mock_llm3.call_count, 0) # 0 GEMINI CALLS
                self.assertEqual(res3["reply"], "Live web search is temporarily unavailable because the search provider usage limit has been reached.")

                # Save turn 3
                append_message("user", "who's the chief minister of Tamil Nadu ??", session_id=session_id, request_id="req-seq-3")
                append_message("assistant", res3["reply"], session_id=session_id, request_id="req-seq-3")

        # Check total messages and previous answer preservation
        history = get_session_history(session_id=session_id)
        self.assertEqual(len(history), 6) # Exactly 3 user + 3 assistant messages
        # Verify Turn 1 is untouched
        self.assertEqual(history[0]["content"], "who's the chief minister of Tamil Nadu ??")
        self.assertEqual(history[0]["request_id"], "req-seq-1")
        self.assertIn("M. K. Stalin", history[1]["content"])
        self.assertEqual(history[1]["request_id"], "req-seq-1")

        # Verify Turn 2 is clean unavailable message
        self.assertEqual(history[2]["request_id"], "req-seq-2")
        self.assertEqual(history[3]["content"], "Live web search is temporarily unavailable because the search provider usage limit has been reached.")
        self.assertEqual(history[3]["request_id"], "req-seq-2")

        # Verify Turn 3 is clean unavailable message
        self.assertEqual(history[4]["request_id"], "req-seq-3")
        self.assertEqual(history[5]["content"], "Live web search is temporarily unavailable because the search provider usage limit has been reached.")
        self.assertEqual(history[5]["request_id"], "req-seq-3")

    def test_api_checker_tavily_health_degraded_on_quota(self):
        mock_response = MagicMock()
        mock_response.status_code = 432
        mock_response.text = json.dumps({'detail': {'error': 'This request exceeds your plan set usage limit.'}})

        with patch.object(provider_manager.tavily, 'is_available', return_value=True), \
             patch.object(provider_manager.tavily, 'api_key', 'tvly-mock-key-12345678'), \
             patch.object(requests.Session, 'post', return_value=mock_response):
            health = APIChecker.check_tavily()
            self.assertEqual(health['status'], 'DEGRADED')
            self.assertEqual(health['health_state'], 'QUOTA_EXCEEDED')
            self.assertFalse(health['available'])
            self.assertIn('Plan usage limit reached', health['details'])
            self.assertNotEqual(health['status'], 'WORKING')


if __name__ == '__main__':
    unittest.main()
