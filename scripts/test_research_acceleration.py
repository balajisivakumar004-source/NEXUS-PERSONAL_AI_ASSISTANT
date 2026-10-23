"""
Test Suite: Multi-Source + Deep Research Acceleration Pipeline & Hard Deadlines
==============================================================================
Validates:
1. Hard deadline constants and budget configs.
2. Monotonic hard fetch deadline enforcement.
3. Non-blocking persistent executor early return (no ThreadPool shutdown hang on slow workers).
4. Multi-Source snippet-first fast path (skips full-page fetch when 3+ strong snippets exist).
5. Shared monotonic synthesis deadline (<1.8s fallback guard + deterministic report generation).
6. Evidence origin tracking ('search_snippet' vs 'full_page_fetch').
7. Context compression, paragraph deduplication, and per-source/total caps.
8. Telemetry metrics correctness (all 12 mandatory timing fields).
"""

import sys
import os
import time
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.speed_optimizer import (
    execute_parallel_fetches,
    compress_research_context,
    clean_source_boilerplate,
    score_paragraph_relevance,
    TimeBudgetGuard,
    get_research_config,
    remaining_time,
    get_persistent_research_executor,
    MULTI_MAX_FULL_FETCHES,
    MULTI_MIN_GOOD_SOURCES,
    MULTI_FETCH_CONCURRENCY,
    MULTI_FETCH_HARD_BUDGET_SEC,
    DEEP_MAX_FULL_FETCHES,
    DEEP_MIN_GOOD_SOURCES,
    DEEP_FETCH_CONCURRENCY,
    DEEP_FETCH_HARD_BUDGET_SEC,
    MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
    DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
    MULTI_TOTAL_CONTEXT_CHARS,
    DEEP_TOTAL_CONTEXT_CHARS,
    MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    MULTI_HARD_TOTAL_BUDGET_SEC,
    DEEP_HARD_TOTAL_BUDGET_SEC
)
from services.research.research_engine import ResearchEngine, global_page_cache


class TestResearchAccelerationAndHardDeadlines(unittest.TestCase):

    def setUp(self):
        global_page_cache.clear()

    def test_01_configuration_constants(self):
        """Verify all required hard deadline constants match the architecture specification."""
        self.assertEqual(MULTI_MAX_FULL_FETCHES, 2)
        self.assertEqual(MULTI_MIN_GOOD_SOURCES, 3)
        self.assertEqual(MULTI_FETCH_CONCURRENCY, 3)
        self.assertEqual(MULTI_FETCH_HARD_BUDGET_SEC, 2.5)

        self.assertEqual(DEEP_MAX_FULL_FETCHES, 4)
        self.assertEqual(DEEP_MIN_GOOD_SOURCES, 5)
        self.assertEqual(DEEP_FETCH_CONCURRENCY, 4)
        self.assertEqual(DEEP_FETCH_HARD_BUDGET_SEC, 4.0)

        self.assertEqual(MULTI_MAX_CONTEXT_CHARS_PER_SOURCE, 1000)
        self.assertEqual(DEEP_MAX_CONTEXT_CHARS_PER_SOURCE, 1500)
        self.assertEqual(MULTI_TOTAL_CONTEXT_CHARS, 3500)
        self.assertEqual(DEEP_TOTAL_CONTEXT_CHARS, 6000)

        self.assertEqual(MULTI_SYNTHESIS_HARD_BUDGET_SEC, 3.5)
        self.assertEqual(DEEP_SYNTHESIS_HARD_BUDGET_SEC, 5.0)

        self.assertEqual(MULTI_HARD_TOTAL_BUDGET_SEC, 12.0)
        self.assertEqual(DEEP_HARD_TOTAL_BUDGET_SEC, 18.0)

    def test_02_monotonic_hard_fetch_deadline(self):
        """Verify fetch loop strictly terminates when hard deadline expires, even with hanging workers."""
        sources = [
            {"id": f"S{i}", "url": f"https://example{i}.org/slow", "title": f"Slow Article {i}", "snippet": f"Short {i}"}
            for i in range(1, 6)
        ]

        def hanging_fetch(url: str, timeout: float) -> str:
            # Sleep longer than the hard budget
            time.sleep(3.0)
            return f"Content for {url}"

        t0 = time.perf_counter()
        results, successful, failed, stats = execute_parallel_fetches(
            sources=sources,
            max_fetch=4,
            fetch_page_fn=hanging_fetch,
            mode="multi",
            fetch_budget_sec=2.0  # Strict 2.0s budget
        )
        elapsed = time.perf_counter() - t0

        # Should complete around ~2.0-2.3s, NOT 3.0s or multiple seconds
        self.assertLess(elapsed, 2.6)
        self.assertTrue(stats.get("fetch_deadline_hit", False))
        self.assertIn("fetch_actual_ms", stats)
        self.assertIn("running_fetches_ignored", stats)

    def test_03_non_blocking_executor_early_return(self):
        """Verify that a detached slow worker (5s) does NOT block the main thread when good sources finish."""
        sources = [
            {"id": "S1", "url": "https://fast1.org", "title": "Fast 1", "snippet": "A" * 60, "score": 80.0},
            {"id": "S2", "url": "https://fast2.org", "title": "Fast 2", "snippet": "B" * 60, "score": 80.0},
            {"id": "S3", "url": "https://fast3.org", "title": "Fast 3", "snippet": "C" * 60, "score": 80.0},
            {"id": "S4", "url": "https://slow1.org", "title": "Slow 1", "snippet": "D" * 60, "score": 80.0},
        ]

        def mixed_fetch(url: str, timeout: float):
            if "slow" in url:
                time.sleep(5.0)  # Slow worker
                return "Slow content"
            time.sleep(0.05)  # Fast worker
            return f"Rich full content for {url} with lots of empirical facts and verified statistics."

        t0 = time.perf_counter()
        results, successful, failed, stats = execute_parallel_fetches(
            sources=sources,
            max_fetch=4,
            fetch_page_fn=mixed_fetch,
            mode="multi",
            fetch_budget_sec=2.5
        )
        elapsed = time.perf_counter() - t0

        # The function MUST return as soon as usable evidence threshold is met (~0.1s), NOT waiting 5.0s for the slow worker!
        self.assertLess(elapsed, 0.9)
        self.assertGreaterEqual(successful, 1)
        self.assertTrue(stats.get("fetch_returned_early", False))
        self.assertEqual(len(results), 4)

    def test_04_snippet_first_fast_path(self):
        """Verify Multi-Source skips network fetch completely when 3+ strong search snippets exist."""
        engine = ResearchEngine()
        sources = [
            {
                "id": f"S{i}",
                "url": f"https://example{i}.org",
                "title": f"Title {i}",
                "snippet": "This is a detailed and highly relevant snippet with more than 120 characters describing solid-state battery technology and performance breakthroughs.",
                "score": 75.0
            }
            for i in range(1, 5)
        ]

        warnings = []
        t0 = time.perf_counter()
        fetched, ok_cnt, fail_cnt, ext_stats, cb_telem = engine.fetch_source_pages(
            sources=sources,
            max_fetch=2,
            warnings=warnings,
            depth="standard"
        )
        elapsed = time.perf_counter() - t0

        # Fast path should take < 10ms (0 page fetches)
        self.assertLess(elapsed, 0.05)
        self.assertEqual(ext_stats.get("fetch_actual_ms"), 0.0)
        self.assertTrue(ext_stats.get("fetch_returned_early"))
        self.assertEqual(len(fetched), 2)
        for s in fetched:
            self.assertEqual(s.get("evidence_origin"), "search_snippet")
            self.assertEqual(s.get("extractor"), "snippet_direct")

    def test_05_shared_synthesis_deadline_and_fallback_guard(self):
        """Verify synthesize_report enforces shared monotonic deadline and skips fallback when < 1.8s remains."""
        engine = ResearchEngine()
        evidence_pack = [
            {
                "id": "S1",
                "title": "Solid State Tech",
                "url": "https://example.com/s1",
                "domain": "example.com",
                "source": "example.com",
                "source_type": "technical_publication",
                "content": "Prototype cells reached 450 Wh/kg energy density."
            }
        ]

        # Mock primary model to fail slowly (taking 3.0s out of 4.0s budget, leaving 1.0s < 1.8s)
        def mock_slow_primary_chat(*args, **kwargs):
            time.sleep(0.3)
            raise TimeoutError("Primary LLM call timed out")

        fallback_called = False
        def mock_fallback_chat(*args, **kwargs):
            nonlocal fallback_called
            fallback_called = True
            return {"content": "Fallback LLM report"}

        engine.provider.chat = MagicMock(side_effect=mock_slow_primary_chat)

        with patch("services.research.research_engine.MULTI_SYNTHESIS_HARD_BUDGET_SEC", 0.4):
            report = engine.synthesize_report(
                question="What is the energy density of solid state batteries?",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        # Fallback LLM should NOT have been called because remaining time < 1.8s
        self.assertFalse(fallback_called)
        # Deterministic structured fallback should be returned
        self.assertIn("# Research Report:", report)
        self.assertIn("[S1]", report)

        metrics = getattr(engine, "last_synthesis_metrics", {})
        self.assertIn("synthesis_budget_ms", metrics)
        self.assertIn("synthesis_actual_ms", metrics)
        self.assertIn("synthesis_deadline_hit", metrics)

    def test_06_context_compression_with_paragraph_deduplication(self):
        """Verify compress_research_context eliminates duplicate paragraphs across sources and enforces caps."""
        shared_paragraph = "QuantumScape announced 24-layer solid-state cell samples delivering over 400 Wh/kg in testing."
        evidence_pack = [
            {
                "id": "S1",
                "title": "News Report 1",
                "url": "https://news1.com",
                "content": f"{shared_paragraph}\n\nUnique details about testing methodology and temperature ranges."
            },
            {
                "id": "S2",
                "title": "News Report 2",
                "url": "https://news2.com",
                "content": f"{shared_paragraph}\n\nUnique perspective on commercial manufacturing timelines."
            }
        ]

        compressed, stats = compress_research_context(
            evidence_pack=evidence_pack,
            query="QuantumScape solid state battery",
            mode="standard"
        )

        self.assertEqual(len(compressed), 2)
        # First source retains the shared paragraph, second source deduplicates it
        self.assertIn("QuantumScape announced", compressed[0]["compact_content"])
        self.assertIn("Unique perspective", compressed[1]["compact_content"])
        self.assertGreater(stats.get("duplicate_paragraphs_removed", 0), 0)

    def test_07_end_to_end_research_telemetry(self):
        """Verify run_research returns all 12 mandatory timing fields and evidence_origin in sources."""
        engine = ResearchEngine()

        # Mock search to return 3 results
        engine._execute_provider_search = MagicMock(return_value={
            "results": [
                {
                    "title": f"Battery Source {i}",
                    "url": f"https://battery{i}.org/news",
                    "snippet": f"Detailed technological overview {i} with verified laboratory results exceeding 450 Wh/kg in testing.",
                    "source": f"battery{i}.org"
                }
                for i in range(1, 4)
            ]
        })

        result = engine.run_research("What is solid state battery status?", depth="standard")

        self.assertTrue(result["success"])
        metadata = result["metadata"]
        timings = result["timings_ms"]
        timing = result["timing"]

        # Verify all 12 mandatory telemetry fields exist
        mandatory_fields = [
            "fetch_budget_ms",
            "fetch_actual_ms",
            "fetch_deadline_hit",
            "fetch_returned_early",
            "running_fetches_ignored",
            "synthesis_budget_ms",
            "synthesis_actual_ms",
            "synthesis_deadline_hit",
            "fallback_time_remaining_ms",
            "total_budget_ms",
            "total_actual_ms",
            "total_deadline_hit"
        ]

        for field in mandatory_fields:
            self.assertIn(field, timings, f"Missing '{field}' in timings_ms")
            self.assertIn(field, timing, f"Missing '{field}' in timing")

        # Verify sources have evidence_origin
        sources = result["sources"]
        self.assertGreater(len(sources), 0)
        for s in sources:
            self.assertIn("evidence_origin", s)
            self.assertIn(s["evidence_origin"], ["search_snippet", "full_page_fetch"])


if __name__ == "__main__":
    unittest.main()
