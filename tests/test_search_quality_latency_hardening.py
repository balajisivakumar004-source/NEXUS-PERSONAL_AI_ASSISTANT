import unittest
from unittest.mock import patch, MagicMock
import json
import time
import os
import sys
import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

from core.providers.tavily_provider import TavilyProvider
from core.providers.alternate_search_provider import AlternateSearchProvider
from core.providers.search_router import SearchProviderRouter
from core.providers.gemini_provider import GeminiProvider
from core.research.fast_research_engine import FastResearchEngine
from core.research.source_scorer import SourceQualityScorer
from core.routing import model_router
from core.providers import provider_manager


class TestSearchQualityLatencyHardening(unittest.TestCase):
    def setUp(self):
        self.tavily = TavilyProvider(api_key='tvly-mock-test-key-12345678')
        self.alt_search = AlternateSearchProvider(provider_type='duckduckgo')
        self.router = SearchProviderRouter(primary_provider=self.tavily, alternate_provider=self.alt_search)
        provider_manager.tavily = self.tavily
        provider_manager.alternate_search = self.alt_search
        provider_manager.search_router = self.router
        self.engine = FastResearchEngine()

    # -----------------------------------------------------------------
    # 1. Tavily 432 -> DuckDuckGo Failover
    # -----------------------------------------------------------------
    def test_01_tavily_432_to_duckduckgo_failover(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_ddg_results = {
            "success": True,
            "status": "SEARCH_SUCCESS",
            "provider": "duckduckgo",
            "results": [
                {
                    "title": "Government of Tamil Nadu Official Portal",
                    "url": "https://tn.gov.in/chief_minister",
                    "domain": "tn.gov.in",
                    "content": "Official Government Portal for Tamil Nadu Chief Minister and administration.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.tavily, 'search_web', return_value={
            "success": False,
            "status": "QUOTA_EXCEEDED",
            "status_code": 432,
            "error_category": "quota_exceeded"
        }) as mock_tav:
            with patch.object(self.alt_search, 'search_web', return_value=mock_ddg_results) as mock_alt:
                res = self.router.search("current Chief Minister of Tamil Nadu")
                self.assertEqual(mock_tav.call_count, 1)
                self.assertEqual(mock_alt.call_count, 1)
                self.assertTrue(res.get("success"))
                self.assertEqual(res.get("provider"), "duckduckgo")
                self.assertTrue(res.get("provider_failover"))

    # -----------------------------------------------------------------
    # 2. DuckDuckGo Destination URL Extraction (decoding uddg=)
    # -----------------------------------------------------------------
    def test_02_duckduckgo_destination_url_extraction(self):
        mock_html_resp = MagicMock()
        mock_html_resp.status_code = 200
        mock_html_resp.text = """
        <div class="result results_links">
            <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Ftn.gov.in%2Fdirectory%2Fcm&rut=abc">Tamil Nadu Chief Minister Portal</a>
            <a class="result__snippet">Official portal of the Chief Minister of Tamil Nadu and cabinet ministers.</a>
        </div>
        """

        with patch.object(self.alt_search._get_session(), 'post', return_value=mock_html_resp):
            res = self.alt_search.search("who is the chief minister of Tamil Nadu")
            self.assertTrue(res.get("success"))
            self.assertGreater(len(res.get("results", [])), 0)
            dest_url = res["results"][0]["url"]
            self.assertEqual(dest_url, "https://tn.gov.in/directory/cm")
            self.assertNotIn("duckduckgo.com", dest_url)
            self.assertNotIn("uddg=", dest_url)

    # -----------------------------------------------------------------
    # 3. Search-Engine URL Rejection
    # -----------------------------------------------------------------
    def test_03_search_engine_url_rejection(self):
        bad_urls = [
            "https://duckduckgo.com/Elections_in_Tamil_Nadu",
            "https://duckduckgo.com/?q=chief+minister+tamil+nadu",
            "https://www.google.com/search?q=tamil+nadu+cm",
            "https://search.brave.com/search?q=tamil+nadu",
            "https://www.bing.com/search?q=tamil+nadu+cm",
            "https://search.yahoo.com/search?p=cm+tn"
        ]

        for url in bad_urls:
            self.assertTrue(
                SourceQualityScorer.is_search_engine_url(url),
                f"URL '{url}' should be identified as a search engine page"
            )
            self.assertTrue(
                AlternateSearchProvider.is_search_engine_or_invalid_url(url),
                f"URL '{url}' should be rejected by AlternateSearchProvider"
            )

        # Valid destination URLs must NOT be rejected
        good_urls = [
            "https://tn.gov.in/chief_minister",
            "https://en.wikipedia.org/wiki/Chief_Minister_of_Tamil_Nadu",
            "https://www.thehindu.com/news/national/tamil-nadu/",
            "https://www.jagranjosh.com/general-knowledge/cm-tamil-nadu"
        ]
        for url in good_urls:
            self.assertFalse(
                SourceQualityScorer.is_search_engine_url(url),
                f"URL '{url}' should NOT be identified as a search engine page"
            )

    # -----------------------------------------------------------------
    # 4. Generic Category Page Rejection
    # -----------------------------------------------------------------
    def test_04_generic_category_page_rejection(self):
        raw_items = [
            {
                "title": "DuckDuckGo Category Topics",
                "url": "https://duckduckgo.com/c/politics",
                "content": "Explore politics topic search results on DuckDuckGo."
            },
            {
                "title": "Tamil Nadu Govt Directory",
                "url": "https://tn.gov.in/directory/cm",
                "content": "Official office and contact directory of the Chief Minister of Tamil Nadu."
            }
        ]
        scored = SourceQualityScorer.score_and_filter(raw_items, "Chief Minister Tamil Nadu")
        urls = [s["url"] for s in scored]
        self.assertIn("https://tn.gov.in/directory/cm", urls)
        self.assertNotIn("https://duckduckgo.com/c/politics", urls)

    # -----------------------------------------------------------------
    # 5. Relevant-Source Filtering
    # -----------------------------------------------------------------
    def test_05_relevant_source_filtering(self):
        mixed_items = [
            {
                "title": "Irrelevant Recipe for Sambar",
                "url": "https://recipes.example.com/sambar",
                "content": "How to make authentic South Indian Sambar with lentils and drumstick.",
                "score": 0.1
            },
            {
                "title": "Chief Minister of Tamil Nadu Office",
                "url": "https://tn.gov.in/cm_office",
                "content": "Official updates from the Chief Minister of Tamil Nadu administration.",
                "score": 0.95
            }
        ]
        filtered = SourceQualityScorer.score_and_filter(mixed_items, "Chief Minister of Tamil Nadu")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["url"], "https://tn.gov.in/cm_office")

    # -----------------------------------------------------------------
    # 6. Official-Source Preference
    # -----------------------------------------------------------------
    def test_06_official_source_preference(self):
        items = [
            {
                "title": "General Blog on South India",
                "url": "https://randomblog.example.com/posts/tn-cm",
                "content": "Discussion about the Chief Minister of Tamil Nadu.",
                "published_at": "2026-01-01"
            },
            {
                "title": "Government of Tamil Nadu Official Portal",
                "url": "https://tn.gov.in/chief_minister",
                "content": "Official Government Portal for Tamil Nadu Chief Minister.",
                "published_at": "2026-01-01"
            }
        ]
        scored = SourceQualityScorer.score_and_filter(items, "Chief Minister Tamil Nadu")
        self.assertGreater(len(scored), 0)
        # First source must be the official government domain
        self.assertEqual(scored[0]["domain"], "tn.gov.in")
        self.assertIn(scored[0]["tier"], ["PRIMARY", "OFFICIAL_GOV"])
        self.assertGreaterEqual(scored[0]["score"], 0.85)

    # -----------------------------------------------------------------
    # 7. Evidence Quality Gate (Bounded Refinement)
    # -----------------------------------------------------------------
    def test_07_evidence_quality_gate(self):
        with patch.object(self.engine.provider_manager.search_router, 'search', return_value={
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [
                {
                    "title": "Search Engine Topics",
                    "url": "https://duckduckgo.com/topics",
                    "content": "Short"
                }
            ]
        }):
            res = self.engine.search_and_verify("who is the current Chief Minister of Tamil Nadu?", bypass_cache=True)
            self.assertEqual(len(res.get("sources", [])), 0)
            self.assertEqual(res.get("status"), "SEARCH_EMPTY")

    # -----------------------------------------------------------------
    # 8. Gemini Single-Call Guarantee
    # -----------------------------------------------------------------
    def test_08_gemini_single_call_guarantee(self):
        mock_search_res = {
            "success": True,
            "status": "SEARCH_SUCCESS",
            "provider": "duckduckgo",
            "results": [
                {
                    "title": "Tamil Nadu CM Portal",
                    "url": "https://tn.gov.in/cm",
                    "content": "The Chief Minister of Tamil Nadu is C. Joseph Vijay.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.engine.provider_manager.search_router, 'search', return_value=mock_search_res):
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {
                    "reply": "The Chief Minister of Tamil Nadu is C. Joseph Vijay. [1]",
                    "provider": "gemini",
                    "model": "gemini-flash-lite-latest",
                    "fallback_used": False,
                    "status": "success"
                }
                res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)
                self.assertEqual(mock_llm.call_count, 1)
                self.assertEqual(res["status"], "success")

    # -----------------------------------------------------------------
    # 9. Gemini Latency & Character Telemetry Instrumentation
    # -----------------------------------------------------------------
    def test_09_gemini_latency_instrumentation(self):
        gp = GeminiProvider(api_key="mock-gemini-key-12345678")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "Synthesized grounded response."}]
                    }
                }
            ]
        }

        with patch('core.providers.base.assert_network_egress_allowed'), \
             patch.object(requests.Session, 'post', return_value=mock_resp):
            reply = gp.generate(prompt="Explain test query.", system_instruction="System instruction text.")
            self.assertEqual(reply, "Synthesized grounded response.")
            profile = gp.last_profile
            self.assertIn("ttfb_ms", profile)
            self.assertIn("total_ms", profile)
            self.assertIn("api_network_ms", profile)

    # -----------------------------------------------------------------
    # 10. Citation Source Integrity
    # -----------------------------------------------------------------
    def test_10_citation_source_integrity(self):
        sources = [
            {
                "title": "Government of Tamil Nadu",
                "url": "https://tn.gov.in/cm",
                "domain": "tn.gov.in",
                "content": "Official Chief Minister portal."
            }
        ]

        formatted = FastResearchEngine.format_source_citations(sources)
        self.assertIn("Sources:", formatted)
        self.assertIn("[Government of Tamil Nadu](https://tn.gov.in/cm)", formatted)
        self.assertNotIn("duckduckgo.com", formatted)
        self.assertNotIn("google.com", formatted)


if __name__ == '__main__':
    unittest.main()
