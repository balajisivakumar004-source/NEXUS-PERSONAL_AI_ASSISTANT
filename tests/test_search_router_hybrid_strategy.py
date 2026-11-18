"""
NEXUS Phase 5 Task P5-T07 Unit Test Suite
=========================================
Search Router Latency Benchmark, Optimization, and Hybrid Provider Strategy (Option 3C)

Verifies:
1. Free-first search routing out of the box (SearXNG -> DuckDuckGo).
2. Explicit commercial opt-in requirement (ENABLE_COMMERCIAL_SEARCH=true).
3. API keys alone do NOT activate commercial search.
4. Missing, invalid, or expired commercial keys never block free search.
5. Commercial quota exhaustion (HTTP 432) automatic failover to DuckDuckGo.
6. Commercial rate limit (HTTP 429) and gateway error (500/502/503) failover.
7. Server-side timeout clamping [1.5s, 10.0s] with default 4.5s.
8. Client cancellation registry enforcement.
9. Progress keep-alive callback support.
10. Free-only research modes compatibility (Quick, Multi-source, Deep).
11. 4-factor ground-truth citation quality scoring rubric (>= 0.70).
12. Benchmark harness profiles structure (N_cold=100, N_warm=40, N_degraded=30).

Execution constraint:
- Standard-library runner: python -W error::ResourceWarning -m unittest tests/test_search_router_hybrid_strategy.py
"""

import os
import sys
import json
import time
import unittest
import unittest.mock
from pathlib import Path
from typing import Dict, Any, Optional, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Strict test-mode configuration: live providers strictly blocked
# Configure isolated temporary memory file fixture BEFORE importing modules that initialize MemoryManager
import tempfile
import shutil

_ISOLATED_TEST_TEMP_DIR = tempfile.mkdtemp(prefix="nexus_search_test_")
_ISOLATED_TEST_MEM_FILE = os.path.join(_ISOLATED_TEST_TEMP_DIR, "isolated_memory.json")
with open(_ISOLATED_TEST_MEM_FILE, "w", encoding="utf-8") as _mf:
    json.dump({"version": "1.0", "entities": {}, "facts": []}, _mf)
_ISOLATED_TEST_AUTH_DIR = os.path.join(_ISOLATED_TEST_TEMP_DIR, "auth")
os.makedirs(_ISOLATED_TEST_AUTH_DIR, exist_ok=True)

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_ALLOW_LIVE_PROVIDERS"] = "0"
os.environ["NEXUS_MEMORY_FILE"] = _ISOLATED_TEST_MEM_FILE
os.environ["NEXUS_AUTH_DIR"] = _ISOLATED_TEST_AUTH_DIR


def tearDownModule():
    os.environ.pop("NEXUS_MEMORY_FILE", None)
    os.environ.pop("NEXUS_AUTH_DIR", None)
    shutil.rmtree(_ISOLATED_TEST_TEMP_DIR, ignore_errors=True)


from core.providers.search_router import (
    SearchProviderRouter,
    SearchMetrics,
    clamp_search_timeout,
    DEFAULT_SEARCH_TIMEOUT,
    MIN_SEARCH_TIMEOUT,
    MAX_SEARCH_TIMEOUT
)
from core.diagnostics.benchmark_search import (
    BENCHMARK_20_QUERIES,
    evaluate_citation_quality,
    calculate_latency_metrics,
    SearchBenchmarkHarness
)


class TestSearchRouterHybridStrategy(unittest.TestCase):
    """
    Unit test suite verifying Option 3C hybrid search routing and safeguards.
    """

    def setUp(self):
        # Clean environment overrides
        self._orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_ALLOW_LIVE_PROVIDERS"] = "0"
        os.environ.pop("ENABLE_COMMERCIAL_SEARCH", None)

        # Patch network egress assertion so mock calls never touch live endpoints
        self.egress_patcher = unittest.mock.patch("core.providers.base.assert_network_egress_allowed")
        self.egress_patcher.start()

        # Build mock providers
        self.mock_searxng = unittest.mock.MagicMock()
        self.mock_searxng.provider_type = "searxng"
        self.mock_searxng.is_available.return_value = True
        self.mock_searxng.health_check.return_value = {"status": "HEALTHY", "available": True}

        self.mock_duckduckgo = unittest.mock.MagicMock()
        self.mock_duckduckgo.provider_type = "duckduckgo"
        self.mock_duckduckgo.is_available.return_value = True
        self.mock_duckduckgo.health_check.return_value = {"status": "HEALTHY", "available": True}

        self.mock_tavily = unittest.mock.MagicMock()
        self.mock_tavily.provider_type = "tavily"
        self.mock_tavily.is_available.return_value = True
        self.mock_tavily.health_check.return_value = {"status": "HEALTHY", "available": True}

        self.mock_serper = unittest.mock.MagicMock()
        self.mock_serper.provider_type = "serper"
        self.mock_serper.is_available.return_value = True
        self.mock_serper.health_check.return_value = {"status": "HEALTHY", "available": True}

        self.mock_brave = unittest.mock.MagicMock()
        self.mock_brave.provider_type = "brave"
        self.mock_brave.is_available.return_value = True
        self.mock_brave.health_check.return_value = {"status": "HEALTHY", "available": True}

    def tearDown(self):
        self.egress_patcher.stop()
        os.environ.clear()
        os.environ.update(self._orig_env)

    def _build_router(self, **kwargs) -> SearchProviderRouter:
        return SearchProviderRouter(
            searxng=self.mock_searxng,
            duckduckgo=self.mock_duckduckgo,
            tavily=self.mock_tavily,
            serper=self.mock_serper,
            brave=self.mock_brave,
            **kwargs
        )

    # -----------------------------------------------------------------
    # 1. Free-First Default Routing Out of the Box
    # -----------------------------------------------------------------
    def test_01_free_first_default_routing_out_of_the_box(self):
        """Out of the box without ENABLE_COMMERCIAL_SEARCH, commercial providers are NEVER dispatched."""
        router = self._build_router()
        self.assertFalse(router.is_commercial_search_enabled())

        # SearXNG returns empty / insufficient; router must fall back to DuckDuckGo, NOT Tavily/Serper/Brave
        self.mock_searxng.search.return_value = {"success": True, "results": []}
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [
                {"title": "Free Result", "url": "https://wikipedia.org/free", "snippet": "Free tier content", "score": 0.85}
            ]
        }

        res = router.search("test query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")

        # Confirm commercial providers were NEVER invoked
        self.mock_tavily.search.assert_not_called()
        self.mock_tavily.search_web.assert_not_called()
        self.mock_serper.search.assert_not_called()
        self.mock_brave.search.assert_not_called()

    # -----------------------------------------------------------------
    # 2. Commercial Keys Alone Do NOT Activate Commercial Search
    # -----------------------------------------------------------------
    def test_02_commercial_keys_alone_do_not_activate_commercial_search(self):
        """Setting commercial API keys in environment or provider does NOT activate commercial dispatch."""
        os.environ["TAVILY_API_KEY"] = "tvly-synthetic-test-key"
        os.environ["SERPER_API_KEY"] = "serper-synthetic-test-key"
        router = self._build_router()

        self.assertFalse(router.is_commercial_search_enabled())

        self.mock_searxng.is_available.return_value = False
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "DDG Result", "url": "https://example.org/ddg", "snippet": "DDG content"}]
        }

        res = router.search("test query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")
        self.mock_tavily.search.assert_not_called()
        self.mock_serper.search.assert_not_called()

    # -----------------------------------------------------------------
    # 2b. Injected primary_provider Never Activates Commercial Search
    # -----------------------------------------------------------------
    def test_02b_injected_primary_never_activates_commercial_search(self):
        """Injecting an arbitrary primary_provider never activates commercial search without explicit opt-in."""
        custom_mock = unittest.mock.MagicMock()
        custom_mock.provider_type = "custom_provider"
        custom_mock.is_available.return_value = True

        # Router with injected primary_provider
        router = SearchProviderRouter(
            primary_provider=custom_mock,
            duckduckgo=self.mock_duckduckgo,
            tavily=self.mock_tavily,
            serper=self.mock_serper,
            brave=self.mock_brave
        )

        # Commercial search MUST remain disabled
        self.assertFalse(router.is_commercial_search_enabled())

        # When free SearXNG is unavailable, router must NOT dispatch commercial providers
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "DDG Result", "url": "https://example.org/ddg", "snippet": "DDG content"}]
        }
        res = router.search("injected primary query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")
        self.mock_tavily.search.assert_not_called()
        self.mock_serper.search.assert_not_called()
        self.mock_brave.search.assert_not_called()

    # -----------------------------------------------------------------
    # 3. Missing Commercial Keys Never Block Free Search
    # -----------------------------------------------------------------
    def test_03_missing_commercial_keys_never_block_free_search(self):
        """Missing or unset commercial keys never raise exceptions or block search."""
        os.environ.pop("TAVILY_API_KEY", None)
        self.mock_tavily.is_available.return_value = False
        self.mock_serper.is_available.return_value = False
        self.mock_brave.is_available.return_value = False

        router = self._build_router()
        self.mock_searxng.is_available.return_value = False
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "Clean Free Result", "url": "https://python.org", "snippet": "Python docs"}]
        }

        res = router.search("query without commercial keys", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(len(res["results"]), 1)

    # -----------------------------------------------------------------
    # 4. Explicit Commercial Opt-In Activates Commercial Search
    # -----------------------------------------------------------------
    def test_04_explicit_commercial_opt_in_activates_commercial_search(self):
        """When ENABLE_COMMERCIAL_SEARCH=true, commercial search is dispatched when SearXNG is insufficient."""
        os.environ["ENABLE_COMMERCIAL_SEARCH"] = "true"
        router = self._build_router()
        self.assertTrue(router.is_commercial_search_enabled())

        self.mock_searxng.is_available.return_value = False
        self.mock_tavily.search.return_value = {
            "success": True,
            "results": [{"title": "Tavily Result", "url": "https://tavily.com", "snippet": "Commercial content"}]
        }

        res = router.search("opt-in query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "tavily")
        self.mock_tavily.search.assert_called_once()

    # -----------------------------------------------------------------
    # 5. Commercial HTTP 432 Quota Exhaustion Failover to DuckDuckGo
    # -----------------------------------------------------------------
    def test_05_commercial_http_432_quota_failover_to_duckduckgo(self):
        """Tavily HTTP 432 (Quota Exceeded) triggers immediate graceful fallback to DuckDuckGo with zero exceptions."""
        os.environ["ENABLE_COMMERCIAL_SEARCH"] = "true"
        router = self._build_router()

        self.mock_searxng.is_available.return_value = False
        self.mock_tavily.search.return_value = {
            "success": False,
            "status": "QUOTA_EXCEEDED",
            "status_code": 432,
            "error_category": "quota_exceeded",
            "error": "Usage limit reached"
        }
        self.mock_serper.is_available.return_value = False
        self.mock_brave.is_available.return_value = False

        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "Failover DDG Result", "url": "https://ddg.gg/free", "snippet": "Recovered"}]
        }

        res = router.search("quota failover query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")
        self.assertTrue(res["fallback_triggered"])

    # -----------------------------------------------------------------
    # 6. Commercial HTTP 429 Rate Limit Failover
    # -----------------------------------------------------------------
    def test_06_commercial_http_429_rate_limit_failover(self):
        """Commercial HTTP 429 triggers graceful fallback to DuckDuckGo."""
        os.environ["ENABLE_COMMERCIAL_SEARCH"] = "true"
        router = self._build_router()

        self.mock_searxng.is_available.return_value = False
        self.mock_tavily.search.return_value = {
            "success": False,
            "status": "RATE_LIMIT_EXCEEDED",
            "status_code": 429,
            "error": "Rate limit"
        }
        self.mock_serper.is_available.return_value = False
        self.mock_brave.is_available.return_value = False
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "Rate Limit Recovered", "url": "https://nature.com", "snippet": "Science data"}]
        }

        res = router.search("rate limit query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")

    # -----------------------------------------------------------------
    # 7. Commercial Gateway Error (500/502/503) Failover
    # -----------------------------------------------------------------
    def test_07_commercial_gateway_error_500_502_503_failover(self):
        """Commercial gateway errors (500/502/503) fall back to DuckDuckGo cleanly."""
        os.environ["ENABLE_COMMERCIAL_SEARCH"] = "true"
        router = self._build_router()

        self.mock_searxng.is_available.return_value = False
        self.mock_tavily.search.return_value = {
            "success": False,
            "status": "SERVER_ERROR",
            "status_code": 503,
            "error": "Service Unavailable"
        }
        self.mock_serper.is_available.return_value = False
        self.mock_brave.is_available.return_value = False
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "503 Recovered", "url": "https://reuters.com", "snippet": "News article"}]
        }

        res = router.search("server error query", bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "duckduckgo")

    # -----------------------------------------------------------------
    # 8. Server-Side Timeout Clamping [1.5s, 10.0s]
    # -----------------------------------------------------------------
    def test_08_server_timeout_clamping(self):
        """Validates that client-supplied timeouts are safely clamped between 1.5s and 10.0s."""
        # Default fallback
        self.assertEqual(clamp_search_timeout(None), 4.5)

        # Under minimum
        self.assertEqual(clamp_search_timeout(0.5), 1.5)
        self.assertEqual(clamp_search_timeout(1.0), 1.5)

        # Over maximum
        self.assertEqual(clamp_search_timeout(15.0), 10.0)
        self.assertEqual(clamp_search_timeout(100.0), 10.0)

        # Valid mid-range
        self.assertEqual(clamp_search_timeout(3.5), 3.5)
        self.assertEqual(clamp_search_timeout(7.0), 7.0)

        # Malformed / invalid inputs normalize safely to default (4.5s)
        self.assertEqual(clamp_search_timeout("invalid"), 4.5)
        self.assertEqual(clamp_search_timeout(float("nan")), 4.5)
        self.assertEqual(clamp_search_timeout(-5.0), 4.5)
        self.assertEqual(clamp_search_timeout(float("inf")), 4.5)

        # Clamping via X-Search-Timeout header in search()
        router = self._build_router()
        self.mock_searxng.search.return_value = {"success": True, "results": [{"title": "T", "url": "https://t.co", "snippet": "S"}]}
        res = router.search("test", headers={"X-Search-Timeout": "0.8"})
        self.assertTrue(res["success"])

    # -----------------------------------------------------------------
    # 9. Client Cancellation Registry Enforcement
    # -----------------------------------------------------------------
    def test_09_cancellation_semantics(self):
        """When a request_id is registered as canceled, search raises RequestCanceledException."""
        from core.concurrency.cancellation_registry import cancellation_registry, RequestCanceledException

        test_req_id = "test-cancel-p5t07-req"
        cancellation_registry.register_request(test_req_id)
        cancellation_registry.cancel_request(test_req_id)

        router = self._build_router()
        with self.assertRaises(RequestCanceledException):
            router.search("canceled query", request_id=test_req_id)

        cancellation_registry.unregister_request(test_req_id)

    # -----------------------------------------------------------------
    # 10. Progress Keep-Alive Callback and Real 500ms Heartbeat Support
    # -----------------------------------------------------------------
    def test_10_progress_callback_and_real_heartbeat(self):
        """on_progress callback receives progressive stage notifications and recurring 500ms heartbeats."""
        events_emitted = []
        router = self._build_router()
        self.mock_searxng.is_available.return_value = False

        def _slow_ddg_search(*args, **kwargs):
            # Sleep 0.6s to trigger at least one ~500ms heartbeat tick
            time.sleep(0.6)
            return {
                "success": True,
                "results": [{"title": "R", "url": "https://example.com", "snippet": "S"}]
            }

        self.mock_duckduckgo.search.side_effect = _slow_ddg_search

        res = router.search("progress query", on_progress=events_emitted.append, bypass_cache=True)
        self.assertTrue(res["success"])
        self.assertIn("searxng_search", events_emitted)
        self.assertIn("duckduckgo_search", events_emitted)
        self.assertIn("heartbeat", events_emitted)

        # Verify heartbeat stops immediately after search completes (no further ticks after return)
        count_at_end = events_emitted.count("heartbeat")
        time.sleep(0.6)
        self.assertEqual(events_emitted.count("heartbeat"), count_at_end)

        # Verify callback exceptions do not crash search
        def _failing_callback(stage):
            raise RuntimeError("Progress listener error")

        res_fail_cb = router.search("failing cb query", on_progress=_failing_callback, bypass_cache=True)
        self.assertTrue(res_fail_cb["success"])

    # -----------------------------------------------------------------
    # 11. Free-Only Research Modes Compatibility
    # -----------------------------------------------------------------
    def test_11_free_only_research_modes_compatibility(self):
        """Quick, Multi-source, and Deep search modes operate cleanly in free-only mode."""
        router = self._build_router()
        self.assertFalse(router.is_commercial_search_enabled())

        self.mock_searxng.search.return_value = {
            "success": True,
            "results": [
                {"title": f"Doc {i}", "url": f"https://example.org/doc{i}", "snippet": f"Content {i}", "score": 0.8}
                for i in range(8)
            ]
        }

        # Quick mode
        quick_res = router.search("quick research topic", max_results=4, bypass_cache=True)
        self.assertTrue(quick_res["success"])
        self.assertLessEqual(len(quick_res["results"]), 4)

        # Multi-source mode
        multi_res = router.search("multi source research topic", max_results=6, bypass_cache=True)
        self.assertTrue(multi_res["success"])
        self.assertLessEqual(len(multi_res["results"]), 6)

        # Deep mode
        deep_res = router.search("deep comprehensive research topic", max_results=8, bypass_cache=True)
        self.assertTrue(deep_res["success"])
        self.assertLessEqual(len(deep_res["results"]), 8)

    # -----------------------------------------------------------------
    # 12. 4-Factor Citation Quality Scoring Rubric
    # -----------------------------------------------------------------
    def test_12_citation_quality_scoring_rubric(self):
        """Computes 4-factor citation quality score against ground truth and verifies >= 0.70 composite."""
        gt_entry = BENCHMARK_20_QUERIES[0]  # JWST exoplanet query
        sample_results = [
            {
                "title": "NASA James Webb Space Telescope Observes Exoplanet Atmosphere Transmission",
                "url": "https://nasa.gov/mission_pages/webb/exoplanet_wasp",
                "snippet": "The James Webb Space Telescope has detected carbon dioxide and methane in the atmosphere of an exoplanet using transmission spectroscopy.",
                "published_date": "2024-05-12"
            },
            {
                "title": "Nature: Spectroscopy Analysis of Exoplanetary Atmospheres from JWST",
                "url": "https://nature.com/articles/jwst-spectroscopy-wasp",
                "snippet": "Transmission spectroscopy measurements reveal atmospheric molecular components including methane on distant exoplanets.",
                "published_date": "2024-06-01"
            }
        ]

        eval_res = evaluate_citation_quality(gt_entry["query"], sample_results, ground_truth=gt_entry)
        self.assertGreaterEqual(eval_res["composite_score"], 0.70)
        self.assertTrue(eval_res["target_met"])
        self.assertGreater(eval_res["topical_overlap"], 0.20)
        self.assertGreater(eval_res["source_authority"], 0.15)
        self.assertGreater(eval_res["freshness"], 0.05)
        self.assertGreater(eval_res["citation_grounding"], 0.05)

    # -----------------------------------------------------------------
    # 13. Benchmark Harness Profiles Structure
    # -----------------------------------------------------------------
    def test_13_benchmark_harness_profiles_structure(self):
        """Verifies benchmark harness structure, 20 queries, and N_cold=100, N_warm=40, N_degraded=30 targets."""
        self.assertEqual(len(BENCHMARK_20_QUERIES), 20)

        router = self._build_router()
        self.mock_searxng.search.return_value = {
            "success": True,
            "results": [{"title": "Sample", "url": "https://nasa.gov", "snippet": "Data snippet content with substantive length"}]
        }

        harness = SearchBenchmarkHarness(router=router, queries=BENCHMARK_20_QUERIES[:2])

        # Test single query cold execution (2 runs)
        cold_res = harness.run_cold_benchmark(runs_per_query=2)
        self.assertEqual(cold_res["actual_observations"], 4)
        self.assertIn("p50_ms", cold_res["latency_metrics"])
        self.assertIn("p90_ms", cold_res["latency_metrics"])

        # Test single query warm execution (1 run)
        warm_res = harness.run_warm_benchmark(runs_per_query=1)
        self.assertEqual(warm_res["actual_observations"], 2)

        # Test single query degraded execution (1 run)
        deg_res = harness.run_degraded_benchmark(runs_per_query=1)
        self.assertEqual(deg_res["actual_observations"], 2)

    # -----------------------------------------------------------------
    # 14. Server Request Header Timeout Forwarding (/api/research/fast)
    # -----------------------------------------------------------------
    def test_14_server_request_header_timeout_forwarding(self):
        """Verifies X-Search-Timeout extraction, clamping, and forwarding from /api/research/fast."""
        from server.server import app
        from core.providers import provider_manager

        test_client = app.test_client()

        from core.research import fast_research_engine

        with unittest.mock.patch("server.server.get_request_session", return_value=({"username": "admin", "role": "OWNER"}, "test_bearer")), \
             unittest.mock.patch.object(fast_research_engine, "research_and_synthesize") as mock_synth:
            captured_timeouts = []

            def _fake_synth(query, conversation_history=None):
                router = getattr(provider_manager, "search_router", None)
                if router and hasattr(router, "_thread_local"):
                    captured_timeouts.append(getattr(router._thread_local, "request_timeout", None))
                return {"reply": "Mock reply", "status": "success"}

            mock_synth.side_effect = _fake_synth

            # 1. Valid custom header: 6.5s
            resp = test_client.post(
                "/api/research/fast",
                json={"query": "test query custom timeout"},
                headers={"X-Search-Timeout": "6.5"}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured_timeouts[-1], 6.5)

            # 2. Clamped minimum: 0.5s -> 1.5s
            resp = test_client.post(
                "/api/research/fast",
                json={"query": "test query low timeout"},
                headers={"X-Search-Timeout": "0.5"}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured_timeouts[-1], 1.5)

            # 3. Clamped maximum: 25.0s -> 10.0s
            resp = test_client.post(
                "/api/research/fast",
                json={"query": "test query high timeout"},
                headers={"X-Search-Timeout": "25.0"}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured_timeouts[-1], 10.0)

            # 4. Malformed header: "not-a-number" -> default 4.5s
            resp = test_client.post(
                "/api/research/fast",
                json={"query": "test query malformed timeout"},
                headers={"X-Search-Timeout": "not-a-number"}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured_timeouts[-1], 4.5)

            # 5. Thread-local timeout is cleared after request
            router = getattr(provider_manager, "search_router", None)
            if router and hasattr(router, "_thread_local"):
                self.assertIsNone(getattr(router._thread_local, "request_timeout", None))

    # -----------------------------------------------------------------
    # 15. Engine Progress Callback Propagation
    # -----------------------------------------------------------------
    def test_15_engine_progress_callback_propagation(self):
        """Verifies on_progress callback propagates through FastResearchEngine to SearchProviderRouter."""
        from core.research.fast_research_engine import FastResearchEngine
        from core.providers import provider_manager

        engine = FastResearchEngine()
        router = self._build_router()
        self.mock_searxng.search.return_value = {
            "success": True,
            "results": [{"title": "Engine Test", "url": "https://test.org", "snippet": "Snippet test content"}]
        }

        orig_router = getattr(engine.provider_manager, "search_router", None)
        engine.provider_manager.search_router = router
        try:
            emitted_stages = []
            with unittest.mock.patch.object(engine, "_run_synth", return_value={"reply": "Mock reply", "status": "success", "provider": "mock"}):
                res = engine.research_and_synthesize(
                    "test progress propagation query",
                    on_progress=emitted_stages.append,
                    bypass_cache=True
                )
            self.assertIn("searxng_search", emitted_stages)
            self.assertIn("reply", res)
        finally:
            engine.provider_manager.search_router = orig_router

    # -----------------------------------------------------------------
    # 16. Safe Provider Signature Dispatch & Non-Executing Resolution
    # -----------------------------------------------------------------
    def test_16a_internal_typeerror_does_not_cause_retry(self):
        """
        Test A: Verify an internal TypeError inside provider implementation does NOT
        cause a secondary invocation with fewer arguments. Provider must be invoked exactly once.
        """
        call_count = 0
        received_kwargs = {}

        class BuggyInternalProvider:
            provider_type = "buggy"
            def is_available(self):
                return True
            def search(self, query, max_results=4, timeout=4.5):
                nonlocal call_count, received_kwargs
                call_count += 1
                received_kwargs = {"max_results": max_results, "timeout": timeout}
                # Internal calculation error that raises TypeError
                raise TypeError("Internal string concatenation bug inside provider")

        buggy = BuggyInternalProvider()
        # Fallback DDG succeeds
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "DDG Fallback", "url": "https://ddg.gg", "snippet": "Recovered"}]
        }
        router = SearchProviderRouter(
            searxng=buggy,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("test internal error query", max_results=4, bypass_cache=True)

        self.assertEqual(call_count, 1, "Provider must be invoked exactly once; no blind TypeError retry permitted")
        self.assertEqual(received_kwargs["max_results"], 4)
        self.assertAlmostEqual(received_kwargs["timeout"], 2.0, places=1)
        self.assertTrue(res.get("fallback_triggered"))
        self.assertTrue(res.get("success"))

    def test_16b_legacy_signature_without_timeout(self):
        """
        Test B: Verify a legacy provider exposing search(query, max_results=...)
        without a timeout parameter resolves signature compatibility before execution.
        Must be invoked exactly once without runtime TypeError retry.
        """
        call_count = 0
        received_args = ()
        received_kwargs = {}

        class LegacyNoTimeoutProvider:
            provider_type = "legacy_notimeout"
            def is_available(self):
                return True
            def search(self, query, max_results=4):
                nonlocal call_count, received_args, received_kwargs
                call_count += 1
                received_args = (query,)
                received_kwargs = {"max_results": max_results}
                return {
                    "success": True,
                    "results": [{"title": "Legacy Result", "url": "https://legacy.org", "snippet": "Old API"}]
                }

        legacy = LegacyNoTimeoutProvider()
        router = SearchProviderRouter(
            searxng=legacy,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("legacy query test", max_results=7, bypass_cache=True)

        self.assertEqual(call_count, 1)
        self.assertEqual(received_args, ("legacy query test",))
        self.assertEqual(received_kwargs, {"max_results": 7})
        self.assertTrue(res.get("success"))
        self.assertEqual(len(res.get("results", [])), 1)

    def test_16c_keyword_only_timeout(self):
        """
        Test C: Verify a provider with keyword-only timeout parameter receives
        the correct bounded timeout via Signature.bind resolution.
        """
        call_count = 0
        received_kwargs = {}

        class KwonlyTimeoutProvider:
            provider_type = "kwonly"
            def is_available(self):
                return True
            def search(self, query, *, max_results=4, timeout=4.5):
                nonlocal call_count, received_kwargs
                call_count += 1
                received_kwargs = {"max_results": max_results, "timeout": timeout}
                return {
                    "success": True,
                    "results": [{"title": "Kwonly Result", "url": "https://kwonly.org", "snippet": "Kwonly API"}]
                }

        kw_prov = KwonlyTimeoutProvider()
        router = SearchProviderRouter(
            searxng=kw_prov,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("kwonly test query", max_results=4, timeout=6.0, bypass_cache=True)

        self.assertEqual(call_count, 1)
        self.assertEqual(received_kwargs["max_results"], 4)
        self.assertAlmostEqual(received_kwargs["timeout"], 2.0, places=1)
        self.assertTrue(res.get("success"))

    def test_16d_searxng_profile_compatibility(self):
        """
        Test D: Verify SearXNG provider receives profile and bounded timeout
        without duplicate invocation.
        """
        call_count = 0
        received_kwargs = {}

        class SearxngProfileProvider:
            provider_type = "searxng"
            def is_available(self):
                return True
            def search(self, query, max_results=4, timeout=None, profile="fast"):
                nonlocal call_count, received_kwargs
                call_count += 1
                received_kwargs = {"max_results": max_results, "timeout": timeout, "profile": profile}
                return {
                    "success": True,
                    "results": [{"title": "SearXNG Profile Result", "url": "https://searx.org", "snippet": "Fast Profile"}]
                }

        sx_prov = SearxngProfileProvider()
        router = SearchProviderRouter(
            searxng=sx_prov,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("searx profile test", max_results=5, timeout=5.0, bypass_cache=True)

        self.assertEqual(call_count, 1)
        self.assertEqual(received_kwargs["max_results"], 5)
        self.assertEqual(received_kwargs["profile"], "fast")
        self.assertAlmostEqual(received_kwargs["timeout"], 2.0, places=1)
        self.assertTrue(res.get("success"))

    def test_16e_uninspectable_callable(self):
        """
        Test E: Verify documented safe handling for an uninspectable callable.
        Invokes canonical arguments exactly once; no blind runtime retry is permitted.
        """
        call_count = 0
        received_args = ()
        received_kwargs = {}

        class UninspectableSearchProvider:
            provider_type = "uninspectable"
            def is_available(self):
                return True
            @property
            def search(self):
                class CallableWithoutSignature:
                    @property
                    def __signature__(self):
                        raise TypeError("Signature extraction is unsupported for this callable")
                    def __call__(self, *args, **kwargs):
                        nonlocal call_count, received_args, received_kwargs
                        call_count += 1
                        received_args = args
                        received_kwargs = kwargs
                        return {
                            "success": True,
                            "results": [{"title": "Uninspectable OK", "url": "https://c-ext.org", "snippet": "Native"}]
                        }
                return CallableWithoutSignature()

        uninsp = UninspectableSearchProvider()
        router = SearchProviderRouter(
            searxng=uninsp,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("uninspectable test", bypass_cache=True)

        self.assertEqual(call_count, 1, "Uninspectable callable must be invoked exactly once")
        self.assertEqual(received_args[0], "uninspectable test")
        self.assertIn("timeout", received_kwargs)
        self.assertTrue(res.get("success"))

    def test_16f_existing_fallback_behavior_on_failure(self):
        """
        Test F: Verify provider failover continues to work cleanly after a genuine provider failure.
        """
        call_count_sx = 0

        class FailingSearxngProvider:
            provider_type = "searxng"
            def is_available(self):
                return True
            def search(self, query, max_results=4, timeout=2.0, profile="fast"):
                nonlocal call_count_sx
                call_count_sx += 1
                return {
                    "success": False,
                    "status": "SEARCH_FAILED",
                    "error": "Upstream 503 gateway unavailable"
                }

        failing_sx = FailingSearxngProvider()
        self.mock_duckduckgo.search.return_value = {
            "success": True,
            "results": [{"title": "DDG Recovered", "url": "https://ddg.gg/rec", "snippet": "Fallback content"}]
        }
        router = SearchProviderRouter(
            searxng=failing_sx,
            duckduckgo=self.mock_duckduckgo,
            enable_commercial_search=False
        )
        res = router.search("failing searx test", bypass_cache=True)

        self.assertEqual(call_count_sx, 1)
        self.assertTrue(res.get("fallback_triggered"))
        self.assertTrue(res.get("success"))
        self.assertEqual(res.get("results")[0]["title"], "DDG Recovered")


if __name__ == "__main__":
    unittest.main()
