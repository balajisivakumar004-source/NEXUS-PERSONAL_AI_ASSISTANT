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
from core.providers import provider_manager


class TestAuthoritativeAlternateSearch(unittest.TestCase):
    def setUp(self):
        os.environ["ENABLE_COMMERCIAL_SEARCH"] = "true"
        self.tavily = TavilyProvider(api_key='tvly-mock-test-key-12345678')
        self.alt_search = AlternateSearchProvider(provider_type='duckduckgo')
        self.router = SearchProviderRouter(primary_provider=self.tavily, alternate_provider=self.alt_search, enable_commercial_search=True)
        self.gemini = GeminiProvider(api_key='mock-gemini-key-12345678')
        provider_manager.tavily = self.tavily
        provider_manager.alternate_search = self.alt_search
        provider_manager.search_router = self.router
        provider_manager.gemini = self.gemini
        self._orig_nvidia = provider_manager.nvidia.is_available
        provider_manager.nvidia.is_available = lambda: False
        self.egress_patcher = patch('core.providers.base.assert_network_egress_allowed')
        self.egress_patcher.start()
        self.engine = FastResearchEngine()

    def tearDown(self):
        self.egress_patcher.stop()
        provider_manager.nvidia.is_available = self._orig_nvidia
        os.environ.pop("ENABLE_COMMERCIAL_SEARCH", None)

    # -----------------------------------------------------------------
    # 1. Tavily 432 Handling & Zero Retries
    # -----------------------------------------------------------------
    def test_01_tavily_432_zero_retries_failover(self):
        mock_432 = MagicMock()
        mock_432.status_code = 432
        mock_432.text = json.dumps({"detail": {"error": "This request exceeds your plan's set usage limit."}})

        mock_alt_results = {
            "success": True,
            "provider": "duckduckgo",
            "results": [
                {
                    "title": "Government of Tamil Nadu",
                    "url": "https://tn.gov.in/directory/cm",
                    "domain": "tn.gov.in",
                    "content": "Official portal of the Chief Minister of Tamil Nadu.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.tavily._get_session(), 'post', return_value=mock_432) as mock_tav:
            with patch.object(self.alt_search, 'search', return_value=mock_alt_results) as mock_alt:
                res = self.router.search("who's the chief minister of Tamil Nadu ??")
                self.assertEqual(mock_tav.call_count, 1)  # Exactly 0 retries
                self.assertEqual(mock_alt.call_count, 1)
                self.assertTrue(res.get("success"))
                self.assertEqual(res.get("provider"), "duckduckgo")
                self.assertTrue(res.get("provider_failover"))

    # -----------------------------------------------------------------
    # 2. Authoritative Source Ranking Hierarchy
    # -----------------------------------------------------------------
    def test_02_authoritative_source_priority(self):
        raw_results = [
            {"title": "Wikipedia Entry", "url": "https://en.wikipedia.org/wiki/Chief_Minister_of_Tamil_Nadu", "content": "Article on the Chief Minister of Tamil Nadu and political history.", "score": 0.70},
            {"title": "The Hindu Report", "url": "https://www.thehindu.com/news/national/tamil-nadu/cm-announcement", "content": "News report covering official announcements by the Chief Minister of Tamil Nadu.", "score": 0.85},
            {"title": "TN Official Portal", "url": "https://tn.gov.in/directory/chief-minister", "content": "Official portal of the Chief Minister of Tamil Nadu and cabinet ministers.", "score": 0.98},
            {"title": "Generic Search Result", "url": "https://duckduckgo.com/Elections_in_Tamil_Nadu", "content": "Search category and election results index.", "score": 0.20}
        ]

        scored = SourceQualityScorer.score_and_filter(raw_results, "Chief Minister of Tamil Nadu")
        # Ensure search engine URLs were filtered out
        self.assertFalse(any("duckduckgo.com" in s["url"] for s in scored))
        # Top source must be Official Government (.gov.in)
        self.assertEqual(scored[0]["tier"], "OFFICIAL_GOV")
        self.assertEqual(scored[0]["domain"], "tn.gov.in")
        # Second source must be Reputable News
        self.assertEqual(scored[1]["tier"], "REPUTABLE_NEWS")
        self.assertEqual(scored[1]["domain"], "thehindu.com")
        # Third source must be Wikipedia
        self.assertEqual(scored[2]["tier"], "WIKIPEDIA")

    # -----------------------------------------------------------------
    # 3. Query Refinement: Bounded 1 Refinement for Officeholder Query
    # -----------------------------------------------------------------
    def test_03_query_refinement_officeholder(self):
        # Initial search returns only weak/empty results, triggering 1 bounded refinement
        weak_res = {"success": True, "results": [{"title": "General Portal", "url": "https://example.com/info", "content": "Brief overview.", "score": 0.35}]}
        refined_res = {
            "success": True,
            "results": [
                {
                    "title": "Tamil Nadu Government Directory",
                    "url": "https://tn.gov.in/directory/cm",
                    "content": "Official portal of the Chief Minister of Tamil Nadu and council of ministers.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.alt_search, 'search', side_effect=[weak_res, refined_res]) as mock_search:
            self.alt_search.search_web = mock_search
            pack = self.engine.search_and_verify("who's the chief minister of Tamil Nadu ??", bypass_cache=True)
            self.assertEqual(mock_search.call_count, 2)  # Initial + exactly 1 refinement
            self.assertTrue(pack.get("success"))
            self.assertGreater(len(pack.get("sources", [])), 0)
            self.assertEqual(pack["sources"][0]["domain"], "tn.gov.in")

    # -----------------------------------------------------------------
    # 4. Evidence Quality Gate: Negative Test (No Gemini Call, Clean Status)
    # -----------------------------------------------------------------
    def test_04_negative_test_search_engine_only_returns_search_unavailable(self):
        # Alternate search returns only invalid search pages / generic navigation
        bad_results = {
            "success": True,
            "results": [
                {"title": "DDG Category", "url": "https://duckduckgo.com/Tamil_Nadu_Politics", "content": "Duckduckgo topic page"},
                {"title": "Google Query", "url": "https://www.google.com/search?q=tamil+nadu", "content": "Search results for tamil nadu"},
                {"title": "Malformed URL", "url": "javascript:void(0)", "content": "Invalid link"}
            ]
        }

        with patch.object(self.alt_search, 'search', return_value=bad_results):
            with patch.object(self.engine.provider_manager.gemini, 'generate') as mock_llm:
                res = self.engine.research_and_synthesize("who is the chief minister of Tamil Nadu?", bypass_cache=True)
                # LLM must NOT be called when no valid destination evidence exists
                mock_llm.assert_not_called()
                self.assertIn(res.get("status"), ["search_failed", "quota_exceeded", "SEARCH_EMPTY"])
                self.assertIn("Live web search is temporarily unavailable", res.get("reply", ""))
                self.assertEqual(len(res.get("sources", [])), 0)

    # -----------------------------------------------------------------
    # 5. Full End-to-End Synthesis with Citation Integrity & Single LLM Call
    # -----------------------------------------------------------------
    def test_05_e2e_authoritative_synthesis_single_llm_call(self):
        mock_alt_results = {
            "success": True,
            "results": [
                {
                    "title": "Government of Tamil Nadu",
                    "url": "https://tn.gov.in/directory/cm",
                    "content": "The Chief Minister of Tamil Nadu is C. Joseph Vijay, heading the government.",
                    "score": 0.98
                }
            ]
        }

        with patch.object(self.tavily, 'search', return_value={"success": False, "status_code": 432, "error": "Quota"}):
            with patch.object(self.alt_search, 'search', return_value=mock_alt_results):
                with patch.object(self.engine.provider_manager.gemini, 'generate', return_value="The Chief Minister of Tamil Nadu is C. Joseph Vijay [Source 1].") as mock_llm:
                    res = self.engine.research_and_synthesize("who's the chief minister of Tamil Nadu ??", bypass_cache=True)
                    self.assertEqual(mock_llm.call_count, 1)  # Strictly 1 Gemini synthesis call
                    self.assertEqual(res.get("status"), "success")
                    self.assertIn("C. Joseph Vijay", res.get("reply", ""))
                    self.assertIn("https://tn.gov.in/directory/cm", res.get("reply", ""))
                    self.assertNotIn("duckduckgo.com", res.get("reply", ""))


if __name__ == '__main__':
    unittest.main()
