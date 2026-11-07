import unittest
from unittest.mock import patch, MagicMock
import requests
import json
import time
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

try:
    import sync_manager
except ImportError:
    from server import sync_manager

try:
    import server
except ImportError:
    from server import server

from core.providers.tavily_provider import TavilyProvider
from core.providers.failure_classifier import FailureClassifier
from core.research.fast_research_engine import FastResearchEngine
from core.diagnostics.api_checker import APIChecker
from core.providers import provider_manager
from core.routing import model_router


from core.providers.alternate_search_provider import AlternateSearchProvider


class TestFinalSearchAcceptance(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp_dir = tempfile.mkdtemp()
        self.auth_dir = os.path.join(self.temp_dir, 'auth')
        os.makedirs(self.auth_dir, exist_ok=True)
        self.mem_file = os.path.join(self.temp_dir, 'nexus_memory.json')
        self.shield_dir = os.path.join(self.temp_dir, 'shield')
        os.makedirs(self.shield_dir, exist_ok=True)
        self.test_conv_file = os.path.join(self.temp_dir, 'conversations.json')
        with open(self.test_conv_file, 'w', encoding='utf-8') as f:
            f.write("{}")
        os.environ['NEXUS_TEST_MODE'] = '1'
        os.environ['NEXUS_AUTH_DIR'] = self.auth_dir
        os.environ['NEXUS_MEMORY_FILE'] = self.mem_file
        os.environ['NEXUS_SHIELD_DIR'] = self.shield_dir
        os.environ['NEXUS_CONVERSATIONS_FILE'] = self.test_conv_file

        from core.auth.decorators import reset_auth_singletons
        from pathlib import Path
        reset_auth_singletons(Path(self.auth_dir))

        self.tavily = TavilyProvider(api_key='tvly-mock-test-key-12345678')
        self.engine = FastResearchEngine()
        self.alt_disabled = AlternateSearchProvider(provider_type="")
        self.alt_disabled.is_available = lambda: False
        provider_manager.tavily = self.tavily
        provider_manager.alternate_search = self.alt_disabled
        self.engine.provider_manager.tavily = self.tavily
        self.engine.provider_manager.alternate_search = self.alt_disabled
        
        router = self.engine.provider_manager.search_router
        self._orig_router_state = (router.brave, router.serper, router.duckduckgo, router.searxng, getattr(router, "alternate_search", None), getattr(router, "alternate_provider", None), getattr(router, "tavily", None))
        router.tavily = self.tavily
        router.brave = None
        router.serper = None
        router.duckduckgo = None
        router.searxng = None
        router.alternate_search = self.alt_disabled
        router.alternate_provider = self.alt_disabled
        self.egress_patcher = patch("core.providers.base.assert_network_egress_allowed")
        self.egress_patcher.start()

        self._orig_nvidia_avail = provider_manager.nvidia.is_available
        provider_manager.nvidia.is_available = lambda: False

        self.session_id = f"test_acceptance_{int(time.time() * 1000)}"
        sync_manager.clear_session(self.session_id)
        with server._processed_requests_lock:
            server._processed_requests.clear()
        self.app = server.app.test_client()

        from core.auth import session_manager
        self.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        self.auth_headers = {"Authorization": f"Bearer {self.auth_token}", "Content-Type": "application/json"}
        try:
            self.engine.provider_manager.search_router.cache.clear()
            self.engine.cache.clear()
        except Exception:
            pass

        orig_post = self.app.post
        def _authed_post(*args, **kwargs):
            headers = kwargs.get('headers')
            if headers is None:
                headers = {}
            if 'Authorization' not in headers:
                headers = dict(headers)
                headers.update(self.auth_headers)
                kwargs['headers'] = headers
            return orig_post(*args, **kwargs)
        self.app.post = _authed_post

    def tearDown(self):
        import shutil
        provider_manager.nvidia.is_available = self._orig_nvidia_avail
        router = self.engine.provider_manager.search_router
        self.egress_patcher.stop()
        router.brave, router.serper, router.duckduckgo, router.searxng, router.alternate_search, router.alternate_provider, router.tavily = self._orig_router_state
        sync_manager.delete_session(self.session_id)
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        os.environ.pop('NEXUS_AUTH_DIR', None)
        os.environ.pop('NEXUS_MEMORY_FILE', None)
        os.environ.pop('NEXUS_SHIELD_DIR', None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_phase1_normal_success(self):
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'results': [
                {
                    'title': 'Tamil Nadu Government Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'score': 0.96
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_search_resp) as mock_search_post:
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {
                    'reply': 'The Chief Minister of Tamil Nadu is M. K. Stalin. [1]',
                    'provider': 'gemini',
                    'model': 'gemini-2.5-flash',
                    'fallback_used': False,
                    'status': 'success'
                }

                res = self.engine.research_and_synthesize(
                    "who's the chief minister of Tamil Nadu ??",
                    bypass_cache=True
                )

                self.assertEqual(mock_search_post.call_count, 1)
                self.assertEqual(mock_llm.call_count, 1)
                self.assertEqual(res['status'], 'success')
                self.assertTrue(res['gemini_called'])
                self.assertIn('M. K. Stalin', res['reply'])
                self.assertIn('[1]', res['reply'])
                self.assertIn('Sources:', res['reply'])

    def test_phase2_tavily_http_432(self):
        mock_432_resp = MagicMock()
        mock_432_resp.status_code = 432
        mock_432_resp.text = json.dumps({'detail': {'error': "This request exceeds your plan set usage limit."}})

        with patch.object(requests.Session, 'post', return_value=mock_432_resp) as mock_post:
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                res = self.engine.research_and_synthesize(
                    "who's the chief minister of Tamil Nadu ??",
                    bypass_cache=True
                )

                self.assertEqual(mock_post.call_count, 1)
                self.assertEqual(mock_llm.call_count, 0)
                self.assertFalse(res.get('gemini_called', True))
                self.assertEqual(res['status'], 'quota_exceeded')
                self.assertEqual(res['reply'], 'Live web search is temporarily unavailable because the search provider usage limit has been reached.')
                self.assertNotIn('detail', res['reply'])
                self.assertNotIn('HTTP 432', res['reply'])


    def test_phase3_rapid_duplicate(self):
        req_id = f"req-rapid-{int(time.time() * 1000)}"
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'results': [
                {
                    'title': 'Tamil Nadu Government Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'score': 0.96
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_search_resp) as mock_search_post:
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {'reply': 'The Chief Minister is M. K. Stalin [1]', 'provider': 'gemini', 'model': 'gemini-2.5-flash', 'status': 'success'}

                responses = []
                for _ in range(5):
                    payload = {
                        'requestId': req_id,
                        'message': "who's the chief minister of Tamil Nadu ??",
                        'page': 'chat'
                    }
                    resp = self.app.post('/api/chat', data=json.dumps(payload), content_type='application/json')
                    responses.append(resp.get_json())

                self.assertEqual(mock_search_post.call_count, 1)
                self.assertEqual(mock_llm.call_count, 1)

    def test_phase4_legitimate_repeat(self):
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'results': [
                {
                    'title': 'Tamil Nadu Government Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'score': 0.96
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_search_resp):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {'reply': 'The Chief Minister is M. K. Stalin [1]', 'provider': 'gemini', 'model': 'gemini-2.5-flash', 'status': 'success'}

                req1 = f"req-repeat-1-{int(time.time() * 1000)}"
                resp1 = self.app.post('/api/chat', data=json.dumps({
                    'requestId': req1,
                    'message': "who's the chief minister of Tamil Nadu ??",
                    'page': 'chat'
                }), content_type='application/json')
                self.assertEqual(resp1.status_code, 200)

                req2 = f"req-repeat-2-{int(time.time() * 1000) + 1}"
                resp2 = self.app.post('/api/chat', data=json.dumps({
                    'requestId': req2,
                    'message': "who's the chief minister of Tamil Nadu ??",
                    'page': 'chat'
                }), content_type='application/json')
                self.assertEqual(resp2.status_code, 200)

                hist = sync_manager.get_session_history("default_session")
                # Ensure second request is not dropped
                self.assertTrue(len(hist) >= 4)

    def test_phase5_gemini_failure_and_fallback(self):
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'results': [
                {
                    'title': 'Tamil Nadu Government Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'score': 0.96
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_search_resp):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {
                    'reply': 'Grounded answer from fallback [1]',
                    'provider': 'ollama',
                    'model': 'llama3.2:latest',
                    'fallback_used': True,
                    'status': 'success'
                }

                res = self.engine.research_and_synthesize(
                    "who's the chief minister of Tamil Nadu ??",
                    bypass_cache=True
                )

                self.assertEqual(res['status'], 'success')
                self.assertIn('fallback', res['reply'])
                self.assertEqual(len(res['sources']), 1)

    def test_phase6_tavily_transient_failure(self):
        mock_transient = MagicMock()
        mock_transient.status_code = 503
        mock_transient.text = 'Service Temporarily Unavailable'

        with patch.object(requests.Session, 'post', return_value=mock_transient) as mock_post:
            res = self.engine.research_and_synthesize(
                "who's the chief minister of Tamil Nadu ??",
                bypass_cache=True
            )

            self.assertEqual(mock_post.call_count, 3)
            self.assertEqual(res['status'], 'search_failed')
            self.assertFalse(res.get('gemini_called', True))
            self.assertEqual(res['reply'], "Live web search is temporarily unavailable. Please try again later.")

    def test_phase7_tavily_non_retryable_failure(self):
        mock_401 = MagicMock()
        mock_401.status_code = 401
        mock_401.text = 'Unauthorized - Invalid API Key'

        with patch.object(requests.Session, 'post', return_value=mock_401) as mock_post:
            res = self.engine.research_and_synthesize(
                "who's the chief minister of Tamil Nadu ??",
                bypass_cache=True
            )

            self.assertEqual(mock_post.call_count, 1)
            self.assertEqual(res['status'], 'search_failed')
            self.assertFalse(res.get('gemini_called', True))
            self.assertEqual(res['reply'], "Live web search is temporarily unavailable. Please try again later.")

    def test_phase8_http_432_repeat(self):
        err_type, retryable, reason = FailureClassifier.classify('Quota exceeded', status_code=432)
        self.assertEqual(err_type, 'NON_RETRYABLE_QUOTA_ERROR')
        self.assertFalse(retryable)

        state = FailureClassifier.classify_state('tavily', 'usage limit exceeded', status_code=432)
        self.assertEqual(state, 'SEARCH_QUOTA_EXCEEDED')

    def test_phase9_history_reconciliation(self):
        sync_manager.append_message('user', 'Initial question', session_id=self.session_id, request_id='req-init')
        sync_manager.append_message('assistant', 'Initial answer', session_id=self.session_id, request_id='req-init')

        sync_manager.append_message('user', 'Second question', session_id=self.session_id, request_id='req-second')
        sync_manager.append_message('assistant', 'Second answer', session_id=self.session_id, request_id='req-second')

        hist = sync_manager.get_session_history(self.session_id)
        msg_ids = [m['message_id'] for m in hist]
        self.assertEqual(len(msg_ids), len(set(msg_ids)))
        self.assertEqual(len(hist), 4)

    def test_phase10_streaming_lifecycle(self):
        chunks_received = []
        def _on_chunk(token):
            chunks_received.append(token)

        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'results': [
                {
                    'title': 'Tamil Nadu Government Portal',
                    'url': 'https://tn.gov.in/chief_minister',
                    'content': 'The Chief Minister of Tamil Nadu is M. K. Stalin.',
                    'score': 0.96
                }
            ]
        }

        with patch.object(requests.Session, 'post', return_value=mock_search_resp):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                def _mock_execute(*args, **kwargs):
                    cb = kwargs.get('on_chunk')
                    if cb:
                        for token in ['The ', 'Chief ', 'Minister ', 'is ', 'M. K. Stalin.']:
                            cb(token)
                    return {'reply': 'The Chief Minister is M. K. Stalin. [1]', 'provider': 'gemini', 'model': 'gemini-2.5-flash', 'status': 'success'}

                mock_llm.side_effect = _mock_execute

                res = self.engine.research_and_synthesize(
                    "who's the chief minister of Tamil Nadu ??",
                    on_chunk=_on_chunk,
                    bypass_cache=True
                )

                self.assertEqual(len(chunks_received), 5)
                self.assertIn('M. K. Stalin', res['reply'])


if __name__ == '__main__':
    unittest.main()
