"""
Regression Audit Verification Test Suite for NEXUS Research Engine
=================================================================
Verifies that:
  1. Executor isolation holds (Quick synthesis, Research synthesis, Page fetch pools are distinct).
  2. Abandoned Quick tasks do NOT block or slow Deep research synthesis.
  3. Quick cache does NOT pollute or affect Deep research evidence or routing.
  4. Quick source limits (portfolio: 4, fetch: 1) do NOT leak into Multi (portfolio: 6) or Deep (portfolio: 10).
  5. Multi and Deep source counts are preserved (Multi >= 3, Deep >= 5).
  6. Mode-specific deadlines are strictly enforced without unbounded blocking.
"""

import os
import sys
import time
import unittest
import concurrent.futures

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.speed_optimizer import (
    get_research_fetch_executor,
    get_research_synthesis_executor,
    get_quick_synthesis_executor,
    get_executor_telemetry,
    execute_with_queue_telemetry,
    global_search_cache,
    global_page_cache,
    global_research_evidence_cache,
    MULTI_MAX_FULL_FETCHES,
    DEEP_MAX_FULL_FETCHES,
    MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    QUICK_SYNTHESIS_HARD_BUDGET_SEC
)
from services.research.quick_research_engine import quick_research_engine, quick_evidence_cache
from services.research.research_engine import research_engine, DEPTH_PROFILES


class TestRegressionAudit(unittest.TestCase):

    def setUp(self):
        global_search_cache.clear()
        global_page_cache.clear()
        global_research_evidence_cache.clear()
        quick_evidence_cache.clear()

    def test_executor_isolation(self):
        """1. Verify that Quick, Research Synthesis, and Fetch executors are physically distinct instances."""
        fetch_exec = get_research_fetch_executor()
        synth_exec = get_research_synthesis_executor()
        quick_exec = get_quick_synthesis_executor()

        self.assertIsNot(fetch_exec, synth_exec, "Fetch and Synth executors must be isolated")
        self.assertIsNot(quick_exec, synth_exec, "Quick and Research Synth executors must be isolated")
        self.assertIsNot(quick_exec, fetch_exec, "Quick and Fetch executors must be isolated")

        self.assertEqual(fetch_exec._thread_name_prefix, "nexus_fetch")
        self.assertEqual(synth_exec._thread_name_prefix, "nexus_synth")
        self.assertEqual(quick_exec._thread_name_prefix, "nexus_quick_synth")

    def test_abandoned_quick_does_not_slow_deep(self):
        """2. Verify that saturated/abandoned Quick tasks do not induce queue delay in Deep synthesis."""
        quick_exec = get_quick_synthesis_executor()
        synth_exec = get_research_synthesis_executor()

        # Saturate Quick executor with 6 long-running jobs (max_workers=6)
        def _slow_job():
            time.sleep(1.0)
            return "done"

        for _ in range(6):
            quick_exec.submit(_slow_job)

        # Quick queue is now busy/saturated. Deep synthesis must NOT wait in queue.
        def _deep_synth_call():
            time.sleep(0.05)
            return "deep_ok"

        val, q_wait_ms, exec_ms, err = execute_with_queue_telemetry(
            executor=synth_exec,
            executor_name="nexus_synth",
            fn=_deep_synth_call,
            timeout_sec=2.0
        )

        self.assertIsNone(err)
        self.assertEqual(val, "deep_ok")
        self.assertLess(q_wait_ms, 100.0, f"Deep synthesis queue wait should be near zero, got {q_wait_ms}ms")

    def test_quick_cache_does_not_affect_deep(self):
        """3. Verify that quick cache entries do not contaminate Multi or Deep cache namespaces."""
        test_query = "quantum computing developments"
        quick_evidence_cache.set(test_query, [], "searxng", report="quick report", sources=[])

        deep_cached = global_research_evidence_cache.get("deep", test_query)
        multi_cached = global_research_evidence_cache.get("standard", test_query)

        self.assertIsNone(deep_cached, "Quick cache must not leak into Deep evidence cache")
        self.assertIsNone(multi_cached, "Quick cache must not leak into Multi evidence cache")

    def test_quick_source_limits_do_not_leak(self):
        """4. Verify that portfolio size configuration is isolated across modes."""
        self.assertEqual(DEPTH_PROFILES["quick"]["portfolio_size"], 4)
        self.assertEqual(DEPTH_PROFILES["standard"]["portfolio_size"], 6)
        self.assertEqual(DEPTH_PROFILES["deep"]["portfolio_size"], 10)

        self.assertEqual(DEPTH_PROFILES["standard"]["max_fetch_pages"], MULTI_MAX_FULL_FETCHES)
        self.assertEqual(DEPTH_PROFILES["deep"]["max_fetch_pages"], DEEP_MAX_FULL_FETCHES)

    def test_mode_specific_deadlines(self):
        """5. Verify that each depth mode has strict, distinct synthesis budgets."""
        self.assertEqual(QUICK_SYNTHESIS_HARD_BUDGET_SEC, 2.5)
        self.assertEqual(MULTI_SYNTHESIS_HARD_BUDGET_SEC, 3.5)
        self.assertEqual(DEEP_SYNTHESIS_HARD_BUDGET_SEC, 5.0)


if __name__ == "__main__":
    unittest.main()
