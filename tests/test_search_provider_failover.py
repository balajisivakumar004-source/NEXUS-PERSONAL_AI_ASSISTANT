import unittest
from unittest.mock import patch, MagicMock
import requests
import json
import time
import os
import sys
import threading
import concurrent.futures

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
from core.providers.alternate_search_provider import AlternateSearchProvider
from core.routing.search_provider_router import SearchProviderRouter, search_provider_router
from core.research.fast_research_engine import FastResearchEngine
from core.diagnostics.api_checker import APIChecker
from core.providers import provider_manager
from core.routing import model_router


class TestSearchProviderFailover(unittest.TestCase):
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
        os.environ['NEXUS_TEST_DATA_DIR'] = self.temp_dir
        os.environ['NEXUS_AUTH_DIR'] = self.auth_dir
        os.environ['NEXUS_MEMORY_FILE'] = self.mem_file
        os.environ['NEXUS_SHIELD_DIR'] = self.shield_dir
        os.environ['NEXUS_CONVERSATIONS_FILE'] = self.test_conv_file

        from core.auth.decorators import reset_auth_singletons
        from pathlib import Path
        reset_auth_singletons(Path(self.auth_dir))

        self.tavily = TavilyProvider(api_key='tvly-mock-test-key-12345678')
        self.alt_search = AlternateSearchProvider(provider_type='brave', api_key='BS-mock-brave-key-12345')
        os.environ['ENABLE_COMMERCIAL_SEARCH'] = 'true'
        self._orig_pm_tavily = getattr(provider_manager, 'tavily', None)
        self._orig_pm_alt = getattr(provider_manager, 'alternate_search', None)
        self._orig_pm_router = getattr(provider_manager, 'search_router', None)
        self.router = SearchProviderRouter(primary_provider=self.tavily, alternate_provider=self.alt_search, enable_commercial_search=True)
        provider_manager.tavily = self.tavily
        provider_manager.alternate_search = self.alt_search
        provider_manager.search_router = self.router
        self.egress_patcher = patch("core.providers.base.assert_network_egress_allowed")
        self.egress_patcher.start()
        self._orig_nvidia_avail = provider_manager.nvidia.is_available
        provider_manager.nvidia.is_available = lambda: False
        self._orig_ollama_avail = provider_manager.ollama.is_available
        provider_manager.ollama.is_available = lambda: False
        self._orig_gemini_generate = getattr(provider_manager.gemini, 'generate', None)
        def _synth_forwarder(prompt=None, system_instruction=None, on_chunk=None, **kwargs):
            res = model_router.execute_with_fallback(
                task="synthesis",
                prompt=prompt,
                system_instruction=system_instruction,
                on_chunk=on_chunk
            )
            if isinstance(res, dict):
                return res.get("reply", "")
            return str(res) if res is not None else ""
        self.engine = FastResearchEngine()
        self.engine.provider_manager.gemini.generate = _synth_forwarder
        provider_manager.gemini.generate = _synth_forwarder
        self.session_id = f"test_failover_session_{int(time.time() * 1000)}"
        sync_manager.clear_session(self.session_id)
        with server._processed_requests_lock:
            server._processed_requests.clear()
        self.app = server.app.test_client()
        from core.auth import session_manager
        self.auth_token, _ = session_manager.create_session("nexus_admin", role="OWNER")
        self.auth_headers = {"Authorization": f"Bearer {self.auth_token}", "Content-Type": "application/json"}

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

        orig_get = self.app.get
        def _authed_get(*args, **kwargs):
            headers = kwargs.get('headers')
            if headers is None:
                headers = {}
            if 'Authorization' not in headers:
                headers = dict(headers)
                headers.update(self.auth_headers)
                kwargs['headers'] = headers
            return orig_get(*args, **kwargs)
        self.app.get = _authed_get

    def tearDown(self):
        if hasattr(self, '_orig_gemini_generate') and self._orig_gemini_generate:
            provider_manager.gemini.generate = self._orig_gemini_generate
        self.egress_patcher.stop()
        provider_manager.tavily = self._orig_pm_tavily
        provider_manager.alternate_search = self._orig_pm_alt
        provider_manager.search_router = self._orig_pm_router
        import shutil
        provider_manager.nvidia.is_available = self._orig_nvidia_avail
        provider_manager.ollama.is_available = self._orig_ollama_avail
        sync_manager.delete_session(self.session_id)
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        os.environ.pop('NEXUS_AUTH_DIR', None)
        os.environ.pop('NEXUS_MEMORY_FILE', None)
        os.environ.pop('NEXUS_SHIELD_DIR', None)
        os.environ.pop('ENABLE_COMMERCIAL_SEARCH', None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -----------------------------------------------------------------
    # TEST A: TAVILY NORMAL SUCCESS
    # -----------------------------------------------------------------
    def test_a_tavily_success(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "results": [
                {
                    "title": "Government of Tamil Nadu",
                    "url": "https://tn.gov.in/chief_minister",
                    "content": "M. K. Stalin serves as the Chief Minister of Tamil Nadu.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.tavily, 'search', wraps=self.tavily.search) as spy_tavily:
            self.tavily.search_web = spy_tavily
            with patch.object(requests.Session, 'post', return_value=mock_resp) as mock_post:
                with patch.object(self.alt_search, 'search') as mock_alt:
                    with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                        mock_llm.return_value = {
                            "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                            "provider": "gemini",
                            "model": "gemini-2.5-flash",
                            "status": "success",
                            "fallback_used": False
                        }

                        res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                        self.assertEqual(mock_post.call_count, 1)
                        self.assertEqual(mock_alt.call_count, 0)  # Alternate NOT called
                        self.assertEqual(mock_llm.call_count, 1)   # Exactly 1 Gemini call
                        self.assertEqual(res["status"], "success")
                        self.assertTrue(res["gemini_called"])
                        self.assertIn("M. K. Stalin", res["reply"])
                        self.assertIn("Sources:", res["reply"])

    # -----------------------------------------------------------------
    # TEST B: TAVILY HTTP 432 QUOTA FAILOVER (0 retries, Alternate succeeds)
    # -----------------------------------------------------------------
    def test_b_tavily_http_432_failover(self):
        mock_432_resp = MagicMock()
        mock_432_resp.status_code = 432
        mock_432_resp.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu Govt Portal Official",
                        "url": "https://tn.gov.in/leader",
                        "description": "M. K. Stalin is the current Chief Minister of Tamil Nadu.",
                        "page_age": "2026-01-15"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_432_resp) as mock_post:
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp) as mock_get:
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                    # Tavily: exactly 1 attempt (0 retries on 432)
                    self.assertEqual(mock_post.call_count, 1)
                    # Alternate provider called once
                    self.assertEqual(mock_get.call_count, 1)
                    # Gemini called once with alternate evidence
                    self.assertEqual(mock_llm.call_count, 1)
                    self.assertEqual(res["status"], "success")
                    self.assertTrue(res["gemini_called"])
                    self.assertIn("M. K. Stalin", res["reply"])
                    self.assertIn("Sources:", res["reply"])
                    self.assertNotIn("432", res["reply"])
                    self.assertNotIn("Tavily", res["reply"])
                    self.assertNotIn("usage limit", res["reply"])

    # -----------------------------------------------------------------
    # TEST C: TAVILY HTTP 500 (Bounded retry then Alternate provider)
    # -----------------------------------------------------------------
    def test_c_tavily_http_500_retry_and_failover(self):
        mock_500_resp = MagicMock()
        mock_500_resp.status_code = 500
        mock_500_resp.text = "Internal Server Error"

        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu Govt Portal Official",
                        "url": "https://tn.gov.in/leader",
                        "description": "M. K. Stalin is the Chief Minister of Tamil Nadu.",
                        "page_age": "2026-01-15"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_500_resp) as mock_post:
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp) as mock_get:
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                    # Tavily bounded retries = 3 total attempts
                    self.assertEqual(mock_post.call_count, 3)
                    # Alternate provider then called
                    self.assertEqual(mock_get.call_count, 1)
                    # Gemini called with alternate results
                    self.assertEqual(mock_llm.call_count, 1)
                    self.assertEqual(res["status"], "success")

    # -----------------------------------------------------------------
    # TEST D: TAVILY TIMEOUT (Bounded retry then Alternate provider)
    # -----------------------------------------------------------------
    def test_d_tavily_timeout_retry_and_failover(self):
        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu Govt Portal Official",
                        "url": "https://tn.gov.in/leader",
                        "description": "M. K. Stalin is the Chief Minister of Tamil Nadu.",
                        "page_age": "2026-01-15"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', side_effect=requests.exceptions.ConnectTimeout("Timed out")) as mock_post:
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp) as mock_get:
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                    self.assertEqual(mock_post.call_count, 3)
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(mock_llm.call_count, 1)
                    self.assertEqual(res["status"], "success")

    # -----------------------------------------------------------------
    # TEST E: TAVILY HTTP 401/403 (0 retries, immediate Alternate failover)
    # -----------------------------------------------------------------
    def test_e_tavily_http_401_zero_retry_failover(self):
        mock_401_resp = MagicMock()
        mock_401_resp.status_code = 401
        mock_401_resp.text = "Unauthorized - Invalid API Key"

        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu Govt Portal Official",
                        "url": "https://tn.gov.in/leader",
                        "description": "M. K. Stalin is the Chief Minister of Tamil Nadu.",
                        "page_age": "2026-01-15"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_401_resp) as mock_post:
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp) as mock_get:
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                    # 0 retries on 401
                    self.assertEqual(mock_post.call_count, 1)
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(mock_llm.call_count, 1)
                    self.assertEqual(res["status"], "success")

    # -----------------------------------------------------------------
    # TEST F: ALTERNATE PROVIDER FAILURE & TERTIARY ATTEMPT
    # -----------------------------------------------------------------
    def test_f_alternate_provider_failure_chains_to_tertiary(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "Quota limit exceeded."}})

        mock_brave_fail = MagicMock()
        mock_brave_fail.status_code = 500
        mock_brave_fail.text = "Brave Server Error"

        mock_tertiary = MagicMock()
        mock_tertiary.provider_name = "custom_search"
        mock_tertiary.search.return_value = {
            "provider": "custom_search",
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [
                {
                    "title": "Government Portal",
                    "url": "https://tn.gov.in/chief_minister",
                    "content": "The Chief Minister of Tamil Nadu is M. K. Stalin.",
                    "domain": "tn.gov.in",
                    "score": 0.95
                }
            ]
        }

        self.router.tertiary_provider = mock_tertiary
        try:
            with patch.object(requests.Session, 'post', return_value=mock_432):
                with patch.object(requests.Session, 'get', return_value=mock_brave_fail):
                    with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                        mock_llm.return_value = {
                            "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
                            "provider": "gemini",
                            "model": "gemini-2.5-flash",
                            "status": "success",
                            "fallback_used": False
                        }

                        res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                        mock_tertiary.search.assert_called_once()
                        self.assertEqual(mock_llm.call_count, 1)
                        self.assertEqual(res["status"], "success")
        finally:
            self.router.tertiary_provider = None

    # -----------------------------------------------------------------
    # TEST G: ALL PROVIDERS FAIL (Gemini blocked, clean unavailable)
    # -----------------------------------------------------------------
    def test_g_all_providers_fail_blocks_gemini(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "Quota limit exceeded."}})

        mock_brave_fail = MagicMock()
        mock_brave_fail.status_code = 500
        mock_brave_fail.text = "Brave search down"

        with patch.object(requests.Session, 'post', return_value=mock_432):
            with patch.object(requests.Session, 'get', return_value=mock_brave_fail):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)

                    # GEMINI MUST NOT BE CALLED
                    self.assertEqual(mock_llm.call_count, 0)
                    self.assertFalse(res.get("gemini_called", True))
                    self.assertEqual(res.get("sources"), [])
                    self.assertEqual(res["reply"], "Live web search is temporarily unavailable. Please try again later.")
                    self.assertNotIn("432", res["reply"])
                    self.assertNotIn("Tavily", res["reply"])

    # -----------------------------------------------------------------
    # TEST H: RAPID DUPLICATE SUBMIT IDEMPOTENCY
    # -----------------------------------------------------------------
    def test_h_rapid_duplicate_submit(self):
        req_id = f"req-failover-rapid-{int(time.time() * 1000)}"
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "Quota exceeded"}})

        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu Govt Portal Official",
                        "url": "https://tn.gov.in/leader",
                        "description": "M. K. Stalin is the Chief Minister of Tamil Nadu.",
                        "page_age": "2026-01-15"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_432) as mock_post:
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp) as mock_get:
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister is M. K. Stalin [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success"
                    }

                    responses = []
                    for _ in range(5):
                        payload = {
                            "requestId": req_id,
                            "message": "who's the chief minister of Tamil Nadu ??",
                            "page": "chat"
                        }
                        resp = self.app.post('/api/chat', data=json.dumps(payload), content_type='application/json')
                        responses.append(resp.get_json())

                    # Should only execute search router pipeline ONCE
                    self.assertEqual(mock_post.call_count, 1)
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(mock_llm.call_count, 1)

    # -----------------------------------------------------------------
    # TEST I: CONCURRENT REQUESTS ISOLATION
    # -----------------------------------------------------------------
    def test_i_concurrent_search_requests(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "results": [
                {
                    "title": "TN Official",
                    "url": "https://tn.gov.in",
                    "content": "M. K. Stalin is Chief Minister.",
                    "score": 0.95
                }
            ]
        }

        def _make_req(idx):
            req_id = f"req-concurrent-failover-{idx}-{int(time.time() * 1000)}"
            with patch.object(requests.Session, 'post', return_value=mock_resp):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {"reply": f"Answer {idx} [1]", "provider": "gemini", "model": "gemini-2.5-flash", "status": "success"}
                    payload = {"requestId": req_id, "message": f"Query {idx}", "page": "chat"}
                    resp = self.app.post('/api/chat', data=json.dumps(payload), content_type='application/json')
                    return resp.status_code, resp.get_json()

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(_make_req, i) for i in range(5)]
            results = [f.result() for f in concurrent.futures.as_completed(futures)]

        self.assertEqual(len(results), 5)
        for code, body in results:
            self.assertEqual(code, 200)
            self.assertTrue(bool(body.get("response") or body.get("status") == "success" or body.get("reply")))

    # -----------------------------------------------------------------
    # TEST J: CURRENT INFORMATION GROUNDING & CITATION INTEGRITY
    # -----------------------------------------------------------------
    def test_j_current_information_grounding_and_citations(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "Quota exceeded"}})

        mock_brave_resp = MagicMock()
        mock_brave_resp.status_code = 200
        mock_brave_resp.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Election Commission Portal",
                        "url": "https://eci.gov.in/election-results-2026",
                        "description": "Official update: Assembly election concludes in Tamil Nadu.",
                        "page_age": "2026-02-01"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_432):
            with patch.object(requests.Session, 'get', return_value=mock_brave_resp):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The election concludes in Tamil Nadu [1].",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    res = self.engine.research_and_synthesize("latest update on election in Tamil Nadu", bypass_cache=True)

                    self.assertEqual(res["status"], "success")
                    self.assertIn("https://eci.gov.in/election-results-2026", res["reply"])
                    self.assertTrue(res["telemetry"]["grounding_pass"])
                    self.assertTrue(res["telemetry"]["citation_integrity_pass"])

    # -----------------------------------------------------------------
    # TEST K: HEALTH CHECK ACCURACY & METRICS TRACKING
    # -----------------------------------------------------------------
    def test_k_health_check_accuracy_and_metrics(self):
        # 1. Tavily Quota Exhausted + Alternate Search Working -> Overall Healthy with failover active
        mock_tavily_health = {
            "provider": "Tavily",
            "status": "DEGRADED",
            "health_state": "QUOTA_EXCEEDED",
            "last_error": "Plan usage limit reached"
        }
        mock_alt_health = {
            "provider": "Brave",
            "status": "HEALTHY",
            "available": True,
            "latency_ms": 45.0
        }

        with patch.object(self.tavily, 'health_check', return_value=mock_tavily_health):
            with patch.object(self.alt_search, 'health_check', return_value=mock_alt_health):
                health = self.router.health_check()
                self.assertEqual(health["status"], "HEALTHY")
                self.assertTrue(health["failover_available"])
                self.assertIn("failover active", health["detail"].lower())

        # 2. Tavily Quota Exhausted + No Alternate Search -> Overall DEGRADED
        with patch.object(self.tavily, 'health_check', return_value=mock_tavily_health):
            with patch.object(self.alt_search, 'health_check', return_value={"status": "UNCONFIGURED", "available": False}):
                self.router.alternate_search = None
                try:
                    health2 = self.router.health_check()
                    self.assertEqual(health2["status"], "DEGRADED")
                    self.assertFalse(health2["failover_available"])
                finally:
                    self.router.alternate_search = self.alt_search

        # 3. Check APIChecker diagnostic endpoint
        api_health = APIChecker.check_search_router()
        self.assertIn("status", api_health)
        self.assertIn("failover_available", api_health)

    # -----------------------------------------------------------------
    # TEST L: 20 UNCACHED SEARCH QUERIES BENCHMARK
    # -----------------------------------------------------------------
    def test_l_20_uncached_search_queries_acceptance(self):
        queries = [
            "who is the prime minister of India in 2026?",
            "latest updates on Artemis space mission",
            "who won the latest ICC World Test Championship?",
            "who is the president of France currently?",
            "current gold price in India today",
            "latest GDP growth rate of India 2026",
            "who is the CEO of Microsoft now?",
            "weather forecast for Chennai this week",
            "who is the governor of Reserve Bank of India?",
            "latest SpaceX Starship launch date",
            "who is the Chief Justice of India currently?",
            "current crude oil price per barrel today",
            "who won the Ballon d'Or recently?",
            "latest assembly election updates in India",
            "who is the chancellor of Germany now?",
            "current stock price of Google Alphabet",
            "latest electric vehicle subsidies in India 2026",
            "who is the chairman of ISRO currently?",
            "latest breakthrough in nuclear fusion 2026",
            "who is the mayor of London currently?"
        ]

        # First 10 queries: Tavily succeeds
        # Next 10 queries: Tavily 432 Quota -> Alternate Provider succeeds
        for idx, q in enumerate(queries):
            if idx < 10:
                mock_tavily_resp = MagicMock()
                mock_tavily_resp.status_code = 200
                mock_tavily_resp.json.return_value = {
                    "results": [
                        {
                            "title": f"Official Portal for {q[:20]}",
                            "url": f"https://source-{idx}.gov.in/info",
                            "content": f"Verified factual data for query {q}.",
                            "score": 0.95
                        }
                    ]
                }
                with patch.object(requests.Session, 'post', return_value=mock_tavily_resp):
                    with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                        mock_llm.return_value = {
                            "reply": f"Direct grounded answer for {q} [1].",
                            "provider": "gemini",
                            "model": "gemini-2.5-flash",
                            "status": "success",
                            "fallback_used": False
                        }
                        res = self.engine.research_and_synthesize(q, bypass_cache=True)
                        self.assertEqual(res["status"], "success")
                        self.assertFalse(res["from_cache"])
                        self.assertTrue(res["gemini_called"])
            else:
                mock_432 = MagicMock()
                mock_432.status_code = 432
                mock_432.text = json.dumps({"detail": {"error": "Quota limit exceeded"}})

                mock_alt_resp = MagicMock()
                mock_alt_resp.status_code = 200
                mock_alt_resp.json.return_value = {
                    "web": {
                        "results": [
                            {
                                "title": f"Alternate Verified Source for {q[:20]}",
                                "url": f"https://alt-source-{idx}.org/verified",
                                "description": f"Verified alternate evidence for query {q}.",
                                "page_age": "2026-02-10"
                            }
                        ]
                    }
                }
                with patch.object(requests.Session, 'post', return_value=mock_432):
                    with patch.object(requests.Session, 'get', return_value=mock_alt_resp):
                        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                            mock_llm.return_value = {
                                "reply": f"Grounded failover answer for {q} [1].",
                                "provider": "gemini",
                                "model": "gemini-2.5-flash",
                                "status": "success",
                                "fallback_used": False
                            }
                            res = self.engine.research_and_synthesize(q, bypass_cache=True)
                            self.assertEqual(res["status"], "success")
                            self.assertFalse(res["from_cache"])
                            self.assertTrue(res["gemini_called"])
                            self.assertIn(f"https://alt-source-{idx}.org/verified", res["reply"])


    # -----------------------------------------------------------------
    # TEST M: BROWSER ENDPOINT REAL /api/chat TAVILY 432 FAILOVER
    # -----------------------------------------------------------------
    def test_m_browser_endpoint_tavily_432_failover_success(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_alt = MagicMock()
        mock_alt.status_code = 200
        mock_alt.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Government of Tamil Nadu - Chief Minister",
                        "url": "https://tn.gov.in/chief_minister",
                        "description": "M. K. Stalin is the current Chief Minister of Tamil Nadu.",
                        "page_age": "2026-03-01"
                    }
                ]
            }
        }

        with patch.object(requests.Session, 'post', return_value=mock_432):
            with patch.object(requests.Session, 'get', return_value=mock_alt):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].\n\nSources:\n[1] Government of Tamil Nadu (https://tn.gov.in/chief_minister)",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success",
                        "fallback_used": False
                    }

                    resp = self.app.post('/api/chat', json={
                        "message": "who's the chief minister of Tamil Nadu ??",
                        "page": "chat",
                        "provider": "gemini",
                        "requestId": f"req-test-m-{int(time.time()*1000)}"
                    })

                    self.assertEqual(resp.status_code, 200)
                    data = json.loads(resp.data.decode('utf-8'))
                    reply = data.get("reply", "")
                    action = data.get("action", {})

                    # Verify intent classification and status
                    self.assertEqual(action.get("intent"), "current_information")
                    self.assertEqual(action.get("target"), "live_search")
                    self.assertEqual(data.get("status"), "success")

                    # Verify grounded answer is returned
                    self.assertIn("M. K. Stalin", reply)
                    self.assertIn("https://tn.gov.in/chief_minister", reply)

                    # Verify ZERO error leakage
                    self.assertNotIn("Tavily client error", reply)
                    self.assertNotIn("HTTP 432", reply)
                    self.assertNotIn("exceeds your plan", reply)
                    self.assertNotIn("usage limit", reply)

    # -----------------------------------------------------------------
    # TEST N: BROWSER ENDPOINT REAL /api/chat COMPLETE SEARCH FAILURE
    # -----------------------------------------------------------------
    def test_n_browser_endpoint_complete_search_failure(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_alt_fail = MagicMock()
        mock_alt_fail.status_code = 503
        mock_alt_fail.text = "Service Unavailable"

        with patch.object(requests.Session, 'post', return_value=mock_432):
            with patch.object(requests.Session, 'get', return_value=mock_alt_fail):
                resp = self.app.post('/api/chat', json={
                    "message": "who's the chief minister of Tamil Nadu ??",
                    "page": "chat",
                    "provider": "gemini",
                    "requestId": f"req-test-n-{int(time.time()*1000)}"
                })

                self.assertEqual(resp.status_code, 200)
                data = json.loads(resp.data.decode('utf-8'))
                reply = data.get("reply", "")
                action = data.get("action", {})

                # Verify intent classification and controlled error status
                self.assertEqual(action.get("intent"), "current_information")
                self.assertEqual(action.get("target"), "live_search")
                self.assertIn(data.get("status"), ["search_unavailable", "search_failed", "quota_exceeded", "uncertainty_disclosed"])

                self.assertIn("Live web search is temporarily unavailable", reply)
                self.assertNotIn("Tavily client error", reply)
                self.assertNotIn("HTTP 432", reply)
                self.assertNotIn("exceeds your plan", reply)
                self.assertNotIn("traceback", reply.lower())

    # -----------------------------------------------------------------
    # TEST O: BROWSER ENDPOINT /api/tavily/updates SANITIZATION & FAILOVER
    # -----------------------------------------------------------------
    def test_o_browser_endpoint_tavily_updates_sanitization(self):
        # Unauthenticated requests must be rejected (401) using a raw unpatched test_client
        raw_client = server.app.test_client()
        unauth_get = raw_client.get('/api/tavily/updates?query=test')
        self.assertEqual(unauth_get.status_code, 401)
        unauth_post = raw_client.post('/api/tavily/updates', json={'query': 'test'})
        self.assertEqual(unauth_post.status_code, 401)

        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_alt = MagicMock()
        mock_alt.status_code = 200
        mock_alt.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Tamil Nadu News Live",
                        "url": "https://news.example.com/tn-updates",
                        "description": "Latest updates and headlines from Tamil Nadu today.",
                        "page_age": "2026-03-01"
                    }
                ]
            }
        }

        from core.auth import decorators as auth_decorators
        auth_decorators.reset_auth_singletons(auth_decorators.Path(self.auth_dir))
        os.environ['NEXUS_TEST_DATA_DIR'] = self.temp_dir
        os.environ['NEXUS_TRUSTED_DEVICES_FILE'] = os.path.join(self.temp_dir, 'trusted_phones.json')
        from core.auth.companion_token import register_token
        tok = 'test_tavily_bearer_tok_123456'
        self.assertTrue(register_token(tok, owner='tavily_test_user', device_name='TestPhone'))
        hdr = {'Authorization': f'Bearer {tok}'}

        with patch.object(requests.Session, 'post', return_value=mock_432), \
             patch.object(requests.Session, 'get', return_value=mock_alt), \
             patch("core.providers.alternate_search_provider.assert_network_egress_allowed"), \
             patch("core.providers.duckduckgo_provider.assert_network_egress_allowed"):
            resp = self.app.get('/api/tavily/updates?query=who%27s%20the%20chief%20minister%20of%20Tamil%20Nadu%20%3F%3F', headers=hdr)
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.data.decode('utf-8'))
            self.assertTrue(data.get("success"))
            self.assertGreater(len(data.get("updates", [])), 0)

            resp_post = self.app.post('/api/tavily/updates', json={'query': 'Tamil Nadu updates'}, headers=hdr)
            self.assertEqual(resp_post.status_code, 200)
            data_post = json.loads(resp_post.data.decode('utf-8'))
            self.assertTrue(data_post.get("success"))

    # -----------------------------------------------------------------
    # TEST P: INTERNAL TYPEERROR DOES NOT CAUSE RETRY & PROCEEDS TO FAILOVER
    # -----------------------------------------------------------------
    def test_p_internal_typeerror_exact_once_failover(self):
        call_count_tavily = 0
        def buggy_search(*args, **kwargs):
            nonlocal call_count_tavily
            call_count_tavily += 1
            raise TypeError("Simulated internal provider type error")

        mock_alt = MagicMock()
        mock_alt.status_code = 200
        mock_alt.json.return_value = {
            "web": {
                "results": [
                    {
                        "title": "Brave Failover Result",
                        "url": "https://brave.com/result",
                        "description": "Recovered from primary failure."
                    }
                ]
            }
        }

        with patch.object(self.tavily, 'search', side_effect=buggy_search):
            with patch.object(requests.Session, 'get', return_value=mock_alt):
                res = self.router.search("test failover query", bypass_cache=True)
                self.assertEqual(call_count_tavily, 1, "Primary provider must be invoked exactly once")
                self.assertTrue(res.get("success"))
                self.assertTrue(res.get("fallback_triggered") or res.get("provider_failover"))


if __name__ == '__main__':
    unittest.main()
