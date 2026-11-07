import unittest
from unittest.mock import patch, MagicMock
import requests
import json
import time
import os
import sys
import threading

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

from core.routing.model_router import ModelRouter
from core.routing.health_manager import ProviderHealthManager
from core.providers.gemini_provider import GeminiProvider
from core.providers.groq_provider import GroqProvider
from core.providers import provider_manager
from core.research.fast_research_engine import FastResearchEngine


class TestModelRouterAcceptance(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp_dir = tempfile.mkdtemp()
        self.test_conv_file = os.path.join(self.temp_dir, 'conversations.json')
        with open(self.test_conv_file, 'w', encoding='utf-8') as f:
            f.write("{}")
        os.environ['NEXUS_TEST_MODE'] = '1'
        os.environ['NEXUS_CONVERSATIONS_FILE'] = self.test_conv_file

        self.router = ModelRouter()
        self.router.health_manager.reset_all()
        self.session_id = f"test_router_acceptance_{int(time.time() * 1000)}"
        data = sync_manager.load_conversations()
        data[self.session_id] = {"id": self.session_id, "updated_at": int(time.time() * 1000), "messages": []}
        sync_manager.save_conversations(data)
        with server._processed_requests_lock:
            server._processed_requests.clear()
        self.app = server.app.test_client()

    def tearDown(self):
        import shutil
        data = sync_manager.load_conversations()
        if self.session_id in data:
            del data[self.session_id]
            sync_manager.save_conversations(data)
        self.router.health_manager.reset_all()
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_1_primary_provider_success(self):
        """
        TEST 1 — PRIMARY PROVIDER SUCCESS
        Primary returns HTTP 200.
        Primary calls = 1, Fallback calls = 0, Final responses = 1, Duplicate responses = 0.
        """
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Primary response from Gemini."

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Fallback response from Groq."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            res = self.router.execute_with_fallback(
                prompt="Explain the architecture of the NEXUS AI system in comprehensive detail.",
                request_id="req-test-1"
            )
            
            self.assertEqual(mock_gemini.generate.call_count, 1)
            self.assertEqual(mock_groq.generate.call_count, 0)
            self.assertEqual(res["provider"], "gemini")
            self.assertFalse(res["fallback_used"])
            self.assertEqual(res["reply"], "Primary response from Gemini.")
            self.assertEqual(res["status"], "success")

    def test_2_primary_provider_timeout(self):
        """
        TEST 2 — PRIMARY PROVIDER TIMEOUT
        Primary provider times out -> bounded retry -> fallback provider selected exactly once.
        Fallback calls = 1, Final responses = 1, Duplicate responses = 0.
        """
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: Request timed out after 12.0s."

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Successful fallback response from Groq."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            res = self.router.execute_with_fallback(
                prompt="Explain the theory of general relativity and its equations.",
                request_id="req-test-2"
            )
            
            self.assertEqual(mock_gemini.generate.call_count, 1)
            self.assertEqual(mock_groq.generate.call_count, 1)
            self.assertEqual(res["provider"], "groq")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["reply"], "Successful fallback response from Groq.")
            self.assertEqual(res["status"], "success")

    def test_3_primary_http_5xx(self):
        """
        TEST 3 — PRIMARY HTTP 5XX
        Primary provider returns 500/502/503/504 -> bounded retry -> fallback selected.
        Exactly one final response.
        """
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: Transient error (HTTP 503): Service Unavailable"

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Groq recovered response."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            res = self.router.execute_with_fallback(
                prompt="Explain how neural networks learn with backpropagation.",
                request_id="req-test-3"
            )
            
            self.assertEqual(mock_gemini.generate.call_count, 1)
            self.assertEqual(mock_groq.generate.call_count, 1)
            self.assertEqual(res["provider"], "groq")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["reply"], "Groq recovered response.")
            self.assertEqual(res["status"], "success")

    def test_4_primary_non_retryable_error(self):
        """
        TEST 4 — PRIMARY NON-RETRYABLE ERROR
        Primary returns 400/401/403 -> retries = 0 -> immediately select fallback.
        Primary calls = 1, Fallback calls = 1, Final responses = 1.
        """
        gemini_provider = GeminiProvider(api_key="mock_invalid_gemini_key_12345")
        mock_res = MagicMock()
        mock_res.status_code = 401
        mock_res.text = "API_KEY_INVALID"

        with patch("core.providers.base.assert_network_egress_allowed"), \
             patch.object(requests.Session, 'post', return_value=mock_res) as mock_post:
            reply = gemini_provider.generate(prompt="Test non retryable")
            self.assertEqual(mock_post.call_count, 1)  # 0 retries on 401
            self.assertIn("401", reply)

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: Authentication / Request error (HTTP 401): API_KEY_INVALID"

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Groq authenticated response."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            res = self.router.execute_with_fallback(
                prompt="Explain the key differences between synchronous and asynchronous architectures.",
                request_id="req-test-4"
            )
            
            self.assertEqual(mock_gemini.generate.call_count, 1)
            self.assertEqual(mock_groq.generate.call_count, 1)
            self.assertEqual(res["provider"], "groq")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["reply"], "Groq authenticated response.")

    def test_5_primary_plus_fallback_failure(self):
        """
        TEST 5 — PRIMARY + FALLBACK FAILURE
        Both primary and fallback providers fail.
        No infinite loop, no circular failover, deterministic error response, exactly one response.
        """
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: 500 Internal Error"

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Groq API error: 500 Internal Error"

        mock_openrouter = MagicMock()
        mock_openrouter.is_available.return_value = True
        mock_openrouter.generate.return_value = "OpenRouter API error: 500 Internal Error"

        mock_ollama = MagicMock()
        mock_ollama.is_available.return_value = True
        mock_ollama.generate.return_value = "Ollama engine error: Connection refused"

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq), \
             patch.object(self.router.provider_manager, 'openrouter', mock_openrouter), \
             patch.object(self.router.provider_manager, 'ollama', mock_ollama):
            
            res = self.router.execute_with_fallback(
                prompt="Explain quantum entanglement thoroughly.",
                request_id="req-test-5"
            )
            
            # Verify each provider called at most once (no circular loop)
            self.assertEqual(mock_gemini.generate.call_count, 1)
            self.assertEqual(mock_groq.generate.call_count, 1)
            self.assertEqual(mock_openrouter.generate.call_count, 1)
            self.assertEqual(mock_ollama.generate.call_count, 1)
            self.assertEqual(res["provider"], "offline")
            self.assertEqual(res["status"], "error")
            self.assertIn("unavailable or in cooldown", res["reply"])

    def test_6_provider_recovery(self):
        """
        TEST 6 — PROVIDER RECOVERY
        Request A: Primary fails -> fallback used.
        Request B: Primary becomes healthy -> Request B returns to normal primary provider.
        """
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.side_effect = [
            "Google Gemini API error: 503 Service Unavailable",  # Request A fails
            "Recovered Gemini primary response."                 # Request B succeeds
        ]

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Fallback Groq response."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            # Request A
            res_a = self.router.execute_with_fallback(
                prompt="Explain the principles of thermodynamics in depth.",
                request_id="req-test-6a"
            )
            self.assertEqual(res_a["provider"], "groq")
            self.assertTrue(res_a["fallback_used"])

            # Primary becomes healthy (health status reset/probe)
            self.router.health_manager.reset_all()

            # Request B
            res_b = self.router.execute_with_fallback(
                prompt="Explain the principles of thermodynamics in depth.",
                request_id="req-test-6b"
            )
            self.assertEqual(res_b["provider"], "gemini")
            self.assertFalse(res_b["fallback_used"])
            self.assertEqual(res_b["reply"], "Recovered Gemini primary response.")

    def test_7_concurrent_requests(self):
        """
        TEST 7 — CONCURRENT REQUESTS
        Send 5 independent requests concurrently.
        Each request has its own request_id, provider selection, response, message IDs.
        0 cross-contamination, 0 duplicate IDs.
        """
        results = []
        lock = threading.Lock()

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.side_effect = lambda prompt, **kw: f"Response for {prompt}"

        def _send_req(idx):
            req_id = f"req-concurrent-{idx}-{int(time.time() * 1000)}"
            res = self.router.execute_with_fallback(
                prompt=f"Explain technical topic number {idx} in deep detail.",
                request_id=req_id
            )
            with lock:
                results.append((req_id, res))

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini):
            threads = [threading.Thread(target=_send_req, args=(i,)) for i in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(len(results), 5)
        req_ids = [r[0] for r in results]
        self.assertEqual(len(set(req_ids)), 5)  # 0 duplicate request IDs
        for req_id, res in results:
            self.assertEqual(res["request_id"], req_id)
            self.assertEqual(res["status"], "success")

    def test_8_failover_message_uniqueness(self):
        """
        TEST 8 — FAILOVER MESSAGE UNIQUENESS
        Primary fails -> fallback succeeds.
        UI/sync_manager contains exactly 1 user message, 1 final assistant message.
        (Internal failover does not generate extra assistant error messages).
        """
        req_id = f"req-failover-msg-{int(time.time() * 1000)}"
        user_msg = "Explain quantum computing principles."

        # User message added to session
        sync_manager.append_message(
            role="user",
            content=user_msg,
            request_id=req_id,
            session_id=self.session_id
        )

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: 500 Internal Error"

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Quantum computing utilizes qubits for computation."

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            
            res = self.router.execute_with_fallback(prompt=user_msg, request_id=req_id)
            # Only final reply added to session
            sync_manager.append_message(
                role="assistant",
                content=res["reply"],
                request_id=req_id,
                session_id=self.session_id
            )

        msgs = sync_manager.get_session_history(self.session_id)
        user_msgs = [m for m in msgs if m.get("role") == "user"]
        asst_msgs = [m for m in msgs if m.get("role") == "assistant"]

        self.assertEqual(len(user_msgs), 1)
        self.assertEqual(len(asst_msgs), 1)
        self.assertNotIn("500 Internal Error", asst_msgs[0]["content"])
        self.assertEqual(asst_msgs[0]["content"], "Quantum computing utilizes qubits for computation.")

    def test_9_search_plus_model_failure(self):
        """
        TEST 9 — SEARCH + MODEL FAILURE
        Tavily = successful, Gemini = unavailable.
        Router selects fallback (Groq). Final response remains grounded with sources.
        Exactly 1 assistant message.
        """
        engine = FastResearchEngine()
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 200
        mock_search_resp.json.return_value = {
            'success': True,
            'provider': 'tavily',
            'results': [
                {
                    'title': 'SpaceX Official',
                    'url': 'https://spacex.com/starship',
                    'content': 'Starship Flight 7 launched successfully in 2026.',
                    'score': 0.95
                }
            ]
        }

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: 503 Service Unavailable"

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Starship Flight 7 launched successfully in 2026. [1]"

        with patch.object(provider_manager, 'search_web', return_value=mock_search_resp.json()), \
             patch.object(provider_manager, 'gemini', mock_gemini), \
             patch.object(provider_manager, 'groq', mock_groq):
            
            res = engine.research_and_synthesize("When was Starship Flight 7 launched?", bypass_cache=True)
            
            self.assertEqual(res["status"], "success")
            self.assertTrue(res.get("fallback_used", True) or res.get("provider") == "groq")
            self.assertIn("Starship Flight 7", res["reply"])
            self.assertIn("[1]", res["reply"])
            self.assertIn("Sources:", res["reply"])

    def test_10_search_unavailable_plus_model_unavailable(self):
        """
        TEST 10 — SEARCH UNAVAILABLE + MODEL UNAVAILABLE
        Tavily = unavailable, Gemini = unavailable.
        Controlled failure, 0 hallucinated claims, 0 duplicate messages.
        """
        engine = FastResearchEngine()
        mock_search_resp = MagicMock()
        mock_search_resp.status_code = 503
        mock_search_resp.text = "Tavily Search Backend Down"

        with patch.object(requests.Session, 'post', return_value=mock_search_resp) as mock_post:
            with patch.object(self.router, 'execute_with_fallback') as mock_llm:
                res = engine.research_and_synthesize("Who is the prime minister of India today?", bypass_cache=True)
                
                # Verify Gemini was never called to fabricate facts
                self.assertEqual(mock_llm.call_count, 0)
                self.assertFalse(res.get("gemini_called", True))
                self.assertEqual(res["status"], "search_failed")
                self.assertIn("temporarily unavailable", res["reply"])


if __name__ == '__main__':
    unittest.main()
