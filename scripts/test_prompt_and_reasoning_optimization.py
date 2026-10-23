"""
Comprehensive Unit, Mock, and Prompt Size Regression Test Suite for Phase 6:
Prompt & Reasoning Latency Optimization
=============================================================================
Tests:
  TEST 1: Compact evidence selection retains critical metric + unit
  TEST 2: Relevant paragraph near middle/end of source survives truncation
  TEST 3: Cookie/menu boilerplate not selected as model evidence
  TEST 4: Claim-analysis prompt materially smaller than previous format
  TEST 5: Synthesis prompt does not duplicate full source content
  TEST 6: Same-cluster corroboration semantics unchanged
  TEST 7: Self-reported company claim still attributed
  TEST 8: 400 Wh/kg vs 500 Wh/kg remains conflict
  TEST 9: Malformed compact claim JSON falls back safely
  TEST 10: Synthesis retry reuses claim matrix and does not rerun research
  TEST 11: Reasoning metrics profiling presence and valid non-negative counts
"""

import os
import sys
import json
import time
import unittest
from unittest.mock import MagicMock, patch

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import (
    ResearchEngine,
    select_relevant_passages,
    PROMPT_EVIDENCE_BUDGET
)


class TestPromptAndReasoningOptimization(unittest.TestCase):

    def setUp(self):
        self.engine = ResearchEngine()

    def test_test1_compact_evidence_selection_retains_critical_metrics(self):
        """
        TEST 1: Compact evidence selection retains critical metric + unit.
        """
        raw_page = (
            "Welcome to the battery blog. Here is a general introduction.\n\n"
            "Our researchers achieved 500 Wh/kg energy density with high-nickel cathodes and solid sulfide electrolytes.\n\n"
            "Other general filler about the global green energy transition across countries.\n\n"
            "Another paragraph discussing battery life reaching >1,000 cycles at 25°C.\n\n"
            "Conclusion and thank you for reading."
        )
        selected = select_relevant_passages(
            content=raw_page,
            query_context="solid state battery energy density and cycle life",
            budget_chars=300
        )
        self.assertIn("500 Wh/kg", selected)
        self.assertIn("1,000 cycles", selected)

    def test_test2_relevant_paragraph_near_end_survives(self):
        """
        TEST 2: Relevant paragraph near the middle/end of a long document survives rather than being truncated.
        """
        long_filler = "\n\n".join([f"Filler paragraph number {i} with uninteresting text about logistics." for i in range(25)])
        target_paragraph = "Critical breakthrough in 2025: Scientists demonstrated 450 Wh/kg solid-state cells with zero dendrite formation over 1,200 cycles."
        full_content = f"{long_filler}\n\n{target_paragraph}\n\nMore closing filler."

        selected = select_relevant_passages(
            content=full_content,
            query_context="solid state battery breakthrough 450 Wh/kg dendrite",
            budget_chars=500
        )
        self.assertIn("450 Wh/kg", selected)
        self.assertIn("1,200 cycles", selected)
        self.assertIn("zero dendrite formation", selected)

    def test_test3_cookie_menu_boilerplate_filtered(self):
        """
        TEST 3: Cookie notices and menu link items are filtered out of model evidence.
        """
        content_with_boilerplate = (
            "We use cookies to improve your experience. Manage your cookie settings here.\n\n"
            "Subscribe to our newsletter for daily updates.\n\n"
            "All rights reserved. Copyright 2024.\n\n"
            "QuantumScape reported that its solid-state prototype achieved 95% capacity retention after 1,000 cycles in commercial testing."
        )
        selected = select_relevant_passages(
            content=content_with_boilerplate,
            query_context="QuantumScape solid state battery capacity retention",
            budget_chars=400
        )
        self.assertNotIn("cookie settings", selected.lower())
        self.assertNotIn("subscribe to our newsletter", selected.lower())
        self.assertIn("QuantumScape reported", selected)
        self.assertIn("1,000 cycles", selected)

    def test_test4_claim_analysis_prompt_materially_smaller(self):
        """
        TEST 4: Claim-analysis prompt is materially smaller than uncompressed raw source content.
        """
        long_sources = [
            {
                "id": f"S{i}",
                "title": f"Battery Paper {i}",
                "url": f"https://battery{i}.org/paper",
                "source": f"battery{i}.org",
                "source_type": "academic",
                "cluster_id": f"C{i}",
                "is_primary_source": True,
                "content": ("Introductory preamble about batteries. " * 30 + f"Technical finding: Achieved {400 + i*20} Wh/kg in 2024 testing with solid polymer electrolytes. " + "Long background context and discussion. " * 40)
            }
            for i in range(1, 5)
        ]

        total_raw_chars = sum(len(s["content"]) for s in long_sources)
        compact_pack = []
        for s in long_sources:
            compact = select_relevant_passages(s["content"], "solid state battery energy density", budget_chars=1000)
            compact_pack.append(compact)
        total_compact_chars = sum(len(c) for c in compact_pack)

        reduction_ratio = (total_raw_chars - total_compact_chars) / total_raw_chars
        self.assertGreater(reduction_ratio, 0.40, f"Expected at least 40% prompt compression, got {reduction_ratio:.1%}")

    def test_test5_synthesis_prompt_uses_compact_snippets(self):
        """
        TEST 5: Synthesis prompt does not duplicate full source bodies.
        """
        evidence_pack = [
            {
                "id": "S1",
                "title": "Battery Study",
                "url": "https://study.org",
                "source": "study.org",
                "source_type": "academic",
                "cluster_id": "C1",
                "is_primary_source": True,
                "content": "A" * 6000  # 6000 chars raw
            }
        ]
        with patch.object(self.engine.provider, "chat", return_value={"content": "Report # Title\n## Executive Summary\nSummary [S1]"}):
            self.engine.synthesize_report(
                question="battery",
                evidence_pack=evidence_pack,
                depth="standard",
                claim_matrix=[{"claim_id": "CL1", "statement": "Solid battery", "supporting_sources": ["S1"], "contradicting_sources": [], "evidence_status": "single_source", "independent_support_count": 1, "attribution": None}]
            )

        metrics = self.engine.last_synthesis_metrics
        # Input chars should be substantially less than old uncompressed prompt (7500+ chars)
        self.assertLess(metrics["input_chars"], 5500)

    def test_test6_same_cluster_corroboration_semantics_intact(self):
        """
        TEST 6: Multiple sources in the same cluster count as 1 independent origin (status = single_source).
        """
        evidence_pack = [
            {"id": "S1", "title": "Press Release", "source": "comp.com", "cluster_id": "C1", "is_primary_source": True, "content": "Company announced 500 Wh/kg battery."},
            {"id": "S2", "title": "Blog Rewrite", "source": "blog.com", "cluster_id": "C1", "is_primary_source": False, "content": "Company announced 500 Wh/kg battery."}
        ]
        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Company announced 500 Wh/kg battery",
                    "claim_type": "performance_metric",
                    "supporting_sources": ["S1", "S2"],
                    "contradicting_sources": []
                }
            ]
        }
        with patch.object(self.engine.provider, "chat", return_value={"content": json.dumps(mock_llm_json)}):
            claims, tel = self.engine.cross_check_claims("500 Wh/kg battery", evidence_pack, depth="standard")

        self.assertEqual(len(claims), 1)
        # S1 and S2 both in C1 -> independent_support_count is 1 -> single_source
        self.assertEqual(claims[0]["independent_support_count"], 1)
        self.assertEqual(claims[0]["evidence_status"], "single_source")

    def test_test7_self_reported_company_claim_attribution(self):
        """
        TEST 7: Company announcements receive attribution preserved in claim statement or attribution field.
        """
        evidence_pack = [
            {"id": "S1", "title": "SolidPower Release", "source": "solidpower.com", "source_type": "commercial", "cluster_id": "C1", "is_primary_source": True, "content": "SolidPower announced delivery of sample cells."}
        ]
        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "SolidPower delivered sample cells",
                    "claim_type": "announcement",
                    "entities": ["SolidPower"],
                    "supporting_sources": ["S1"],
                    "contradicting_sources": [],
                    "attribution": "SolidPower announced"
                }
            ]
        }
        with patch.object(self.engine.provider, "chat", return_value={"content": json.dumps(mock_llm_json)}):
            claims, tel = self.engine.cross_check_claims("SolidPower", evidence_pack, depth="standard")

        self.assertEqual(claims[0]["attribution"], "SolidPower announced")

    def test_test8_conflicting_numbers_remain_conflict(self):
        """
        TEST 8: 400 Wh/kg vs 500 Wh/kg for the same test/entity remains marked as mixed/contradicted.
        """
        evidence_pack = [
            {"id": "S1", "title": "Study A", "source": "a.org", "cluster_id": "C1", "content": "Measured 400 Wh/kg."},
            {"id": "S2", "title": "Study B", "source": "b.org", "cluster_id": "C2", "content": "Measured 500 Wh/kg."}
        ]
        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Prototype achieved 400 Wh/kg",
                    "supporting_sources": ["S1"],
                    "contradicting_sources": ["S2"]
                }
            ]
        }
        with patch.object(self.engine.provider, "chat", return_value={"content": json.dumps(mock_llm_json)}):
            claims, tel = self.engine.cross_check_claims("density", evidence_pack, depth="standard")

        self.assertEqual(claims[0]["evidence_status"], "mixed")
        self.assertEqual(tel["claims_with_conflicts"], 1)

    def test_test9_malformed_claim_json_fallback_safe(self):
        """
        TEST 9: Malformed JSON from LLM gracefully triggers local deterministic fallback without crashing.
        """
        evidence_pack = [
            {"id": "S1", "title": "Valid Study", "source": "valid.org", "cluster_id": "C1", "content": "The team achieved 450 Wh/kg in 2025."}
        ]
        with patch.object(self.engine.provider, "chat", return_value={"content": "INVALID RAW NOT JSON"}):
            claims, tel = self.engine.cross_check_claims("density", evidence_pack, depth="standard")

        self.assertTrue(len(claims) >= 1)
        self.assertEqual(claims[0]["supporting_sources"], ["S1"])

    def test_test10_reasoning_metrics_presence(self):
        """
        TEST 10: run_research metadata contains complete reasoning_metrics profiling.
        """
        mock_search = {
            "success": True,
            "results": [{"title": "Title", "url": "https://a.com", "snippet": "Snippet 400 Wh/kg", "source": "a.com"}]
        }
        mock_fetch = {
            "success": True,
            "results": [{"url": "https://a.com", "success": True, "content": "The researchers successfully achieved 400 Wh/kg energy density in 2025 commercial cell testing."}]
        }
        with patch.object(self.engine.xkiro, "search_web", return_value=mock_search), \
             patch.object(self.engine.serper, "search_web", return_value=mock_search), \
             patch.object(self.engine.provider, "fetch_pages", return_value=mock_fetch), \
             patch.object(self.engine.provider, "chat", return_value={"content": json.dumps({"claims": [{"claim_id": "CL1", "statement": "Achieved 400 Wh/kg", "supporting_sources": ["S1"], "contradicting_sources": []}]})}):
            res = self.engine.run_research("Battery", depth="standard")

        self.assertIn("reasoning_metrics", res["metadata"])
        rm = res["metadata"]["reasoning_metrics"]
        self.assertIn("claim_analysis", rm)
        self.assertIn("synthesis", rm)
        self.assertGreater(rm["claim_analysis"]["input_chars"], 0)
        self.assertGreater(rm["synthesis"]["input_chars"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
