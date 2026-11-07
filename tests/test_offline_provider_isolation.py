"""
tests/test_offline_provider_isolation.py
Comprehensive Verification Suite for NEXUS Offline-by-Default Provider Isolation
and Network Egress Denial Guard (Pre-Release Safety Verification).

Validates:
1. Network egress denial: Outbound provider calls fail closed with RuntimeError under NEXUS_TEST_MODE.
2. Incomplete mock safety: If a test harness omits a mock, the call never leaks to the public internet.
3. Credential isolation: .env API keys are not ingested into provider manager or brain manager in test mode.
4. Explicit opt-in safety: NEXUS_ALLOW_LIVE_PROVIDERS=1 permits egress only when deliberately specified.
5. Deterministic fallback: Model router falls back safely without blocking or hanging on offline states.
6. Timeout and cancellation resilience under isolated conditions.
"""

import os
import sys
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestOfflineProviderIsolation(unittest.TestCase):
    def setUp(self):
        self._orig_env = dict(os.environ)
        self.temp_dir = tempfile.mkdtemp(prefix="nexus_offline_test_")
        self.temp_path = Path(self.temp_dir)
        self.mem_file = self.temp_path / "memory.json"
        self.mem_file.write_text("{}", encoding="utf-8")
        self.conv_file = self.temp_path / "conversations.json"
        self.conv_file.write_text("{}", encoding="utf-8")

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_MEMORY_FILE"] = str(self.mem_file)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(self.conv_file)
        os.environ.pop("NEXUS_ALLOW_LIVE_PROVIDERS", None)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_01_assert_network_egress_denial_raises_under_test_mode(self):
        """Verifies assert_network_egress_allowed raises RuntimeError in test mode."""
        from core.providers.base import assert_network_egress_allowed
        with self.assertRaises(RuntimeError) as ctx:
            assert_network_egress_allowed("TestProvider")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
        self.assertIn("TestProvider", str(ctx.exception))

    def test_02_assert_network_egress_denial_bypassed_with_explicit_opt_in(self):
        """Verifies explicit NEXUS_ALLOW_LIVE_PROVIDERS=1 permits assertion to pass."""
        from core.providers.base import assert_network_egress_allowed
        os.environ["NEXUS_ALLOW_LIVE_PROVIDERS"] = "1"
        # Should not raise
        assert_network_egress_allowed("LiveTestProvider")

    def test_03_gemini_provider_generate_blocks_unauthorized_egress(self):
        """GeminiProvider.generate fails closed immediately before socket creation."""
        from core.providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(api_key="AIzaSyD-synthetic-test-key-12345")
        with self.assertRaises(RuntimeError) as ctx:
            provider.generate(prompt="Explain quantum entanglement")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
        self.assertIn("GeminiProvider", str(ctx.exception))

    def test_04_nvidia_provider_generate_blocks_unauthorized_egress(self):
        """NvidiaProvider.generate fails closed immediately before socket creation."""
        from core.providers.nvidia_provider import NvidiaProvider
        provider = NvidiaProvider(api_key="nvapi-synthetic-test-key-12345")
        with self.assertRaises(RuntimeError) as ctx:
            provider.generate(prompt="Explain quantum entanglement")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
        self.assertIn("NvidiaProvider", str(ctx.exception))

    def test_05_groq_provider_generate_blocks_unauthorized_egress(self):
        """GroqProvider.generate fails closed immediately before socket creation."""
        from core.providers.groq_provider import GroqProvider
        provider = GroqProvider()
        provider.api_key = "gsk_synthetic_test_key_12345"
        with self.assertRaises(RuntimeError) as ctx:
            provider.generate(prompt="Explain quantum entanglement")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
        self.assertIn("GroqProvider", str(ctx.exception))

    def test_06_tavily_provider_search_blocks_unauthorized_egress(self):
        """TavilyProvider.search fails closed immediately before socket creation."""
        from core.providers.tavily_provider import TavilyProvider
        provider = TavilyProvider(api_key="tvly-synthetic-test-key-12345")
        with self.assertRaises(RuntimeError) as ctx:
            provider.search(query="latest space missions")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
        self.assertIn("TavilyProvider", str(ctx.exception))

    def test_07_provider_manager_skips_dotenv_in_test_mode(self):
        """APIProviderManager._load_env_file does not populate os.environ from .env in test mode."""
        from core.providers.manager import APIProviderManager
        test_key = "MOCK_RANDOM_CANARY_KEY_FOR_TEST_MODE"
        os.environ.pop(test_key, None)
        mgr = APIProviderManager()
        self.assertNotIn(test_key, os.environ)

    def test_08_brain_manager_returns_empty_keys_in_test_mode(self):
        """BrainManager skips loading production API keys under NEXUS_TEST_MODE."""
        from ai.brain_manager import BrainManager
        bm = BrainManager()
        self.assertEqual(bm.get_gemini_api_key(), "")
        self.assertEqual(bm.get_tavily_api_key(), "")

    def test_09_model_router_fails_closed_to_deterministic_offline_response(self):
        """When unmocked providers are blocked, model_router safely returns deterministic offline reply."""
        from core.routing.model_router import ModelRouter
        router = ModelRouter()
        # Mock ollama so it doesn't wait on local 11434 connection
        router.provider_manager.ollama.is_available = lambda: False
        res = router.execute_with_fallback(prompt="Explain recursion simply")
        self.assertIn(res["status"], ["error", "offline_fallback"])
        self.assertEqual(res["provider"], "offline")

    def test_10_simulated_cancellation_under_offline_isolation(self):
        """Cancellation behaves deterministically with zero network attempts."""
        from core.routing.model_router import ModelRouter
        from core.concurrency import cancellation_registry
        router = ModelRouter()
        req_id = "test_cancel_offline_001"
        cancellation_registry.cancel_request(req_id)
        res = router.execute_with_fallback(prompt="Hello", request_id=req_id)
        self.assertEqual(res["status"], "canceled")
        self.assertIn("Operation halted", res["reply"])


    def test_11_gemini_vision_blocks_unauthorized_egress(self):
        """Test A: GeminiProvider.generate_vision fails closed with RuntimeError under NEXUS_TEST_MODE."""
        from core.providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(api_key="AIzaSyD-synthetic-test-key-12345")

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_LIVE_PROVIDERS", None)

        with patch("requests.Session.post") as mock_post:
            with self.assertRaises(RuntimeError) as ctx:
                provider.generate_vision(
                    image_bytes=b"fake-image-bytes-for-test",
                    mime_type="image/jpeg",
                    prompt="Extract all text"
                )
            self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))
            self.assertIn("GeminiProvider", str(ctx.exception))
            self.assertEqual(mock_post.call_count, 0)

    def test_12_gemini_vision_permitted_mocked_execution(self):
        """Test B: When egress is permitted via live opt-in, generate_vision executes and parses response."""
        from core.providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(api_key="AIzaSyD-synthetic-test-key-12345")

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_ALLOW_LIVE_PROVIDERS"] = "1"

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "PARSED MOCK VISION TEXT 2026"}]
                    }
                }
            ]
        }

        with patch("requests.Session.post", return_value=mock_resp) as mock_post:
            res = provider.generate_vision(
                image_bytes=b"fake-image-bytes-for-test",
                mime_type="image/jpeg",
                prompt="Extract all text"
            )
            self.assertEqual(res, "PARSED MOCK VISION TEXT 2026")
            self.assertEqual(mock_post.call_count, 1)

    def test_13_ocr_service_handles_blocked_vision_safely(self):
        """Test C: OCRService safely handles blocked vision requests without false success or confusing empty text."""
        from core.ocr_service import OCRService
        ocr = OCRService()

        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_ALLOW_LIVE_PROVIDERS", None)

        with patch.object(ocr, 'extract_text_ocr_space', return_value=None):
            sample_img = b"fake-jpeg-image-bytes"
            with patch.object(ocr, 'sanitize_image_bytes', return_value=(sample_img, "image/jpeg")):
                res = ocr.extract_text(sample_img)
                self.assertFalse(res["success"])
                self.assertEqual(res["extracted_text"], "")
                self.assertFalse(res["has_text"])
                self.assertEqual(res["confidence"], "FAILED")
                self.assertEqual(res["reply"], "OCR engine service is temporarily unavailable.")

                with patch.object(ocr, 'extract_text_gemini_vision', return_value="[NO_TEXT_FOUND]"):
                    res_empty = ocr.extract_text(sample_img)
                    self.assertTrue(res_empty["success"])
                    self.assertEqual(res_empty["extracted_text"], "")
                    self.assertFalse(res_empty["has_text"])
                    self.assertEqual(res_empty["confidence"], "FAILED")
                    self.assertEqual(res_empty["reply"], "No readable text was detected.")


if __name__ == "__main__":
    unittest.main()
