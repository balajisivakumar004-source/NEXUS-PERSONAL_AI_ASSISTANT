"""
NEXUS Phase 5: NVIDIA NIM Client Verification and Secondary Provider Routing (Option 4A) (P5-T06)
================================================================================================

Comprehensive automated test suite verifying:
1. Scenario 1: Client initialization, default/custom model configuration, and credential masking
2. Scenario 2: Request payload construction, messages normalization, hyperparameters
3. Scenario 3: HTTP 200 response parsing, streaming on_chunk callback, latency profiling
4. Scenario 4: Malformed response, empty choices list, missing content handling
5. Scenario 5: HTTP status code error mapping (400, 401, 403, 404, 429, 500, 502, 503)
6. Scenario 6: Network connection errors and timeout handling
7. Scenario 7: Immediate circuit breaker tripping on 401/403/404/429 (<= 100ms skip)
8. Scenario 8: Option 4A routing priority in ModelRouter (Gemini primary, NVIDIA secondary)
9. Scenario 9: Seamless failover from Gemini to NVIDIA NIM in ModelRouter
10. Scenario 10: Graceful failover from NVIDIA to subsequent providers (Groq/OpenRouter/Ollama)
11. Scenario 11: Strict capability filtering for vision (never route vision to text-only NVIDIA)
12. Scenario 12: Dispatcher harmonization in APIProviderManager.generate_with_fallback
13. Scenario 13: Dispatcher harmonization in FastResearchEngine._run_synth
14. Scenario 14: Resource lifecycle and clean session teardown
15. Scenario 15: Network egress isolation (synthetic credentials, zero external calls)
16. Scenario 16: Continuous datastore protection harness (100% hash invariance)

Execution:
- Standard acceptance command: pytest tests/test_nvidia_nim_integration.py
- Standard-library runner: python -W error::ResourceWarning -m unittest tests/test_nvidia_nim_integration.py
"""

import os
import sys
import json
import time
import threading
import unittest
import unittest.mock
from pathlib import Path
from typing import Dict, Any, Optional, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Strict test-mode configuration: live providers strictly blocked by default
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_ALLOW_LIVE_PROVIDERS"] = "0"
os.environ["NVIDIA_API_KEY"] = "nvapi-synthetic-test-key-p5t06-deterministic"
os.environ["GEMINI_API_KEY"] = "AIzaSy-synthetic-test-key-p5t06-deterministic"

import requests
import requests.adapters
from urllib3.response import HTTPResponse
import io

from core.providers.nvidia_provider import NvidiaProvider
from core.providers.gemini_provider import GeminiProvider
from core.providers.manager import APIProviderManager
from core.routing.model_router import ModelRouter
from core.routing.health_manager import ProviderHealthManager
from core.routing.model_registry import ModelRegistry
from core.routing.task_classifier import TaskClassifier
from core.research.fast_research_engine import FastResearchEngine
from tests.datastore_guard import (
    capture_pre_test_baseline,
    verify_post_test_integrity,
    InterceptedProductionWriteGuard,
    PROTECTED_DATASTORES,
)


class MockNvidiaTransportAdapter(requests.adapters.BaseAdapter):
    """
    In-memory deterministic transport adapter for NvidiaProvider.
    Intercepts all outgoing requests and delivers configured HTTP responses
    without touching the network, resolving DNS, or binding external sockets.
    """

    def __init__(self):
        super().__init__()
        self.status_code = 200
        self.response_body = {
            "id": "chatcmpl-test-p5t06",
            "object": "chat.completion",
            "created": 1773000000,
            "model": "nvidia/nemotron-3-super-120b-a12b",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "This is a deterministic response from simulated NVIDIA NIM."
                    },
                    "finish_reason": "stop"
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 15, "total_tokens": 27}
        }
        self.raw_text_override = None
        self.raise_exception = None
        self.request_history = []
        self.delay_sec = 0.0

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        self.request_history.append({
            "method": request.method,
            "url": request.url,
            "headers": dict(request.headers),
            "body": request.body
        })

        if self.delay_sec > 0:
            time.sleep(self.delay_sec)

        if self.raise_exception:
            raise self.raise_exception

        content = self.raw_text_override if self.raw_text_override is not None else json.dumps(self.response_body)
        raw = io.BytesIO(content.encode("utf-8"))

        resp = HTTPResponse(
            body=raw,
            status=self.status_code,
            reason="OK" if self.status_code == 200 else "Error",
            preload_content=False
        )

        response = requests.Response()
        response.status_code = self.status_code
        response.raw = resp
        response.reason = resp.reason
        response.headers = requests.structures.CaseInsensitiveDict({
            "Content-Type": "application/json",
            "Content-Length": str(len(content))
        })
        response.request = request
        response.url = request.url
        return response

    def close(self):
        pass


class TestNvidiaNimIntegration(unittest.TestCase):
    """Formal test suite for NVIDIA NIM client verification & Option 4A routing."""

    @classmethod
    def setUpClass(cls):
        # 1. Capture production datastore baseline
        cls.baseline = capture_pre_test_baseline()

        # 2. Activate strict intercepted write guard
        cls.guard = InterceptedProductionWriteGuard()
        cls.guard.activate()

    @classmethod
    def tearDownClass(cls):
        # 1. Deactivate write guard
        if hasattr(cls, "guard"):
            cls.guard.deactivate()

        # 2. Verify bit-for-bit datastore integrity
        if hasattr(cls, "baseline"):
            verify_post_test_integrity(cls.baseline)

    def setUp(self):
        # Issue A: Intercept assert_network_egress_allowed within isolated test scope only
        # Production guard remains enabled; live network requests are strictly forbidden;
        # NEXUS_ALLOW_LIVE_PROVIDERS is NEVER set to 1.
        self.egress_patcher = unittest.mock.patch("core.providers.base.assert_network_egress_allowed")
        self.mock_egress = self.egress_patcher.start()

        self.adapter = MockNvidiaTransportAdapter()
        self.provider = NvidiaProvider(
            api_key="nvapi-synthetic-test-key-p5t06-deterministic",
            default_model="nvidia/nemotron-3-super-120b-a12b"
        )
        # Mount mock adapter onto provider's requests session (intercepts all http/https egress)
        session = self.provider._get_session()
        session.mount("https://", self.adapter)
        session.mount("http://", self.adapter)

    def tearDown(self):
        if hasattr(self, "egress_patcher"):
            self.egress_patcher.stop()
        if self.provider:
            self.provider.close()

    # --------------------------------------------------------------------------
    # Scenario 1: Initialization, Model Configuration, and Credential Masking
    # --------------------------------------------------------------------------
    def test_01_initialization_defaults_and_credential_masking(self):
        """Verifies default model, base URL, configured flag, and safe credential masking."""
        self.assertTrue(self.provider.is_available())
        self.assertEqual(self.provider.get_model(), "nvidia/nemotron-3-super-120b-a12b")
        self.assertEqual(self.provider.BASE_URL, "https://integrate.api.nvidia.com/v1")

        # Aligned with actual API contract: 'configured' rather than 'available'
        status = self.provider.get_status()
        self.assertTrue(status["configured"])
        self.assertEqual(status["provider"], "NVIDIA")
        self.assertEqual(status["model"], "nvidia/nemotron-3-super-120b-a12b")

        # Ensure raw API key is NEVER exposed in status output
        self.assertNotIn("nvapi-synthetic-test-key-p5t06-deterministic", status["masked_key"])
        self.assertTrue("..." in status["masked_key"] or "***" in status["masked_key"])

    def test_02_custom_model_and_env_overrides(self):
        """Verifies custom model and environment configuration overrides under existing API contract."""
        # Test supported constructor contract: (api_key, default_model)
        custom_prov = NvidiaProvider(
            api_key="nvapi-custom-key-1234567890",
            default_model="nvidia/nemotron-mini-4b-instruct"
        )
        self.assertEqual(custom_prov.get_model(), "nvidia/nemotron-mini-4b-instruct")
        custom_prov.close()

        # Test model override via environment variable
        with unittest.mock.patch.dict(os.environ, {"NVIDIA_MODEL": "nvidia/llama-3.1-nemotron-70b-instruct"}):
            env_prov = NvidiaProvider(api_key="nvapi-env-key-1234567890")
            self.assertEqual(env_prov.get_model(), "nvidia/llama-3.1-nemotron-70b-instruct")
            env_prov.close()

        # Test class-level base URL attribute
        self.assertEqual(NvidiaProvider.BASE_URL, "https://integrate.api.nvidia.com/v1")

    # --------------------------------------------------------------------------
    # Scenario 2: Request Payload Construction and Hyperparameters
    # --------------------------------------------------------------------------
    def test_03_request_formatting_and_payload_construction(self):
        """Verifies correct OpenAI-compatible chat completion payload structure."""
        reply = self.provider.generate(
            prompt="Hello from NEXUS",
            system_instruction="You are a helpful companion.",
            max_tokens=256,
            temperature=0.4
        )
        self.assertIn("deterministic response", reply)
        self.assertEqual(len(self.adapter.request_history), 1)

        req = self.adapter.request_history[0]
        self.assertEqual(req["method"], "POST")
        self.assertTrue(req["url"].endswith("/chat/completions"))
        self.assertEqual(req["headers"]["Authorization"], "Bearer nvapi-synthetic-test-key-p5t06-deterministic")

        body = json.loads(req["body"])
        self.assertEqual(body["model"], "nvidia/nemotron-3-super-120b-a12b")
        self.assertEqual(body["max_tokens"], 256)
        self.assertEqual(body["temperature"], 0.4)
        self.assertEqual(len(body["messages"]), 2)
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertEqual(body["messages"][0]["content"], "You are a helpful companion.")
        self.assertEqual(body["messages"][1]["role"], "user")
        self.assertEqual(body["messages"][1]["content"], "Hello from NEXUS")

    def test_04_multi_turn_messages_formatting(self):
        """Verifies multi-turn message history normalization and role mapping."""
        messages = [
            {"role": "user", "content": "What is 2+2?"},
            {"role": "assistant", "content": "4."},
            {"role": "user", "content": "Add 5 to that."}
        ]
        self.provider.generate(messages=messages)
        self.assertEqual(len(self.adapter.request_history), 1)

        body = json.loads(self.adapter.request_history[0]["body"])
        self.assertEqual(len(body["messages"]), 3)
        self.assertEqual(body["messages"][0]["content"], "What is 2+2?")
        self.assertEqual(body["messages"][1]["content"], "4.")
        self.assertEqual(body["messages"][2]["content"], "Add 5 to that.")

    # --------------------------------------------------------------------------
    # Scenario 3: HTTP 200 Response Parsing, Callbacks, and Profiling
    # --------------------------------------------------------------------------
    def test_05_successful_generation_streaming_and_profiling(self):
        """Verifies HTTP 200 content extraction, on_chunk callback, and latency profiling."""
        received_chunks = []
        def chunk_cb(c):
            received_chunks.append(c)

        res = self.provider.generate(prompt="Test chunking", on_chunk=chunk_cb)
        self.assertEqual(res, "This is a deterministic response from simulated NVIDIA NIM.")
        self.assertEqual(received_chunks, ["This is a deterministic response from simulated NVIDIA NIM."])

        # Verify profiling metadata aligned with actual NvidiaProvider attributes
        self.assertIsNotNone(self.provider.last_latency_ms)
        self.assertGreaterEqual(self.provider.last_latency_ms, 0)
        self.assertIsNotNone(self.provider.last_success_time)
        self.assertEqual(self.provider.last_used_model, "nvidia/nemotron-3-super-120b-a12b")

    # --------------------------------------------------------------------------
    # Scenario 4: Malformed Response and Missing Fields Handling
    # --------------------------------------------------------------------------
    def test_06_malformed_json_response(self):
        """Verifies graceful error handling for unparseable JSON payloads."""
        self.adapter.raw_text_override = "<html><head><title>502 Bad Gateway</title></head><body>502 Bad Gateway</body></html>"
        res = self.provider.generate(prompt="Test malformed JSON")
        self.assertTrue(res.startswith("NVIDIA API error: malformed JSON response"))
        self.assertIn("NVIDIA NIM malformed JSON:", self.provider.last_error)

    def test_07_empty_choices_list(self):
        """Verifies clean error return when choices list is empty."""
        self.adapter.response_body = {"id": "test", "choices": []}
        res = self.provider.generate(prompt="Test empty choices")
        self.assertEqual(res, "NVIDIA API error: empty choices list")
        self.assertEqual(self.provider.last_error, "NVIDIA NIM returned empty choices list.")

    def test_08_missing_or_empty_content(self):
        """Verifies clean error return when message content is missing or whitespace."""
        self.adapter.response_body = {
            "choices": [{"message": {"role": "assistant", "content": "   "}}]
        }
        res = self.provider.generate(prompt="Test empty content")
        self.assertEqual(res, "NVIDIA API error: empty content in response")
        self.assertEqual(self.provider.last_error, "NVIDIA NIM returned empty content.")

    def test_09_invalid_choice_structure(self):
        """Verifies clean error return when choices structure is non-dict."""
        self.adapter.response_body = {"choices": ["invalid_choice_string"]}
        res = self.provider.generate(prompt="Test invalid choices structure")
        self.assertEqual(res, "NVIDIA API error: invalid choice structure in response")
        self.assertEqual(self.provider.last_error, "NVIDIA NIM choice format invalid.")

    # --------------------------------------------------------------------------
    # Scenario 5: HTTP Status Code Error Mapping
    # --------------------------------------------------------------------------
    def test_10_http_status_code_mappings(self):
        """Verifies detailed error messages across standard HTTP error codes, asserting both status code and description."""
        status_expectations = [
            (400, "Invalid Request"),
            (401, "Unauthorized"),
            (403, "Forbidden"),
            (404, "Model Not Found"),
            (429, "Rate Limit / Quota Exceeded"),
            (500, "Internal Server Error"),
            (502, "Bad Gateway"),
            (503, "Service Unavailable"),
        ]

        for code, expected_desc in status_expectations:
            with self.subTest(status_code=code, expected_desc=expected_desc):
                self.adapter.status_code = code
                self.adapter.response_body = {"error": f"Error code {code}"}
                self.adapter.raw_text_override = None
                res = self.provider.generate(prompt=f"Test code {code}")

                # 1. Verify standard error prefix
                self.assertTrue(
                    res.startswith("NVIDIA API error:"),
                    f"Expected 'NVIDIA API error:' prefix for code {code}, got: {res}"
                )

                # 2. Verify exact HTTP status code is present in response
                self.assertIn(
                    f"HTTP {code}",
                    res,
                    f"Expected exact status code 'HTTP {code}' in response for code {code}"
                )

                # 3. Verify exact corresponding status description is present in response
                # Test MUST fail if status code is present but description is incorrect
                self.assertIn(
                    expected_desc,
                    res,
                    f"Expected status description '{expected_desc}' in response for code {code}"
                )

                # 4. Verify canonical combined format 'HTTP {code} - {expected_desc}'
                expected_combined = f"HTTP {code} - {expected_desc}"
                self.assertIn(
                    expected_combined,
                    res,
                    f"Expected canonical format '{expected_combined}' in response for code {code}"
                )

                # 5. Verify provider last_error records both exact status code and description
                self.assertIn(
                    f"HTTP {code}",
                    self.provider.last_error,
                    f"Expected 'HTTP {code}' in last_error for code {code}"
                )
                self.assertIn(
                    expected_desc,
                    self.provider.last_error,
                    f"Expected description '{expected_desc}' in last_error for code {code}"
                )

    # --------------------------------------------------------------------------
    # Scenario 6: Network Failures and Timeouts
    # --------------------------------------------------------------------------
    def test_11_request_timeout_handling(self):
        """Verifies clean error mapping on requests.exceptions.Timeout."""
        self.adapter.raise_exception = requests.exceptions.Timeout("Read timeout after 8.0s")
        res = self.provider.generate(prompt="Test timeout")
        self.assertTrue(res.startswith("NVIDIA API error: request timed out"))

    def test_12_connection_error_handling(self):
        """Verifies clean error mapping on requests.exceptions.ConnectionError."""
        self.adapter.raise_exception = requests.exceptions.ConnectionError("Connection refused by host")
        res = self.provider.generate(prompt="Test connection error")
        self.assertTrue(res.startswith("NVIDIA API error: connection failed:"))
        self.assertIn("NVIDIA NIM connection failed:", self.provider.last_error)

    # --------------------------------------------------------------------------
    # Scenario 7: Immediate Circuit Breaker Tripping on 401/403/404/429
    # --------------------------------------------------------------------------
    def test_13_circuit_breaker_immediate_trip_on_rate_limit(self):
        """Verifies that HTTP 429 trips circuit breaker to OPEN on the 1st occurrence in <= 100ms."""
        health = ProviderHealthManager()
        self.assertTrue(health.is_healthy("nvidia"))

        t_start = time.perf_counter()
        health.record_failure("nvidia", "Rate limit exceeded (429)", status_code=429)
        t_record = (time.perf_counter() - t_start) * 1000

        # Must record and trip in < 100ms (< 1ms expected)
        self.assertLess(t_record, 100.0)

        # Verification: circuit state must be OPEN immediately
        t_check_start = time.perf_counter()
        is_h = health.is_healthy("nvidia")
        t_check = (time.perf_counter() - t_check_start) * 1000

        self.assertFalse(is_h)
        self.assertLess(t_check, 100.0)

        # 1. Authoritative public health-manager API verification
        self.assertEqual(health.get_status("nvidia"), "CIRCUIT_OPEN")
        health_summary = health.get_all_health()["nvidia"]
        self.assertEqual(health_summary["circuit_state"], "OPEN")
        self.assertEqual(health_summary["status"], "CIRCUIT_OPEN")
        self.assertTrue(health_summary["rate_limited"])

        # 2. Direct internal state record verification (in-memory persistence confirmation)
        self.assertEqual(health._provider_health["nvidia"]["circuit_state"], "OPEN")
        self.assertTrue(health._provider_health["nvidia"]["rate_limited"])

    def test_14_circuit_breaker_immediate_trip_on_auth_errors(self):
        """Verifies that HTTP 401, 403, and 404 trip circuit breaker immediately without triggering rate_limited flag."""
        for code in (401, 403, 404):
            with self.subTest(code=code):
                health = ProviderHealthManager()
                self.assertTrue(health.is_healthy("nvidia"))
                health.record_failure("nvidia", f"Authentication error ({code})", status_code=code)
                self.assertFalse(health.is_healthy("nvidia"))

                # 1. Authoritative public health-manager API verification
                self.assertEqual(health.get_status("nvidia"), "CIRCUIT_OPEN")
                health_summary = health.get_all_health()["nvidia"]
                self.assertEqual(health_summary["circuit_state"], "OPEN")
                self.assertEqual(health_summary["status"], "CIRCUIT_OPEN")
                # Confirm HTTP 401, 403, 404 do NOT set rate_limited flag via public API
                self.assertFalse(health_summary["rate_limited"])

                # 2. Direct internal state record verification (in-memory persistence confirmation)
                self.assertEqual(health._provider_health["nvidia"]["circuit_state"], "OPEN")
                self.assertFalse(health._provider_health["nvidia"]["rate_limited"])

    # --------------------------------------------------------------------------
    # Scenario 8: Option 4A Routing Priority in ModelRouter (Issue C Alignment)
    # --------------------------------------------------------------------------
    def test_15_option_4a_gemini_primary_nvidia_secondary_ordering(self):
        """Verifies ModelRouter prioritizes Gemini as primary and NVIDIA as secondary for cloud AI tasks."""
        router = ModelRouter()
        # Mock provider manager availability
        router.provider_manager.gemini.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.nvidia.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.groq.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.openrouter.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.ollama.is_available = unittest.mock.MagicMock(return_value=True)

        cloud_tasks = [
            "GENERAL_CHAT",
            "CURRENT_INFORMATION",
            "RESEARCH",
            "CODING",
            "REASONING",
            "SUMMARIZATION",
            "TRANSLATION",
            "CREATIVE"
        ]

        for task in cloud_tasks:
            with self.subTest(task=task):
                candidates = router.select_best_provider_and_model(
                    task_type=task,
                    required_capabilities=["chat"]
                )
                self.assertGreater(len(candidates), 0)

                # Extract ordered list of unique providers to account for multiple model variants per provider
                unique_providers = []
                for c in candidates:
                    prov = c["provider"]
                    if prov not in unique_providers:
                        unique_providers.append(prov)

                # Option 4A verification:
                # 1. Gemini must be primary provider (#1 unique provider)
                self.assertEqual(unique_providers[0], "gemini", f"Expected Gemini as primary provider for {task}")
                # 2. NVIDIA NIM must be secondary fallback provider (#2 unique provider)
                self.assertEqual(unique_providers[1], "nvidia", f"Expected NVIDIA NIM as secondary provider for {task}")

    # --------------------------------------------------------------------------
    # Scenario 9: Seamless Failover from Gemini to NVIDIA NIM
    # --------------------------------------------------------------------------
    def test_16_seamless_failover_gemini_to_nvidia(self):
        """Verifies ModelRouter executes fallback to NVIDIA NIM when Gemini encounters an error."""
        router = ModelRouter()

        # Configure Gemini to fail with 429 rate limit
        router.provider_manager.gemini.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.gemini.generate = unittest.mock.MagicMock(
            return_value="Google Gemini API error: 429 Resource has been exhausted (e.g. check quota)."
        )

        # Configure NVIDIA NIM to succeed
        router.provider_manager.nvidia.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.nvidia.generate = unittest.mock.MagicMock(
            return_value="Successful fallback response generated by NVIDIA NIM Nemotron."
        )

        res = router.execute_with_fallback(prompt="Write a Python quicksort algorithm.")
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "nvidia")
        self.assertTrue(res["fallback_used"])
        self.assertIn("Successful fallback response generated by NVIDIA NIM", res["reply"])
        self.assertIn("gemini", res["tried_providers"])

    # --------------------------------------------------------------------------
    # Scenario 10: Graceful Failover from NVIDIA to Subsequent Providers
    # --------------------------------------------------------------------------
    def test_17_failover_nvidia_to_groq_or_ollama(self):
        """Verifies ModelRouter continues fallback to Groq/Ollama if both Gemini and NVIDIA fail."""
        router = ModelRouter()

        router.provider_manager.gemini.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.gemini.generate = unittest.mock.MagicMock(
            return_value="Google Gemini API error: 503 Service Unavailable"
        )

        router.provider_manager.nvidia.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.nvidia.generate = unittest.mock.MagicMock(
            return_value="NVIDIA API error: 429 Rate Limit Exceeded - quota exhausted or throttled"
        )

        router.provider_manager.groq.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.groq.generate = unittest.mock.MagicMock(
            return_value="Tertiary fallback response from Groq Llama 3."
        )

        res = router.execute_with_fallback(prompt="Summarize quantum computing.")
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "groq")
        self.assertTrue(res["fallback_used"])
        self.assertIn("Tertiary fallback response from Groq", res["reply"])
        self.assertIn("gemini", res["tried_providers"])
        self.assertIn("nvidia", res["tried_providers"])

    # --------------------------------------------------------------------------
    # Scenario 11: Strict Capability Filtering for Vision Requests
    # --------------------------------------------------------------------------
    def test_18_vision_capability_strict_exclusion(self):
        """Verifies text-only NVIDIA model is NEVER routed vision requests, even if explicitly requested."""
        router = ModelRouter()
        router.provider_manager.gemini.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.nvidia.is_available = unittest.mock.MagicMock(return_value=True)
        router.provider_manager.openrouter.is_available = unittest.mock.MagicMock(return_value=True)

        # 1. Automatic classification with vision capability
        candidates = router.select_best_provider_and_model(
            task_type="VISION",
            required_capabilities=["chat", "vision"]
        )
        candidate_providers = [c["provider"] for c in candidates]
        self.assertNotIn("nvidia", candidate_providers)
        self.assertIn("gemini", candidate_providers)

        # 2. Explicit provider='nvidia' with vision capability must reject NVIDIA
        explicit_candidates = router.select_best_provider_and_model(
            task_type="VISION",
            required_capabilities=["chat", "vision"],
            explicit_provider="nvidia"
        )
        explicit_providers = [c["provider"] for c in explicit_candidates]
        self.assertNotIn("nvidia", explicit_providers)
        self.assertIn("gemini", explicit_providers)

    # --------------------------------------------------------------------------
    # Scenario 12: Harmonization in APIProviderManager.generate_with_fallback
    # --------------------------------------------------------------------------
    def test_19_provider_manager_generate_with_fallback_harmony(self):
        """Verifies APIProviderManager tries Gemini first, then NVIDIA NIM."""
        pm = APIProviderManager()
        pm.gemini.is_available = unittest.mock.MagicMock(return_value=True)
        pm.gemini.generate = unittest.mock.MagicMock(return_value="Primary response from Gemini.")
        pm.nvidia.is_available = unittest.mock.MagicMock(return_value=True)
        pm.nvidia.generate = unittest.mock.MagicMock(return_value="Secondary response from NVIDIA.")

        # Case A: Gemini succeeds -> used as primary (fallback_used=False)
        res_a = pm.generate_with_fallback(prompt="Test prompt")
        self.assertEqual(res_a["provider"], "gemini")
        self.assertFalse(res_a["fallback_used"])
        pm.gemini.generate.assert_called_once()
        pm.nvidia.generate.assert_not_called()

        # Case B: Gemini fails -> falls back to NVIDIA (fallback_used=True)
        pm.gemini.generate.reset_mock()
        pm.nvidia.generate.reset_mock()
        pm.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 429 Quota Exceeded")

        res_b = pm.generate_with_fallback(prompt="Test prompt")
        self.assertEqual(res_b["provider"], "nvidia")
        self.assertTrue(res_b["fallback_used"])
        pm.gemini.generate.assert_called_once()
        pm.nvidia.generate.assert_called_once()
        pm.close()

    # --------------------------------------------------------------------------
    # Scenario 13: Harmonization in FastResearchEngine._run_synth (Option 4A)
    # --------------------------------------------------------------------------
    def test_20_fast_research_engine_synthesis_harmony(self):
        """
        Verifies FastResearchEngine._run_synth strictly follows Option 4A priority:
        1. Gemini (primary)
        2. NVIDIA NIM (secondary)
        3. Groq (third)
        4. OpenRouter (fourth)
        5. Ollama (fifth)
        6. Deterministic offline response (final fallback)
        """
        fre = FastResearchEngine()

        # Helper to set up clean mocks on fre.provider_manager
        def _reset_pm_mocks():
            for prov_name in ["gemini", "nvidia", "groq", "openrouter", "ollama"]:
                prov = getattr(fre.provider_manager, prov_name)
                prov.is_available = unittest.mock.MagicMock(return_value=True)
                prov.generate = unittest.mock.MagicMock(return_value=f"Success response from {prov_name}.")
                prov.get_model = unittest.mock.MagicMock(return_value=f"model-{prov_name}")

        # 1. Gemini success prevents unnecessary fallback calls
        with self.subTest("1_gemini_success_prevents_fallbacks"):
            _reset_pm_mocks()
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "gemini")
            self.assertFalse(res["fallback_used"])
            self.assertEqual(res["status"], "success")
            fre.provider_manager.gemini.generate.assert_called_once()
            fre.provider_manager.nvidia.generate.assert_not_called()
            fre.provider_manager.groq.generate.assert_not_called()
            fre.provider_manager.openrouter.generate.assert_not_called()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 2. Gemini failure followed by NVIDIA success
        with self.subTest("2_gemini_failure_nvidia_success"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(
                return_value="Google Gemini API error: 503 Service Unavailable"
            )
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "nvidia")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["status"], "success")
            fre.provider_manager.gemini.generate.assert_called_once()
            fre.provider_manager.nvidia.generate.assert_called_once()
            fre.provider_manager.groq.generate.assert_not_called()
            fre.provider_manager.openrouter.generate.assert_not_called()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 3. Gemini and NVIDIA failure followed by Groq success
        with self.subTest("3_gemini_nvidia_fail_groq_success"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(
                return_value="Google Gemini API error: 429 Quota Exceeded"
            )
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(
                return_value="NVIDIA API error: HTTP 429 - Rate Limit / Quota Exceeded"
            )
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "groq")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["status"], "success")
            fre.provider_manager.gemini.generate.assert_called_once()
            fre.provider_manager.nvidia.generate.assert_called_once()
            fre.provider_manager.groq.generate.assert_called_once()
            fre.provider_manager.openrouter.generate.assert_not_called()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 4. Groq failure followed by OpenRouter success
        with self.subTest("4_groq_fail_openrouter_success"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 500")
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(return_value="NVIDIA API error: HTTP 500")
            fre.provider_manager.groq.generate = unittest.mock.MagicMock(return_value="Groq API error: 429 rate limit")
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "openrouter")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["status"], "success")
            fre.provider_manager.openrouter.generate.assert_called_once()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 5. Groq and OpenRouter failure followed by Ollama success
        with self.subTest("5_openrouter_fail_ollama_success"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 500")
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(return_value="NVIDIA API error: HTTP 500")
            fre.provider_manager.groq.generate = unittest.mock.MagicMock(return_value="Groq API error: 500")
            fre.provider_manager.openrouter.generate = unittest.mock.MagicMock(return_value="OpenRouter API error: 502")
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "ollama")
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["status"], "success")
            fre.provider_manager.ollama.generate.assert_called_once()

        # 6. All eligible providers failing produces the existing offline response
        with self.subTest("6_all_providers_fail_produces_offline"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 500")
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(return_value="NVIDIA API error: HTTP 500")
            fre.provider_manager.groq.generate = unittest.mock.MagicMock(return_value="Groq API error: 500")
            fre.provider_manager.openrouter.generate = unittest.mock.MagicMock(return_value="OpenRouter API error: 500")
            fre.provider_manager.ollama.generate = unittest.mock.MagicMock(return_value="Ollama engine error: connection refused")
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "offline")
            self.assertTrue(res["fallback_used"])

        # 7. Unavailable providers are skipped safely
        with self.subTest("7_unavailable_providers_skipped"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.is_available = unittest.mock.MagicMock(return_value=False)
            fre.provider_manager.nvidia.is_available = unittest.mock.MagicMock(return_value=False)
            fre.provider_manager.groq.is_available = unittest.mock.MagicMock(return_value=False)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "openrouter")
            self.assertTrue(res["fallback_used"])
            fre.provider_manager.gemini.generate.assert_not_called()
            fre.provider_manager.nvidia.generate.assert_not_called()
            fre.provider_manager.groq.generate.assert_not_called()
            fre.provider_manager.openrouter.generate.assert_called_once()

        # 8. A healthy Ollama does not prevent eligible Groq and OpenRouter attempts
        with self.subTest("8_healthy_ollama_does_not_bypass_groq_or_openrouter"):
            _reset_pm_mocks()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 503")
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(return_value="NVIDIA API error: HTTP 503")
            fre.provider_manager.groq.is_available = unittest.mock.MagicMock(return_value=True)
            fre.provider_manager.ollama.is_available = unittest.mock.MagicMock(return_value=True)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "groq")
            fre.provider_manager.groq.generate.assert_called_once()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 9. Provider exceptions and timeouts do not terminate fallback chain prematurely
        with self.subTest("9_exceptions_and_timeouts_do_not_abort_chain"):
            _reset_pm_mocks()
            import requests.exceptions
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(
                side_effect=requests.exceptions.Timeout("Gemini timeout")
            )
            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(
                side_effect=RuntimeError("NVIDIA connection error")
            )
            fre.provider_manager.groq.generate = unittest.mock.MagicMock(
                side_effect=requests.exceptions.ConnectionError("Groq host unreachable")
            )
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys")
            self.assertEqual(res["provider"], "openrouter")
            self.assertTrue(res["fallback_used"])

        # 10. Streaming callbacks and synthesis output contracts remain intact
        with self.subTest("10_streaming_callbacks_and_contract_integrity"):
            _reset_pm_mocks()
            captured_chunks = []
            def _test_chunk_cb(chunk: str):
                captured_chunks.append(chunk)

            def _simulated_streaming_gemini(**kwargs):
                cb = kwargs.get("on_chunk")
                if cb:
                    cb("chunk1 ")
                    cb("chunk2")
                return "chunk1 chunk2"

            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(side_effect=_simulated_streaming_gemini)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys", on_chunk=_test_chunk_cb)
            self.assertEqual(res["provider"], "gemini")
            self.assertIn("provider", res)
            self.assertIn("model", res)
            self.assertIn("reply", res)
            self.assertIn("status", res)
            self.assertIn("fallback_used", res)
            self.assertEqual(captured_chunks, ["chunk1 ", "chunk2"])

        # 11. A callback arriving after outer timeout is strictly suppressed
        with self.subTest("11_callback_after_outer_timeout_suppressed"):
            _reset_pm_mocks()
            unblock_provider = threading.Event()
            provider_started = threading.Event()
            provider_finished = threading.Event()
            late_chunks = []

            def _slow_gemini_streaming(**kwargs):
                provider_started.set()
                cb = kwargs.get("on_chunk")
                unblock_provider.wait(timeout=2.0)
                if cb:
                    cb("late chunk after timeout")
                provider_finished.set()
                return "Late response"

            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(side_effect=_slow_gemini_streaming)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys", on_chunk=late_chunks.append, timeout=1.0)
            self.assertEqual(res["provider"], "offline")
            self.assertTrue(res["fallback_used"])

            # Verify worker actually started and reached the streaming hook
            self.assertTrue(provider_started.is_set(), "Worker provider never started")

            # Unblock slow worker provider; late chunk must be dropped by callback guard
            unblock_provider.set()
            provider_completed = provider_finished.wait(timeout=2.0)
            self.assertTrue(provider_completed, "Worker provider failed to complete callback attempt")
            self.assertEqual(late_chunks, [])

        # 12. In-flight provider still running cannot mutate caller-visible synthesis state
        with self.subTest("12_in_flight_provider_cannot_mutate_caller_state"):
            _reset_pm_mocks()
            unblock_nvidia = threading.Event()
            nvidia_started = threading.Event()
            nvidia_finished = threading.Event()
            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(return_value="Google Gemini API error: 500")

            def _slow_nvidia(**kwargs):
                nvidia_started.set()
                unblock_nvidia.wait(timeout=2.0)
                nvidia_finished.set()
                return "Late NVIDIA reply"

            fre.provider_manager.nvidia.generate = unittest.mock.MagicMock(side_effect=_slow_nvidia)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys", timeout=1.0)
            self.assertEqual(res["provider"], "offline")
            self.assertTrue(res["fallback_used"])

            # Verify background worker actually reached the provider
            self.assertTrue(nvidia_started.is_set(), "Worker nvidia provider never started")

            # Unblock background worker and wait for it to finish its attempt to commit
            unblock_nvidia.set()
            nvidia_completed = nvidia_finished.wait(timeout=2.0)
            self.assertTrue(nvidia_completed, "Worker nvidia provider failed to complete execution")

            # Caller snapshot returned at timeout must remain untouched
            self.assertEqual(res["provider"], "offline")
            self.assertTrue(res["fallback_used"])

        # 13. Worker does not start subsequent provider attempts after time budget/guard exhausted
        with self.subTest("13_worker_aborts_subsequent_providers_after_timeout"):
            _reset_pm_mocks()
            unblock_gemini = threading.Event()
            gemini_started = threading.Event()
            gemini_finished = threading.Event()

            def _hang_gemini(**kwargs):
                gemini_started.set()
                unblock_gemini.wait(timeout=2.0)
                gemini_finished.set()
                return "Google Gemini API error: 503"

            fre.provider_manager.gemini.generate = unittest.mock.MagicMock(side_effect=_hang_gemini)
            res = fre._run_synth(user_prompt="Topic", system_instruction="Sys", timeout=1.0)
            self.assertEqual(res["provider"], "offline")

            # Verify gemini worker actually started
            self.assertTrue(gemini_started.is_set(), "Worker gemini provider never started")

            # Unblock gemini; it fails, but active_guard is cleared, so remaining tiers must NOT be started
            unblock_gemini.set()
            gemini_completed = gemini_finished.wait(timeout=2.0)
            self.assertTrue(gemini_completed, "Worker gemini provider failed to finish")

            fre.provider_manager.nvidia.generate.assert_not_called()
            fre.provider_manager.groq.generate.assert_not_called()
            fre.provider_manager.openrouter.generate.assert_not_called()
            fre.provider_manager.ollama.generate.assert_not_called()

        # 14. Outer research synthesis invokes generate_deterministic_fallback on timeout/offline
        with self.subTest("14_outer_synthesis_invokes_deterministic_fallback_on_timeout"):
            _reset_pm_mocks()
            with unittest.mock.patch.object(fre, "_run_synth", return_value={"provider": "offline", "reply": "", "fallback_used": True}):
                with unittest.mock.patch.object(fre, "search_and_verify", return_value={
                    "success": True,
                    "sources": [{"url": "https://example.gov/record", "domain": "example.gov", "content": "Official government record."}],
                    "conflict_analysis": {"conflicts_exist": False, "conflict_notes": "None"},
                    "cache_status": "MISS",
                    "from_cache": False
                }):
                    out = fre.research_and_synthesize("Official inquiry")
                    self.assertEqual(out["provider"], "offline")
                    self.assertTrue(out["fallback_used"])
                    self.assertTrue(len(out["reply"]) > 0)
                    self.assertIn("Official Primary Record", out["reply"])

        # 15. Deterministic fallback result reaches existing response formatting path with citations
        with self.subTest("15_deterministic_fallback_reaches_formatting_and_citations"):
            _reset_pm_mocks()
            with unittest.mock.patch.object(fre, "_run_synth", return_value={"provider": "offline", "reply": "", "fallback_used": True}):
                with unittest.mock.patch.object(fre, "search_and_verify", return_value={
                    "success": True,
                    "sources": [{"url": "https://gov.us/data", "domain": "gov.us", "title": "Gov Data", "content": "Key stats"}],
                    "conflict_analysis": {"conflicts_exist": False, "conflict_notes": ""},
                    "cache_status": "MISS",
                    "from_cache": False
                }):
                    out = fre.research_and_synthesize("Query")
                    self.assertIn("Sources:", out["reply"])
                    self.assertIn("https://gov.us/data", out["reply"])
                    self.assertIn("latency_breakdown", out)
                    self.assertIn("telemetry", out)
                    self.assertEqual(out["status"], "success")

    # --------------------------------------------------------------------------
    # Scenario 14: Resource Lifecycle and Session Cleanup
    # --------------------------------------------------------------------------
    def test_21_resource_lifecycle_clean_teardown(self):
        """Verifies NvidiaProvider.close() cleanly shuts down requests session."""
        prov = NvidiaProvider(api_key="nvapi-test-teardown")
        sess = prov._get_session()
        self.assertIsNotNone(sess)

        # Verify close method exists and runs without error
        prov.close()
        self.assertIsNone(prov._session)

        # Idempotence: calling close again must not raise
        prov.close()
        self.assertIsNone(prov._session)


if __name__ == "__main__":
    unittest.main()
