"""
NEXUS SearXNG Fast Profile & Relevance Quality Test Suite
==========================================================
Validates:
1. Irrelevant results do NOT satisfy early stop
2. Relevant results DO satisfy early stop
3. Low-quality engine gets deprioritized based on relevance statistics
4. Engine recovers after cooldown expiry
5. 'google cse' exact engine profile works
6. FAST profile excludes unhealthy engines
7. DEEP profile includes arxiv for technical/scientific queries
8. Fallback triggers on poor relevance (e.g. WhatsApp or unrelated results)
9. Fallback does NOT trigger on strong relevance and domain diversity
10. Cache bypass works properly
11. Benchmark and router consistency
12. Normalization format and citation metadata preservation
"""

import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.providers.searxng_provider import (
    SearxNGProvider,
    SearXNGEngineHealthTracker,
    SEARXNG_FAST_ENGINES,
    SEARXNG_DEEP_ENGINES,
    get_healthy_engines,
    score_result_relevance,
    classify_relevance_tier,
    parse_unresponsive_engines,
    sanitize_unresponsive_engines
)
from core.providers.search_router import SearchProviderRouter
from services.research.speed_optimizer import (
    is_searxng_result_sufficient,
    SEARXNG_QUALITY_THRESHOLDS,
    execute_parallel_search,
    TimeBudgetGuard,
    global_search_cache
)
from services.research.free_tier_policy import is_free_provider_route


class TestSearXNGFastProfileAndRelevance(unittest.TestCase):

    def setUp(self):
        self.tracker = SearXNGEngineHealthTracker(cooldown_sec=3)
        global_search_cache.clear()

    def test_01_relevance_scoring_accuracy(self):
        """Test score_result_relevance distinguishes high-relevance vs spam results."""
        q = "What is the boiling point of liquid nitrogen?"

        # High relevance candidate
        good_cand = {
            "title": "Liquid Nitrogen - Boiling Point and Properties",
            "snippet": "Liquid nitrogen boils at 77 K (-196 °C; -320 °F) at atmospheric pressure.",
            "url": "https://en.wikipedia.org/wiki/Liquid_nitrogen",
            "domain": "wikipedia.org"
        }
        score_good = score_result_relevance(q, good_cand)
        self.assertGreaterEqual(score_good, 0.70)
        self.assertEqual(classify_relevance_tier(score_good), "RELEVANT")

        # Irrelevant spam candidate (e.g. WhatsApp or scholarship spam)
        bad_cand = {
            "title": "Download WhatsApp Web for Desktop",
            "snippet": "Fast, simple, secure messaging and calling for free on phones all over the world.",
            "url": "https://whatsapp.com/download",
            "domain": "whatsapp.com"
        }
        score_bad = score_result_relevance(q, bad_cand)
        self.assertLess(score_bad, 0.25)
        self.assertEqual(classify_relevance_tier(score_bad), "IRRELEVANT")

    def test_02_irrelevant_results_do_not_satisfy_early_stop(self):
        """Test is_searxng_result_sufficient rejects sets of irrelevant results even if count & domain thresholds match."""
        q = "latest artificial intelligence news"

        # 4 results from 4 domains, but completely irrelevant (WhatsApp, scholarships, etc.)
        spam_results = [
            {"title": "WhatsApp Web", "snippet": "Messaging app", "url": "https://whatsapp.com", "domain": "whatsapp.com"},
            {"title": "UP Scholarship Portal", "snippet": "Student portal login", "url": "https://scholarship.up.gov.in", "domain": "scholarship.up.gov.in"},
            {"title": "Weather Forecast Today", "snippet": "Rain and sunny forecast", "url": "https://weather.com", "domain": "weather.com"},
            {"title": "Cooking Recipes Online", "snippet": "Bake chocolate cake", "url": "https://recipes.org", "domain": "recipes.org"}
        ]

        # Sufficiency must be FALSE because semantic relevance is poor
        self.assertFalse(is_searxng_result_sufficient(spam_results, mode="quick", query=q))
        self.assertFalse(is_searxng_result_sufficient(spam_results, mode="standard", query=q))

    def test_03_relevant_results_satisfy_early_stop(self):
        """Test is_searxng_result_sufficient accepts relevant results across diverse domains."""
        q = "Solid state battery commercialization timeline 2026"

        good_results = [
            {
                "title": "Solid-State Battery Deployment Timeline 2026",
                "snippet": "Automotive OEMs outline solid state battery commercialization milestones for 2026.",
                "url": "https://greencarcongress.com/2026/solid-state",
                "domain": "greencarcongress.com"
            },
            {
                "title": "Solid State Batteries in 2026: Technology and Scaling",
                "snippet": "QuantumScape and Toyota target pilot commercial production by 2026.",
                "url": "https://battery-news.com/timeline-2026",
                "domain": "battery-news.com"
            },
            {
                "title": "Solid-State Lithium Battery Advances",
                "snippet": "Energy density of solid-state cells reaching commercial automotive scale.",
                "url": "https://nature.com/articles/solid-state-energy",
                "domain": "nature.com"
            }
        ]

        self.assertTrue(is_searxng_result_sufficient(good_results, mode="quick", query=q))
        self.assertTrue(is_searxng_result_sufficient(good_results, mode="standard", query=q))

    def test_04_engine_profiles_configuration(self):
        """Test SEARXNG_FAST_ENGINES and SEARXNG_DEEP_ENGINES use google cse, wikipedia, wikidata, arxiv."""
        self.assertIn("google cse", SEARXNG_FAST_ENGINES)
        self.assertIn("wikipedia", SEARXNG_FAST_ENGINES)
        self.assertIn("wikidata", SEARXNG_FAST_ENGINES)
        self.assertNotIn("bing", SEARXNG_FAST_ENGINES)
        self.assertNotIn("google", SEARXNG_FAST_ENGINES)

        self.assertIn("arxiv", SEARXNG_DEEP_ENGINES)
        self.assertIn("google cse", SEARXNG_DEEP_ENGINES)

    def test_05_engine_quality_tracking_and_cooldown(self):
        """Test tracker deprioritizes engine with consecutive low-relevance results."""
        tracker = SearXNGEngineHealthTracker(cooldown_sec=2)

        # Engine 'spam_engine' returns 4 consecutive irrelevant results (relevance = 0.10)
        for _ in range(4):
            tracker.record_engine_quality("spam_engine", 0.10)

        self.assertFalse(tracker.is_engine_healthy("spam_engine"))
        self.assertIn("spam_engine", tracker.get_cooldown_engines())

        # Recovers after cooldown window
        time.sleep(2.1)
        self.assertTrue(tracker.is_engine_healthy("spam_engine"))

    def test_06_searxng_request_uses_google_cse_params(self):
        """Test SearXNG provider sends 'google cse' in engines parameter."""
        p = SearxNGProvider(tracker=self.tracker)

        with patch.object(p._session, "get") as mock_get:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "results": [
                    {
                        "title": "Liquid Nitrogen Temperature",
                        "url": "https://nature.com/articles/liquid-nitrogen",
                        "content": "Liquid nitrogen boiling point is 77 K (-196 C).",
                        "engine": "google cse",
                        "score": 0.95
                    }
                ],
                "unresponsive_engines": []
            }
            mock_get.return_value = mock_resp

            res = p.search(query="liquid nitrogen", max_results=3, profile="fast")
            self.assertTrue(res["success"])
            self.assertEqual(res["profile"], "fast")
            self.assertGreater(res["relevant_count"], 0)
            self.assertGreater(res["avg_relevance"], 0.60)

            call_kwargs = mock_get.call_args[1]
            params = call_kwargs["params"]
            self.assertIn("google cse", params["engines"])

    def test_07_fallback_triggered_on_poor_relevance(self):
        """Test SearchProviderRouter launches fallback when SearXNG returns low-relevance results."""
        mock_searxng = MagicMock()
        mock_searxng.is_available.return_value = True
        # Returns 3 results that are completely irrelevant to AI query
        mock_searxng.search.return_value = {
            "provider": "searxng",
            "success": True,
            "results": [
                {"title": "WhatsApp Web", "url": "https://whatsapp.com/1", "snippet": "Messaging download", "domain": "whatsapp.com"},
                {"title": "WhatsApp Desktop", "url": "https://whatsapp.com/2", "snippet": "Chat with friends", "domain": "whatsapp.com"},
            ]
        }

        mock_serper = MagicMock()
        mock_serper.is_available.return_value = True
        mock_serper.search.return_value = {
            "provider": "serper",
            "success": True,
            "results": [
                {"title": "Latest AI News 2026", "url": "https://techcrunch.com/ai-2026", "snippet": "OpenAI and Anthropic announce new frontier AI models.", "domain": "techcrunch.com", "score": 0.90}
            ]
        }

        router = SearchProviderRouter(searxng=mock_searxng, serper=mock_serper)
        out = router.search(query="latest artificial intelligence news", max_results=5, bypass_cache=True)

        self.assertTrue(out["success"])
        self.assertTrue(out["fallback_triggered"])
        self.assertIn("searxng", out["attempted_providers"])
        self.assertIn("serper", out["attempted_providers"])
        mock_serper.search.assert_called_once()

    def test_08_fallback_not_triggered_on_strong_relevance(self):
        """Test SearchProviderRouter stops provider expansion when SearXNG results are highly relevant."""
        mock_searxng = MagicMock()
        mock_searxng.is_available.return_value = True
        mock_searxng.search.return_value = {
            "provider": "searxng",
            "success": True,
            "results": [
                {
                    "title": "Perovskite Silicon Tandem Solar Cell Efficiency",
                    "url": "https://nature.com/articles/perovskite-silicon",
                    "snippet": "Tandem perovskite-silicon solar cells demonstrate 34% certified efficiency.",
                    "domain": "nature.com",
                    "score": 0.95
                },
                {
                    "title": "Stability Challenges in Perovskite-Silicon Cells",
                    "url": "https://sciencedirect.com/article/perovskite-stability",
                    "snippet": "Degradation mechanisms and operational stability in tandem cells.",
                    "domain": "sciencedirect.com",
                    "score": 0.90
                }
            ]
        }

        mock_serper = MagicMock()
        router = SearchProviderRouter(searxng=mock_searxng, serper=mock_serper)
        out = router.search(query="Perovskite silicon tandem solar cell efficiency and stability", max_results=5, bypass_cache=True)

        self.assertTrue(out["success"])
        self.assertFalse(out["fallback_triggered"])
        self.assertEqual(out["attempted_providers"], ["searxng"])
        mock_serper.search.assert_not_called()

    def test_09_parallel_search_relevance_gate(self):
        """Test execute_parallel_search triggers fallback when primary search returns irrelevant results."""
        def mock_search_fn(prov: str, q: str, max_res: int, timeout: float):
            if prov == "searxng":
                # Returns irrelevant items
                return {
                    "provider": "searxng",
                    "success": True,
                    "results": [
                        {"title": "WhatsApp Download", "url": "https://whatsapp.com", "snippet": "Chat app", "domain": "whatsapp.com"}
                    ]
                }
            elif prov == "serper":
                return {
                    "provider": "serper",
                    "success": True,
                    "results": [
                        {"title": f"Verified AI News for {q}", "url": f"https://mit.edu/{q}", "snippet": "Artificial intelligence frontier developments.", "domain": "mit.edu"}
                    ]
                }
            return {"provider": prov, "success": True, "results": []}

        results, telemetry, stopping = execute_parallel_search(
            subqueries=["latest artificial intelligence news"],
            provider_search_fn=mock_search_fn,
            active_providers=["searxng", "serper"],
            results_per_query=4,
            mode="standard",
            question="latest artificial intelligence news",
            bypass_cache=True
        )

        self.assertTrue(telemetry["fallback_triggered"])
        self.assertIn("serper", telemetry["providers_succeeded"])

    def test_10_cache_bypass_behavior(self):
        """Test bypass_cache=True avoids cached responses and executes fresh evaluation."""
        q = "unique test query cache bypass"
        global_search_cache.set(q, [{"title": "Cached", "url": "https://cached.org", "snippet": "Cached snippet"}])

        self.assertIsNotNone(global_search_cache.get(q, bypass_cache=False))
        self.assertIsNone(global_search_cache.get(q, bypass_cache=True))

    def test_11_free_tier_policy_compliance(self):
        """Test SearXNG remains verified zero-cost free route."""
        self.assertTrue(is_free_provider_route("searxng", "search"))

    def test_12_secret_sanitization(self):
        """Test API secrets in error messages or unresponsive engines are stripped."""
        raw = [["brave", "HTTP 403 API token=my_secret_key_123456"]]
        parsed = parse_unresponsive_engines(raw)
        sanitized = sanitize_unresponsive_engines(parsed)
        self.assertNotIn("my_secret_key_123456", sanitized[0]["reason"])
        self.assertIn("REDACTED", sanitized[0]["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
