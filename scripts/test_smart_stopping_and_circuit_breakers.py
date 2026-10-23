"""
Comprehensive Unit & Mock Test Suite for Phase 4: Smart Stopping, Quota Protection, and Latency Control
========================================================================================================
Tests:
  TEST 1: STANDARD gets strong evidence after subqueries -> remaining subqueries skipped
  TEST 2: Evidence weak after first subquery -> continue searching
  TEST 3: All sources same domain -> do NOT stop early
  TEST 4: Strong primary + diverse evidence -> stopping allowed
  TEST 5: xKiro Fetch insufficient balance (HTTP 402) -> trips circuit breaker -> routes to Jina
  TEST 6: Individual page failure -> does NOT trip provider circuit breaker
  TEST 7: Jina calls run with bounded concurrency
  TEST 8: Quota low -> degrades depth gracefully
  TEST 9: Latency budget approached -> stops optional retrieval early
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import ResearchEngine, XKiroError


class TestSmartStoppingAndCircuitBreakers(unittest.TestCase):

    def setUp(self):
        self.engine = ResearchEngine()

    def test_test1_standard_early_search_stopping(self):
        """
        TEST 1: STANDARD gets strong evidence after first subquery -> remaining subqueries skipped.
        """
        # Mock provider search returns 4 diverse, high-scoring results on first subquery
        def mock_search(query, max_results=4):
            return {
                "success": True,
                "results": [
                    {"title": "Nature: Solid-State Battery Electrolytes", "url": "https://nature.com/article/1", "snippet": "Solid state electrolyte ionic conductivity", "source": "nature.com"},
                    {"title": "Science: High Performance Lithium Metal", "url": "https://science.org/article/2", "snippet": "Lithium metal anodes in solid batteries", "source": "science.org"},
                    {"title": "DOE Energy Report on Batteries", "url": "https://energy.gov/report/3", "snippet": "Energy Department solid state battery testing", "source": "energy.gov"},
                    {"title": "IEEE Spectrum: Solid State Review", "url": "https://spectrum.ieee.org/tech/4", "snippet": "IEEE review of solid state battery scaling", "source": "ieee.org"}
                ]
            }

        subqueries = [
            "solid-state battery technical specifications",
            "solid-state battery commercialization updates",
            "solid-state battery scalability challenges"
        ]

        with patch.object(self.engine.serper, "search_web", side_effect=mock_search), \
             patch.object(self.engine.xkiro, "search_web", side_effect=mock_search):
            raw, tel, smart_info = self.engine.search_subqueries_smart(
                question="solid state battery technology",
                subqueries=subqueries,
                results_per_query=4,
                warnings=[],
                providers=["xkiro", "serper"],
                depth="standard"
            )

        # Should execute only 1 subquery and skip the remaining 2 subqueries
        self.assertEqual(smart_info["subqueries_executed"], 1)
        self.assertEqual(smart_info["subqueries_planned"], 3)
        self.assertEqual(smart_info["stop_reason"], "evidence_sufficient")
        self.assertEqual(smart_info["provider_calls_saved"], 4)  # 2 subqueries * 2 providers = 4 calls saved
        self.assertTrue(len(raw) >= 4)

    def test_test2_evidence_weak_continues_searching(self):
        """
        TEST 2: Evidence weak after first subquery -> continues to subsequent subqueries.
        """
        call_count = 0
        def mock_search(query, max_results=4):
            nonlocal call_count
            call_count += 1
            if "weak" in query.lower() or call_count <= 2:
                # Returns only 1 low-quality result
                return {
                    "success": True,
                    "results": [{"title": "Blog Post", "url": "https://randomblog.com/post", "snippet": "A brief mention", "source": "randomblog.com"}]
                }
            return {
                "success": True,
                "results": [
                    {"title": "Nature Report", "url": "https://nature.com/article/1", "snippet": "Solid state tech", "source": "nature.com"},
                    {"title": "Science Direct", "url": "https://sciencedirect.com/article/2", "snippet": "Electrolyte findings", "source": "sciencedirect.com"},
                    {"title": "DOE Specs", "url": "https://energy.gov/specs", "snippet": "DOE battery specifications", "source": "energy.gov"},
                    {"title": "IEEE Analysis", "url": "https://ieee.org/analysis", "snippet": "IEEE analysis", "source": "ieee.org"}
                ]
            }

        subqueries = ["weak query 1", "rich query 2", "query 3"]

        with patch.object(self.engine.serper, "search_web", side_effect=mock_search), \
             patch.object(self.engine.xkiro, "search_web", side_effect=mock_search):
            raw, tel, smart_info = self.engine.search_subqueries_smart(
                question="battery research",
                subqueries=subqueries,
                results_per_query=4,
                warnings=[],
                providers=["xkiro", "serper"],
                depth="standard"
            )

        # Should NOT stop at subquery 1; must proceed to subquery 2
        self.assertGreater(smart_info["subqueries_executed"], 1)

    def test_test3_single_domain_saturation_does_not_stop_early(self):
        """
        TEST 3: All sources from same single domain -> quality floor prevents early stopping.
        """
        scored_sources = [
            {"title": f"Article {i}", "url": f"https://sameblog.com/art{i}", "domain": "sameblog.com", "score": 80.0, "source_type": "tech_pub", "cluster_id": f"C{i}"}
            for i in range(5)
        ]

        suff = self.engine.evaluate_evidence_sufficiency(
            scored_sources=scored_sources,
            depth="standard",
            elapsed_time=10.0,
            latency_budget=85.0
        )

        self.assertFalse(suff["sufficient"])
        self.assertIn("single domain", suff["reasons"][0].lower())

    def test_test4_strong_primary_and_diverse_evidence_allows_stopping(self):
        """
        TEST 4: Strong primary + diverse evidence portfolio -> stopping allowed.
        """
        scored_sources = [
            {"title": "Nature Energy Paper", "url": "https://nature.com/art1", "domain": "nature.com", "score": 95.0, "source_type": "academic", "is_primary_source": True, "cluster_id": "C1"},
            {"title": "DOE Official Tech Report", "url": "https://energy.gov/art2", "domain": "energy.gov", "score": 92.0, "source_type": "official", "is_primary_source": True, "cluster_id": "C2"},
            {"title": "Science Direct Study", "url": "https://sciencedirect.com/art3", "domain": "sciencedirect.com", "score": 88.0, "source_type": "academic", "is_primary_source": True, "cluster_id": "C3"},
            {"title": "IEEE Spectrum Analysis", "url": "https://spectrum.ieee.org/art4", "domain": "spectrum.ieee.org", "score": 85.0, "source_type": "tech_pub", "is_primary_source": False, "cluster_id": "C4"}
        ]

        suff = self.engine.evaluate_evidence_sufficiency(
            scored_sources=scored_sources,
            depth="standard",
            elapsed_time=15.0,
            latency_budget=85.0
        )

        self.assertTrue(suff["sufficient"])
        self.assertGreaterEqual(suff["score"], 0.85)

    def test_test5_xkiro_fetch_insufficient_balance_trips_circuit_breaker(self):
        """
        TEST 5: xKiro Fetch HTTP 402 / Insufficient Wallet Balance trips run-level circuit breaker
        and seamlessly routes remaining extractions directly to Jina Reader.
        """
        sources = [
            {"id": "S1", "url": "https://nature.com/art1", "title": "Nature Article"},
            {"id": "S2", "url": "https://science.org/art2", "title": "Science Article"}
        ]

        # Mock xKiro fetch returning HTTP 402 Insufficient Balance
        def mock_xkiro_fetch_error(urls, max_content_tokens=5000):
            raise XKiroError("[402] xKiro request failed (HTTP 402): Insufficient wallet balance — please top up to continue.")

        # Mock Jina Reader returning successful markdown
        def mock_jina_read(url):
            return {
                "success": True,
                "content": f"# Markdown content from {url}\nHigh conductivity was measured at 12 mS/cm.",
                "extracted_published_date": "2026-03-01"
            }

        warnings = []
        with patch.object(self.engine.provider, "fetch_pages", side_effect=mock_xkiro_fetch_error), \
             patch.object(self.engine.jina_reader, "read_url", side_effect=mock_jina_read):
            fetched, succ, fail, stats, cb_meta = self.engine.fetch_source_pages(
                sources=sources,
                max_fetch=2,
                warnings=warnings,
                depth="standard"
            )

        self.assertEqual(len(fetched), 2)
        self.assertEqual(succ, 2)
        self.assertEqual(fail, 0)
        self.assertTrue(cb_meta["xkiro_fetch_disabled"])
        self.assertEqual(cb_meta["reason"], "insufficient_balance")
        self.assertEqual(stats["jina_fallback_success"], 2)
        self.assertTrue(any("circuit" in w.lower() or "disabled" in w.lower() for w in warnings))

    def test_test6_individual_page_failure_does_not_trip_circuit_breaker(self):
        """
        TEST 6: An individual 404/403 page error from a specific target URL does NOT trip the provider circuit breaker.
        """
        sources = [
            {"id": "S1", "url": "https://target-site.com/blocked-page", "title": "Blocked Page"},
            {"id": "S2", "url": "https://normal-site.com/good-page", "title": "Good Page"}
        ]

        def mock_xkiro_fetch_mixed(urls, max_content_tokens=5000):
            return {
                "success": True,
                "results": [
                    {"url": "https://target-site.com/blocked-page", "success": False, "error": "Target web server returned 403 Forbidden"},
                    {"url": "https://normal-site.com/good-page", "success": True, "content": "Valid rich content extracted from good page."}
                ]
            }

        def mock_jina_read(url):
            return {"success": True, "content": "Jina fallback content for blocked page."}

        warnings = []
        with patch.object(self.engine.provider, "fetch_pages", side_effect=mock_xkiro_fetch_mixed), \
             patch.object(self.engine.jina_reader, "read_url", side_effect=mock_jina_read):
            fetched, succ, fail, stats, cb_meta = self.engine.fetch_source_pages(
                sources=sources,
                max_fetch=2,
                warnings=warnings,
                depth="standard"
            )

        # Provider circuit breaker must remain FALSE because it was just a target-site page error
        self.assertFalse(cb_meta["xkiro_fetch_disabled"])
        self.assertIsNone(cb_meta["reason"])
        self.assertEqual(stats["xkiro_success"], 1)
        self.assertEqual(stats["jina_fallback_success"], 1)

    def test_test7_jina_fallback_bounded_concurrency(self):
        """
        TEST 7: Jina concurrent fallback processes multiple failed sources concurrently.
        """
        sources = [
            {"id": f"S{i}", "url": f"https://site{i}.com/page", "title": f"Page {i}"}
            for i in range(1, 4)
        ]

        def mock_jina_read(url):
            return {"success": True, "content": f"Content for {url} with experimental data."}

        warnings = []
        with patch.object(self.engine.provider, "fetch_pages", side_effect=XKiroError("402 Insufficient balance")), \
             patch.object(self.engine.jina_reader, "read_url", side_effect=mock_jina_read):
            fetched, succ, fail, stats, cb_meta = self.engine.fetch_source_pages(
                sources=sources,
                max_fetch=3,
                warnings=warnings,
                depth="standard"
            )

        self.assertEqual(len(fetched), 3)
        self.assertEqual(stats["jina_fallback_success"], 3)

    def test_test8_quota_low_degrades_gracefully(self):
        """
        TEST 8: If quota is low, engine degrades effective depth and appends clear warning.
        """
        self.engine.last_search_quota_remaining = 2
        eff_depth, warnings = self.engine.determine_effective_depth("deep")

        # DEEP requires 4 search quota -> degrades to standard or quick
        self.assertIn(eff_depth, ["standard", "quick"])
        self.assertTrue(len(warnings) > 0)
        self.assertTrue(any("reduced" in w.lower() or "quota" in w.lower() for w in warnings))

    def test_test9_latency_budget_approached_stops_optional_retrieval(self):
        """
        TEST 9: When elapsed time approaches latency budget, search stops early with usable evidence.
        """
        scored_sources = [
            {"title": "Paper 1", "url": "https://nature.com/art1", "domain": "nature.com", "score": 85.0, "source_type": "academic", "cluster_id": "C1"},
            {"title": "Paper 2", "url": "https://sciencedirect.com/art2", "domain": "sciencedirect.com", "score": 80.0, "source_type": "academic", "cluster_id": "C2"},
            {"title": "Report 3", "url": "https://energy.gov/art3", "domain": "energy.gov", "score": 75.0, "source_type": "official", "cluster_id": "C3"}
        ]

        # 70 seconds elapsed against an 85s budget (> 75% threshold)
        suff = self.engine.evaluate_evidence_sufficiency(
            scored_sources=scored_sources,
            depth="standard",
            elapsed_time=70.0,
            latency_budget=85.0
        )

        self.assertTrue(suff["sufficient"])
        self.assertTrue(any("latency" in r.lower() or "budget" in r.lower() for r in suff["reasons"]))


if __name__ == "__main__":
    unittest.main()
