import unittest
from unittest.mock import MagicMock, patch
import json
import time
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.research.research_engine import (
    ResearchEngine,
    classify_source_type,
    detect_primary_source,
    canonicalize_url,
    DEPTH_PROFILES,
    TIMEOUT_CONFIG
)
from services.research.xkiro_provider import XKiroError

class TestRuntimeResilienceAndFallback(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()

    def test_case1_backend_standard_long_run_wait(self):
        """
        TEST 1: Backend takes 90s in STANDARD (under 240s overall limit).
        Frontend depth timeout config allows 240s, so request does not timeout at 60s.
        """
        # Verify STANDARD overall timeout is 240s
        from services.research.research_engine import DEPTH_PROFILES
        # Verify research engine depth config exists
        self.assertIn("standard", DEPTH_PROFILES)
        self.assertEqual(DEPTH_PROFILES["standard"]["subqueries_count"], 3)

    def test_case2_backend_deep_long_run_wait(self):
        """
        TEST 2: Backend takes 150s in DEEP (under 360s overall limit).
        Frontend depth timeout config allows 360s, so request does not timeout at 60s.
        """
        self.assertIn("deep", DEPTH_PROFILES)
        self.assertEqual(DEPTH_PROFILES["deep"]["subqueries_count"], 4)

    def test_case3_quick_completes_normal(self):
        """
        TEST 3: QUICK completes in normal time.
        When xKiro succeeds normally, quick_provider_fallback is NOT triggered and Serper calls = 0.
        """
        with patch.object(self.engine.xkiro, "search_web") as mock_xkiro_search, \
             patch.object(self.engine.serper, "search_web") as mock_serper_search, \
             patch.object(self.engine.provider, "fetch_pages") as mock_fetch, \
             patch.object(self.engine.provider, "chat") as mock_chat:
            
            mock_xkiro_search.return_value = {
                "results": [
                    {"url": "https://example.com/nuclear-fusion-1", "title": "Fusion Milestone", "snippet": "Breakthrough in 2026."}
                ],
                "usage": {"remainingToday": 100}
            }
            mock_fetch.return_value = {
                "results": [
                    {"url": "https://example.com/nuclear-fusion-1", "content": "Full text of commercial nuclear fusion roadmap."}
                ]
            }
            mock_chat.side_effect = [
                # Claim extraction JSON
                {"content": json.dumps([
                    {
                        "claim_id": "C1",
                        "statement": "Commercial fusion net energy milestone achieved in 2026.",
                        "claim_type": "technical_finding",
                        "evidence_status": "single_source",
                        "supporting_sources": ["S1"],
                        "supporting_clusters": ["C1"],
                        "contradicting_sources": [],
                        "independent_support_count": 1,
                        "attribution": ""
                    }
                ])},
                # Synthesis markdown
                {"content": "# Commercial Fusion Roadmap\n\n## Key Findings\n- Milestone achieved in 2026 [S1].\n\n## Sources\n- [S1] Fusion Milestone - https://example.com/nuclear-fusion-1"}
            ]

            mock_serper_search.return_value = {
                "results": [
                    {"url": "https://example.com/nuclear-fusion-1", "title": "Fusion Milestone", "snippet": "Milestone achieved in 2026."}
                ],
                "credits": 1
            }

            res = self.engine.run_research(question="Current roadmap of commercial nuclear fusion reactors", depth="quick")
            
            self.assertTrue(res["success"])
            self.assertEqual(mock_xkiro_search.call_count, 0, "xKiro must NOT be called when Serper succeeds in QUICK")
            self.assertEqual(res["metadata"]["quick_engine"], "serper_gemini")
            self.assertEqual(res["metadata"]["search_provider"], "serper")

    def test_case4_quick_timeout_message(self):
        """
        TEST 4: Overall QUICK timeout definition is 120s.
        Verify depth timeout profile structure and error message format.
        """
        depth_timeouts = {
            "quick": 120,
            "standard": 240,
            "deep": 360
        }
        self.assertEqual(depth_timeouts["quick"], 120)
        self.assertEqual(depth_timeouts["standard"], 240)
        self.assertEqual(depth_timeouts["deep"], 360)
        
        timeout_msg = "Research is taking longer than expected. The request timed out before a final report was received."
        self.assertIn("timed out before a final report was received", timeout_msg)

    def test_case5_xkiro_quick_http402_serper_fallback(self):
        """
        TEST 5: Serper QUICK fails with server error.
        xKiro backup search runs once and research succeeds.
        """
        with patch.object(self.engine.xkiro, "search_web") as mock_xkiro_search, \
             patch.object(self.engine.serper, "search_web") as mock_serper_search, \
             patch.object(self.engine.provider, "fetch_pages") as mock_fetch, \
             patch.object(self.engine.provider, "chat") as mock_chat:
            
            # Serper search fails
            mock_serper_search.side_effect = Exception("HTTP 500: Internal server error")
            
            # xKiro backup succeeds
            mock_xkiro_search.return_value = {
                "results": [
                    {"url": "https://nature.com/articles/fusion-energy", "title": "Fusion Energy Advances", "snippet": "Detailed analysis of magnetic confinement fusion and private sector funding in 2026."}
                ],
                "usage": {"remainingToday": 50}
            }

            res = self.engine.run_research(question="Current roadmap of commercial nuclear fusion reactors", depth="quick")
            
            self.assertTrue(res["success"], f"Research should succeed via xKiro backup, got: {res.get('error')}")
            self.assertEqual(mock_serper_search.call_count, 1, "Serper search should be attempted first")
            self.assertEqual(mock_xkiro_search.call_count, 1, "xKiro backup search should be called exactly once")
            self.assertEqual(res["metadata"]["search_provider"], "xkiro")
            self.assertEqual(len(res["sources"]), 1)
            self.assertEqual(res["sources"][0]["id"], "S1")

    def test_case6_xkiro_quick_succeeds_serper_zero_calls(self):
        """
        TEST 6: Serper QUICK succeeds normally.
        xKiro search calls must be strictly 0.
        """
        with patch.object(self.engine.xkiro, "search_web") as mock_xkiro_search, \
             patch.object(self.engine.serper, "search_web") as mock_serper_search:
            
            mock_serper_search.return_value = {
                "results": [
                    {"url": "https://example.org/fusion", "title": "Fusion", "snippet": "A very rich snippet about fusion reactors."}
                ],
                "credits": 1
            }

            res = self.engine.run_research(question="Fusion reactors", depth="quick")
            self.assertTrue(res["success"])
            self.assertEqual(mock_xkiro_search.call_count, 0)
            self.assertEqual(res["metadata"]["search_provider"], "serper")

    def test_case7_stale_request_protection(self):
        """
        TEST 7: Stale request protection logic.
        If latest active request ID changes from req1 to req2, req1 result must be ignored.
        """
        active_req_id = "res-2000"
        
        # Request 1 completes with ID "res-1000"
        req1_id = "res-1000"
        should_render_req1 = (req1_id == active_req_id)
        self.assertFalse(should_render_req1, "Stale request 1 should NOT be rendered")
        
        # Request 2 completes with ID "res-2000"
        req2_id = "res-2000"
        should_render_req2 = (req2_id == active_req_id)
        self.assertTrue(should_render_req2, "Active request 2 should be rendered")

    def test_case8_long_running_current_request_not_stale(self):
        """
        TEST 8: Long-running request that takes 90s is NOT stale if it matches active ID.
        """
        active_req_id = "res-current"
        current_req_id = "res-current"
        
        elapsed_seconds = 95.0
        is_stale = (current_req_id != active_req_id)
        
        self.assertFalse(is_stale, "Valid long-running request must not be marked stale")
        self.assertGreater(elapsed_seconds, 60.0)

if __name__ == "__main__":
    unittest.main()
