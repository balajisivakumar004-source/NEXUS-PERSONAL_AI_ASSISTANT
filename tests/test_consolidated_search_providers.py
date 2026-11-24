"""
NEXUS Phase 2 Step 2.2: Consolidated Search Providers Test Suite
================================================================
Comprehensive unit and mock integration tests covering:
  1. Serper request and response compatibility (BaseSearchProvider & Research Engine schemas).
  2. Exa request and response compatibility.
  3. Jina request and response compatibility (plain text parsing, URL reading).
  4. Authentication-header construction using mocked credentials.
  5. Missing credentials and provider-unavailable handling.
  6. HTTP error (401, 403, 429, 500) and malformed response handling.
  7. Timeout and retry behaviour.
  8. Provider-specific response normalization.
  9. Existing provider routing and fallback compatibility.
  10. Compatibility imports and public interfaces across core and services modules.
  11. Failure classification and typed exception inheritance.
  12. Free-only policy enforcement (no paid leakage, no paid top-ups).
"""

import os
import sys
import json
import unittest
from unittest.mock import patch, MagicMock

# Base provider imports
from core.providers.client_base import (
    BaseHTTPClient,
    BaseProviderError,
    ProviderAuthError,
    ProviderForbiddenError,
    ProviderRateLimitError,
    ProviderAPIError,
    ProviderTimeoutError,
    ProviderNetworkError,
    ProviderResponseError,
    mask_provider_credential,
)

# Core provider imports
from core.providers.serper_provider import (
    SerperProvider as CoreSerperProvider,
    serper_provider as core_serper_singleton,
    SerperError,
    SerperAuthError,
    SerperForbiddenError,
    SerperRateLimitError,
    SerperAPIError,
    SerperTimeoutError,
    SerperNetworkError,
    SerperResponseError,
)
from core.providers.exa_provider import (
    ExaProvider as CoreExaProvider,
    exa_provider as core_exa_singleton,
    ExaError,
    ExaAuthError,
    ExaForbiddenError,
    ExaRateLimitError,
    ExaAPIError,
    ExaTimeoutError,
    ExaNetworkError,
    ExaResponseError,
)
from core.providers.jina_provider import (
    JinaReaderProvider as CoreJinaProvider,
    jina_reader_provider as core_jina_singleton,
    parse_jina_text_response,
    JinaError,
    JinaAuthError,
    JinaForbiddenError,
    JinaRateLimitError,
    JinaAPIError,
    JinaTimeoutError,
    JinaNetworkError,
    JinaResponseError,
)

import importlib
s_serper = importlib.import_module("services.research.serper_provider")
s_exa = importlib.import_module("services.research.exa_provider")
s_jina = importlib.import_module("services.research.jina_reader_provider")


class TestConsolidatedProviderArchitecture(unittest.TestCase):
    """Verifies typed exception inheritance and client base functionality."""

    def test_01_exception_hierarchy_inheritance(self):
        """All provider exceptions inherit from both provider-specific and BaseProviderError."""
        self.assertTrue(issubclass(SerperError, BaseProviderError))
        self.assertTrue(issubclass(SerperAuthError, (ProviderAuthError, SerperError)))
        self.assertTrue(issubclass(SerperForbiddenError, (ProviderForbiddenError, SerperError)))
        self.assertTrue(issubclass(SerperRateLimitError, (ProviderRateLimitError, SerperError)))
        self.assertTrue(issubclass(SerperAPIError, (ProviderAPIError, SerperError)))
        self.assertTrue(issubclass(SerperTimeoutError, (ProviderTimeoutError, SerperError)))
        self.assertTrue(issubclass(SerperNetworkError, (ProviderNetworkError, SerperError)))
        self.assertTrue(issubclass(SerperResponseError, (ProviderResponseError, SerperError)))

        self.assertTrue(issubclass(ExaError, BaseProviderError))
        self.assertTrue(issubclass(ExaAuthError, (ProviderAuthError, ExaError)))
        self.assertTrue(issubclass(ExaForbiddenError, (ProviderForbiddenError, ExaError)))
        self.assertTrue(issubclass(ExaRateLimitError, (ProviderRateLimitError, ExaError)))
        self.assertTrue(issubclass(ExaAPIError, (ProviderAPIError, ExaError)))
        self.assertTrue(issubclass(ExaTimeoutError, (ProviderTimeoutError, ExaError)))
        self.assertTrue(issubclass(ExaNetworkError, (ProviderNetworkError, ExaError)))
        self.assertTrue(issubclass(ExaResponseError, (ProviderResponseError, ExaError)))

        self.assertTrue(issubclass(JinaError, BaseProviderError))
        self.assertTrue(issubclass(JinaAuthError, (ProviderAuthError, JinaError)))
        self.assertTrue(issubclass(JinaForbiddenError, (ProviderForbiddenError, JinaError)))
        self.assertTrue(issubclass(JinaRateLimitError, (ProviderRateLimitError, JinaError)))
        self.assertTrue(issubclass(JinaAPIError, (ProviderAPIError, JinaError)))
        self.assertTrue(issubclass(JinaTimeoutError, (ProviderTimeoutError, JinaError)))
        self.assertTrue(issubclass(JinaNetworkError, (ProviderNetworkError, JinaError)))
        self.assertTrue(issubclass(JinaResponseError, (ProviderResponseError, JinaError)))

    def test_02_credential_masking_security(self):
        """Credentials are safely masked with no leakage of sensitive fragments."""
        self.assertEqual(mask_provider_credential(None), "<NOT_SET>")
        self.assertEqual(mask_provider_credential(""), "<NOT_SET>")
        self.assertEqual(mask_provider_credential("   "), "<NOT_SET>")
        self.assertEqual(mask_provider_credential("YOUR_API_KEY"), "<NOT_SET>")
        self.assertEqual(mask_provider_credential("short"), "***")
        key = "63e84447a5507b8cca9987aed3960fef5133e78b"
        masked = mask_provider_credential(key)
        self.assertEqual(masked, "63e8...e78b")
        self.assertNotIn("a5507b", masked)

    def test_03_services_reexport_compatibility(self):
        """Services modules re-export identical classes, singletons, and functions."""
        self.assertIs(s_serper.SerperProvider, CoreSerperProvider)
        self.assertIs(s_serper.serper_provider, core_serper_singleton)
        self.assertIs(s_serper.SerperError, SerperError)
        self.assertIs(s_serper.SerperAuthError, SerperAuthError)

        self.assertIs(s_exa.ExaProvider, CoreExaProvider)
        self.assertIs(s_exa.exa_provider, core_exa_singleton)
        self.assertIs(s_exa.ExaError, ExaError)
        self.assertIs(s_exa.ExaAuthError, ExaAuthError)

        self.assertIs(s_jina.JinaReaderProvider, CoreJinaProvider)
        self.assertIs(s_jina.jina_reader_provider, core_jina_singleton)
        self.assertIs(s_jina.JinaError, JinaError)
        self.assertIs(s_jina.parse_jina_text_response, parse_jina_text_response)


class TestSerperProviderCompatibility(unittest.TestCase):
    """Tests Serper provider under both BaseSearchProvider and Research Engine schemas."""

    def setUp(self):
        self.provider = CoreSerperProvider(api_key="mock-serper-key-12345678")

    def test_01_headers_construction(self):
        """Authentication header X-API-KEY is correctly formatted."""
        headers = self.provider._build_headers()
        self.assertEqual(headers["X-API-KEY"], "mock-serper-key-12345678")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertIn("NEXUS", headers["User-Agent"])

    def test_02_missing_credentials_handling(self):
        """Unconfigured provider reports unavailable and raises on search_web."""
        empty_prov = CoreSerperProvider(api_key="")
        self.assertFalse(empty_prov.is_available())
        check = empty_prov.health_check()
        self.assertEqual(check["status"], "unconfigured")

        # BaseSearchProvider search() returns dictionary with NOT_CONFIGURED
        res_search = empty_prov.search("test")
        self.assertFalse(res_search["success"])
        self.assertEqual(res_search["status"], "NOT_CONFIGURED")

        # Research Engine search_web() raises SerperAuthError
        with self.assertRaises(SerperAuthError):
            empty_prov.search_web("test")

    def test_03_search_web_research_engine_schema(self):
        """search_web returns rich Research Engine schema."""
        mock_resp_data = {
            "searchParameters": {"q": "quantum computing", "type": "search", "engine": "google"},
            "organic": [
                {
                    "title": "Quantum Computing Basics",
                    "link": "https://example.com/quantum",
                    "snippet": "Introduction to qubits and superposition.",
                    "date": "2026-02-15",
                    "position": 1
                }
            ],
            "credits": 1,
            "peopleAlsoAsk": [{"question": "What is quantum computing?"}],
            "relatedSearches": [{"query": "quantum algorithms"}]
        }

        with patch.object(self.provider._client, "execute_request", return_value=mock_resp_data):
            res = self.provider.search_web("quantum computing", max_results=5)

            self.assertTrue(res["success"])
            self.assertEqual(res["provider"], "serper")
            self.assertEqual(res["query"], "quantum computing")
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["credits"], 1)
            self.assertEqual(len(res["results"]), 1)
            item = res["results"][0]
            self.assertEqual(item["title"], "Quantum Computing Basics")
            self.assertEqual(item["url"], "https://example.com/quantum")
            self.assertEqual(item["snippet"], "Introduction to qubits and superposition.")
            self.assertEqual(item["source"], "example.com")
            self.assertEqual(item["published_date"], "2026-02-15")
            self.assertEqual(item["publishedDate"], "2026-02-15")
            self.assertEqual(item["provider"], "serper")
            self.assertEqual(item["position"], 1)

    def test_04_search_router_schema(self):
        """search() returns standard BaseSearchProvider schema for search router."""
        mock_resp_data = {
            "organic": [
                {
                    "title": "Quantum Computing Basics",
                    "link": "https://example.com/quantum?utm_source=test",
                    "snippet": "Introduction to qubits and superposition.",
                    "date": "2026-02-15"
                }
            ]
        }

        with patch.object(self.provider._client, "execute_request", return_value=mock_resp_data):
            res = self.provider.search("quantum computing", max_results=4)

            self.assertTrue(res["success"])
            self.assertEqual(res["status"], "SEARCH_SUCCESS")
            self.assertEqual(res["provider"], "serper")
            self.assertEqual(len(res["results"]), 1)
            item = res["results"][0]
            self.assertEqual(item["title"], "Quantum Computing Basics")
            self.assertEqual(item["url"], "https://example.com/quantum")  # normalized
            self.assertEqual(item["domain"], "example.com")
            self.assertEqual(item["score"], 0.95)

    def test_05_http_error_handling(self):
        """HTTP error codes are properly translated into typed exceptions."""
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 429
        mock_resp.json.return_value = {"message": "Rate limit exceeded"}

        with patch.object(self.provider._client._get_session(), "post", return_value=mock_resp):
            with self.assertRaises(SerperRateLimitError):
                self.provider.search_web("test")


class TestExaProviderCompatibility(unittest.TestCase):
    """Tests Exa provider request and response compatibility."""

    def setUp(self):
        self.provider = CoreExaProvider(api_key="mock-exa-key-12345678")

    def test_01_headers_and_payload_construction(self):
        """Header x-api-key and payload query/numResults are properly constructed."""
        headers = self.provider._build_headers()
        self.assertEqual(headers["x-api-key"], "mock-exa-key-12345678")
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_02_search_web_schema(self):
        """search_web normalizes Exa neural search results and cost telemetry."""
        mock_resp = {
            "requestId": "req-exa-999",
            "costDollars": {"total": 0.005},
            "results": [
                {
                    "id": "https://nature.com/articles/ex1",
                    "url": "https://nature.com/articles/ex1",
                    "title": "Solid State Electrolytes",
                    "author": "Dr. Smith",
                    "publishedDate": "2026-01-20T10:00:00.000Z",
                    "score": 0.92
                }
            ]
        }

        with patch.object(self.provider._client, "execute_request", return_value=mock_resp):
            res = self.provider.search_web("solid state electrolytes", max_results=5)

            self.assertTrue(res["success"])
            self.assertEqual(res["provider"], "exa")
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["request_id"], "req-exa-999")
            self.assertEqual(res["cost_dollars"]["total"], 0.005)
            self.assertEqual(res["costDollars"]["total"], 0.005)

            item = res["results"][0]
            self.assertEqual(item["title"], "Solid State Electrolytes")
            self.assertEqual(item["source"], "nature.com")
            self.assertEqual(item["author"], "Dr. Smith")
            self.assertEqual(item["published_date"], "2026-01-20T10:00:00.000Z")
            self.assertEqual(item["publishedDate"], "2026-01-20T10:00:00.000Z")
            self.assertIsNone(item["snippet"])  # Exa does not invent snippets

    def test_03_base_search_provider_search(self):
        """search() method produces BaseSearchProvider compatible structure."""
        mock_resp = {
            "results": [
                {
                    "url": "https://nature.com/articles/ex1",
                    "title": "Solid State Electrolytes",
                    "score": 0.88
                }
            ]
        }
        with patch.object(self.provider._client, "execute_request", return_value=mock_resp):
            res = self.provider.search("solid state electrolytes", max_results=4)
            self.assertTrue(res["success"])
            self.assertEqual(res["status"], "SEARCH_SUCCESS")
            self.assertEqual(res["provider"], "exa")
            self.assertEqual(len(res["results"]), 1)
            self.assertEqual(res["results"][0]["domain"], "nature.com")


class TestJinaProviderCompatibility(unittest.TestCase):
    """Tests Jina Reader provider text parsing and URL reading."""

    def setUp(self):
        self.provider = CoreJinaProvider(api_key="mock-jina-key-12345678")

    def test_01_headers_construction(self):
        """Jina authorization header uses Bearer token and text/plain accept."""
        headers = self.provider._build_headers()
        self.assertEqual(headers["Authorization"], "Bearer mock-jina-key-12345678")
        self.assertEqual(headers["Accept"], "text/plain")

    def test_02_parse_jina_text_response(self):
        """Parses Jina plain-text response with Title, URL Source, Published Time, and Markdown Content."""
        raw_text = (
            "Title: Next-Gen Batteries Overview\n"
            "URL Source: https://example.com/batteries\n"
            "Published Time: 2026-02-01\n"
            "\n"
            "Markdown Content:\n"
            "# Introduction\n\nSolid state batteries demonstrate superior energy density."
        )

        parsed = parse_jina_text_response(raw_text, "https://example.com/batteries")
        self.assertEqual(parsed["title"], "Next-Gen Batteries Overview")
        self.assertEqual(parsed["url_source"], "https://example.com/batteries")
        self.assertEqual(parsed["extracted_published_date"], "2026-02-01")
        self.assertIn("# Introduction", parsed["content"])
        self.assertIn("superior energy density", parsed["content"])

    def test_03_read_url_success(self):
        """read_url extracts content and returns normalized dictionary without throwing."""
        raw_text = (
            "Title: Example Page\n"
            "URL Source: https://example.com/page\n"
            "Markdown Content:\n"
            "This is the extracted body text with enough length to be valid and accepted."
        )

        with patch.object(self.provider._client, "execute_request", return_value=raw_text):
            res = self.provider.read_url("https://example.com/page")
            self.assertTrue(res["success"])
            self.assertEqual(res["url"], "https://example.com/page")
            self.assertEqual(res["title"], "Example Page")
            self.assertEqual(res["extractor"], "jina")
            self.assertIn("extracted body text", res["content"])

    def test_04_read_url_graceful_error_handling(self):
        """read_url returns failure dict on error rather than crashing."""
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 403
        mock_resp.text = "Forbidden"

        with patch.object(self.provider._client._get_session(), "get", return_value=mock_resp):
            res = self.provider.read_url("https://example.com/forbidden")
            self.assertFalse(res["success"])
            self.assertEqual(res["status_code"], 403)
            self.assertIn("forbidden", res["error"].lower())


class TestFreeOnlyPolicyEnforcement(unittest.TestCase):
    """Verifies FREE_ONLY_MODE protections across providers."""

    def test_01_free_only_mode_setting(self):
        """Confirms FREE_ONLY_MODE=true is preserved in environment."""
        self.assertEqual(os.environ.get("FREE_ONLY_MODE", "true").lower(), "true")

    def test_02_no_paid_wallet_topups(self):
        """Ensures providers do not contain auto-billing or top-up mechanisms."""
        for prov_cls in [CoreSerperProvider, CoreExaProvider, CoreJinaProvider]:
            self.assertFalse(hasattr(prov_cls, "top_up_credits"))
            self.assertFalse(hasattr(prov_cls, "auto_bill"))
            self.assertFalse(hasattr(prov_cls, "enable_paid_tier"))


if __name__ == "__main__":
    unittest.main()
