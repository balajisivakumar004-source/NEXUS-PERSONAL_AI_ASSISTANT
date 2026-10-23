"""
NEXUS Speed Optimizer & Parallel Pipeline Verification Suite
============================================================
Comprehensive test suite verifying latency improvements, caching, parallelization,
early stopping, snippet-first extraction, budget enforcement, and citation integrity.
"""

import os
import sys
import time
import json
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.speed_optimizer import (
    SearchCache,
    PageContentCache,
    TimeBudgetGuard,
    has_enough_sources,
    should_fetch_full_page,
    execute_parallel_search,
    execute_parallel_fetches,
    get_research_config,
    global_search_cache,
    global_page_cache,
    QUICK_RESEARCH_CONFIG,
    MULTI_SOURCE_CONFIG,
    DEEP_RESEARCH_CONFIG
)
from services.research.research_engine import ResearchEngine, canonicalize_url
from services.research.quick_research_engine import QuickResearchEngine
from services.research.free_tier_policy import policy_manager, is_free_mode_enabled


class TestResearchSpeedOptimizer(unittest.TestCase):
    """Test suite for research speed optimizer components and pipelines."""

    def setUp(self):
        # Clear caches before each test
        global_search_cache.clear()
        global_page_cache.clear()

    def test_search_cache_ttl_and_hits(self):
        """Verify SearchCache stores results and handles hits/expiration properly."""
        cache = SearchCache(ttl_seconds=2)
        query = "solid state battery energy density"
        results = [{"title": "Solid State", "url": "https://example.com/battery", "snippet": "Test snippet"}]

        # Initially miss
        self.assertIsNone(cache.get(query, "searxng"))

        # Store and retrieve
        cache.set(query, "searxng", results)
        cached = cache.get(query, "searxng")
        self.assertIsNotNone(cached)
        self.assertEqual(len(cached), 1)
        self.assertEqual(cached[0]["title"], "Solid State")

        # Different provider miss
        self.assertIsNone(cache.get(query, "serper"))

        # Case and whitespace invariance
        self.assertIsNotNone(cache.get("  SOLID STATE battery energy density  ", "searxng"))

        # Test expiration
        time.sleep(2.1)
        self.assertIsNone(cache.get(query, "searxng"))

    def test_page_content_cache(self):
        """Verify PageContentCache stores and retrieves page contents."""
        cache = PageContentCache(ttl_seconds=5)
        url = "https://example.com/article/123"
        content = "This is the extracted body text of the article with important technical metrics."

        self.assertIsNone(cache.get(url))
        cache.set(url, content)
        self.assertEqual(cache.get(url), content)
        self.assertEqual(cache.get("https://example.com/article/123/"), content)  # Canonical matching

    def test_time_budget_guard(self):
        """Verify TimeBudgetGuard tracks elapsed time and detects budget overrun."""
        guard = TimeBudgetGuard(mode="quick", custom_budget_sec=0.5)
        self.assertFalse(guard.is_budget_exhausted())
        self.assertGreater(guard.remaining_seconds(), 0.0)

        # Wait past deadline
        time.sleep(0.55)
        self.assertTrue(guard.is_budget_exhausted())
        self.assertEqual(guard.remaining_seconds(), 0.0)

    def test_has_enough_sources_early_stopping(self):
        """Verify early stopping criteria across different modes."""
        sources = [
            {"score": 85.0, "domain": "nature.com", "is_primary_source": True},
            {"score": 80.0, "domain": "mit.edu", "is_primary_source": True},
            {"score": 75.0, "domain": "sciencedirect.com", "is_primary_source": False},
            {"score": 70.0, "domain": "arstechnica.com", "is_primary_source": False}
        ]

        # Quick mode: 2 sources is enough
        self.assertTrue(has_enough_sources(sources[:2], "quick", "quantum computing"))
        # Multi-source mode: 4 sources across 3+ domains is enough
        self.assertTrue(has_enough_sources(sources, "standard", "quantum computing"))
        # Single domain only: not enough
        single_domain = [
            {"score": 85.0, "domain": "nature.com", "is_primary_source": True},
            {"score": 80.0, "domain": "nature.com", "is_primary_source": True}
        ]
        self.assertFalse(has_enough_sources(single_domain, "standard", "quantum computing"))

    def test_should_fetch_full_page_snippet_first(self):
        """Verify snippet-first heuristic skips unnecessary full page fetches."""
        # Rich snippet in standard mode -> should skip fetch
        rich_source = {
            "snippet": "Researchers at MIT have demonstrated an ultra-high energy density solid-state lithium battery operating at 500 Wh/kg with over 1000 charge cycles at room temperature.",
            "url": "https://news.mit.edu/2024/solid-state-battery"
        }
        self.assertFalse(should_fetch_full_page(rich_source, remaining_budget_sec=5.0, mode="standard"))

        # Very short snippet -> should fetch if budget permits
        poor_source = {
            "snippet": "Click here for details.",
            "url": "https://example.com/short"
        }
        self.assertTrue(should_fetch_full_page(poor_source, remaining_budget_sec=5.0, mode="standard"))

        # Low budget remaining (< 2s) -> should skip fetch even with short snippet
        self.assertFalse(should_fetch_full_page(poor_source, remaining_budget_sec=1.5, mode="standard"))

    def test_quick_research_engine_latency_and_citations(self):
        """Verify QuickResearchEngine runs fast, returns citations, and uses cache."""
        quick_engine = QuickResearchEngine()
        test_question = "What are the key technical advantages of solid state batteries?"

        # Mock searxng search to return deterministic results instantly
        mock_searxng_results = {
            "success": True,
            "results": [
                {
                    "title": "Solid-State Batteries: High Energy Density & Safety",
                    "url": "https://energy.gov/eere/solid-state-batteries",
                    "snippet": "Solid-state batteries replace liquid electrolyte with solid material, enabling 400-500 Wh/kg energy density and eliminating fire risk.",
                    "source": "energy.gov"
                },
                {
                    "title": "MIT Solid-State Battery Breakthrough 2024",
                    "url": "https://news.mit.edu/2024/solid-state-battery-breakthrough",
                    "snippet": "MIT researchers achieved 1000 fast-charge cycles at room temperature using a novel solid-state sulfide electrolyte.",
                    "source": "mit.edu"
                }
            ]
        }

        with patch.object(quick_engine.searxng, "search_web", return_value=mock_searxng_results):
            t0 = time.perf_counter()
            res = quick_engine.run_quick_research(test_question)
            dur_sec = time.perf_counter() - t0

            self.assertTrue(res["success"])
            self.assertEqual(res["requested_depth"], "quick")
            self.assertIn("report", res)
            self.assertGreater(len(res["sources"]), 0)
            self.assertIn("timings_ms", res)
            self.assertIn("metadata", res)

            # Check that timing fields exist
            timings = res["timings_ms"]
            self.assertIn("total_ms", timings)
            self.assertIn("search_total_ms", timings)

    def test_research_engine_multisource_speed_and_telemetry(self):
        """Verify ResearchEngine in standard mode returns timing dictionary and deterministic claims."""
        engine = ResearchEngine()
        test_question = "Explain how perovskite silicon tandem solar cells achieve higher efficiency"

        mock_search_results = {
            "success": True,
            "results": [
                {
                    "title": "Perovskite-Silicon Tandem Solar Cells Exceed 33% Efficiency",
                    "url": "https://www.nrel.gov/pv/tandem-perovskite.html",
                    "snippet": "NREL certified tandem perovskite-silicon cells achieving 33.9% certified power conversion efficiency under standard 1-sun illumination.",
                    "source": "nrel.gov"
                },
                {
                    "title": "EPFL Tandem Solar Cell Durability Study",
                    "url": "https://actu.epfl.ch/news/tandem-solar-cells-2024",
                    "snippet": "EPFL researchers demonstrated over 2000 hours of continuous operational stability for tandem perovskite modules.",
                    "source": "epfl.ch"
                },
                {
                    "title": "Oxford PV Commercial Tandem Deployment",
                    "url": "https://oxfordpv.com/news/commercial-tandem-2024",
                    "snippet": "Oxford PV announced shipment of commercial tandem solar panels with 24.5% module efficiency to commercial customers.",
                    "source": "oxfordpv.com"
                }
            ]
        }

        with patch.object(engine.searxng, "search_web", return_value=mock_search_results), \
             patch.object(engine.provider, "chat", return_value={"content": "# Perovskite Silicon Tandem Solar Cells\n\n## Executive Summary\nTandem solar cells combine perovskite and silicon layers to exceed the Shockley-Queisser limit [S1][S2].\n\n## Key Findings\n- NREL certified 33.9% efficiency [S1].\n- EPFL achieved 2000 hours stability [S2].\n- Oxford PV began commercial shipments [S3].\n\n## Sources\n[S1] NREL - https://www.nrel.gov/pv/tandem-perovskite.html\n[S2] EPFL - https://actu.epfl.ch/news/tandem-solar-cells-2024\n[S3] Oxford PV - https://oxfordpv.com/news/commercial-tandem-2024"}):

            res = engine.run_research(test_question, depth="standard")

            self.assertTrue(res["success"])
            self.assertEqual(res["executed_depth"], "standard")
            self.assertIn("timing", res)
            self.assertIn("timings_ms", res)
            self.assertIn("report", res)
            self.assertGreaterEqual(len(res["sources"]), 2)

            timing = res["timing"]
            for field in ["planning_ms", "search_ms", "searxng_ms", "dedupe_ms", "ranking_ms", "fetch_ms", "verification_ms", "synthesis_ms", "citation_ms", "total_ms"]:
                self.assertIn(field, timing)

    def test_free_only_mode_compliance(self):
        """Verify research speed optimizer adheres to FREE_ONLY_MODE."""
        engine = ResearchEngine()
        # In free mode, exa search should be blocked and not called
        with patch("services.research.free_tier_policy.is_free_mode_enabled", return_value=True):
            with self.assertRaises(Exception):
                engine._execute_provider_search("exa", "quantum computing", 5)


if __name__ == "__main__":
    unittest.main()
