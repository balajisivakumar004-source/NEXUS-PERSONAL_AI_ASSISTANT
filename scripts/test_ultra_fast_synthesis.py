"""
Test Suite: Ultra-Fast Synthesis Path with Hard LLM Cutoff
===========================================================
Validates:
1. Blocking/hanging LLM calls are strictly abandoned within hard cutoff (e.g. 3.5s Multi).
2. Skipping remote fallback when remaining synthesis deadline < 1.5s.
3. Fast primary model success (< 2.0s).
4. Remote fallback allowed and executed when sufficient budget remains (>= 1.5s).
5. Strict context caps (Multi <= 3500, Deep <= 6000 chars).
6. Output token/length bounds enforcement.
7. High-quality deterministic local synthesis (< 5ms) with [S1], [S2] citations and section structure.
8. All 11 synthesis telemetry fields properly recorded.
"""

import sys
import os
import time
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.speed_optimizer import (
    MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
    DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
    MULTI_TOTAL_CONTEXT_CHARS,
    DEEP_TOTAL_CONTEXT_CHARS,
    MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    MIN_NETWORK_FALLBACK_REMAINING_SEC,
    FINALIZATION_RESERVE_SEC,
    MULTI_MAX_OUTPUT_TOKENS,
    DEEP_MAX_OUTPUT_TOKENS,
    MULTI_HARD_TOTAL_BUDGET_SEC,
    DEEP_HARD_TOTAL_BUDGET_SEC,
    compress_research_context
)
from services.research.research_engine import ResearchEngine


class TestUltraFastSynthesis(unittest.TestCase):

    def setUp(self):
        self.engine = ResearchEngine()
        self.sample_evidence = [
            {
                "id": "S1",
                "title": "Battery Breakthrough Report",
                "url": "https://tech.org/battery",
                "domain": "tech.org",
                "source": "TechOrg",
                "content": "QuantumScape announced solid-state lithium-metal cells achieving 450 Wh/kg in testing."
            },
            {
                "id": "S2",
                "title": "Automotive Analysis 2026",
                "url": "https://auto.com/cells",
                "domain": "auto.com",
                "source": "AutoCom",
                "content": "Commercial pilot lines are projected to deliver commercial samples by late 2026."
            }
        ]

    def test_01_constants_and_budgets(self):
        """Verify hard synthesis and context constants match target latency specifications."""
        self.assertEqual(MULTI_SYNTHESIS_HARD_BUDGET_SEC, 3.5)
        self.assertEqual(DEEP_SYNTHESIS_HARD_BUDGET_SEC, 5.0)
        self.assertEqual(MIN_NETWORK_FALLBACK_REMAINING_SEC, 1.5)
        self.assertEqual(FINALIZATION_RESERVE_SEC, 0.5)

        self.assertEqual(MULTI_TOTAL_CONTEXT_CHARS, 3500)
        self.assertEqual(DEEP_TOTAL_CONTEXT_CHARS, 6000)
        self.assertEqual(MULTI_MAX_CONTEXT_CHARS_PER_SOURCE, 1000)
        self.assertEqual(DEEP_MAX_CONTEXT_CHARS_PER_SOURCE, 1500)

        self.assertEqual(MULTI_MAX_OUTPUT_TOKENS, 500)
        self.assertEqual(DEEP_MAX_OUTPUT_TOKENS, 900)

    def test_02_blocking_llm_abandoned_within_cutoff(self):
        """Verify a hanging LLM call is abandoned within hard cutoff and yields deterministic report."""
        def hanging_call(*args, **kwargs):
            time.sleep(3.0)  # Exceeds the 0.5s mock budget
            return {"content": "Delayed output"}

        self.engine.provider.chat = MagicMock(side_effect=hanging_call)

        t0 = time.perf_counter()
        report = self.engine.synthesize_report(
            question="What is the battery density?",
            evidence_pack=self.sample_evidence,
            depth="standard",
            synthesis_budget_sec=0.5
        )
        elapsed = time.perf_counter() - t0

        # Must return in ~0.5s (allowed variance +/- 250ms), NOT 3.0s
        self.assertLess(elapsed, 0.85)
        self.assertIn("Executive Summary", report)
        self.assertIn("[S1]", report)

        metrics = self.engine.last_synthesis_metrics
        self.assertTrue(metrics["synthesis_network_abandoned"])
        self.assertTrue(metrics["synthesis_deadline_hit"])
        self.assertTrue(metrics["synthesis_fallback_used"])
        self.assertEqual(metrics["synthesis_fallback_type"], "deterministic")

    def test_03_skip_remote_fallback_when_remaining_under_1_5s(self):
        """Verify that when primary model consumes time leaving < 1.5s, remote fallback is skipped."""
        fallback_called = False

        def slow_primary(*args, **kwargs):
            time.sleep(0.3)
            raise RuntimeError("Primary model 503 error")

        def fallback_chat(*args, **kwargs):
            nonlocal fallback_called
            fallback_called = True
            return {"content": "Fallback LLM output"}

        def chat_router(*args, **kwargs):
            model = kwargs.get("model", "")
            if "8b" in model:
                return slow_primary(*args, **kwargs)
            return fallback_chat(*args, **kwargs)

        self.engine.provider.chat = MagicMock(side_effect=chat_router)

        # 0.4s total budget; slow_primary takes 0.3s -> leaves 0.1s < 1.5s
        report = self.engine.synthesize_report(
            question="What is the battery density?",
            evidence_pack=self.sample_evidence,
            depth="standard",
            synthesis_budget_sec=0.4
        )

        self.assertFalse(fallback_called)
        self.assertIn("Executive Summary", report)
        self.assertIn("[S1]", report)
        metrics = self.engine.last_synthesis_metrics
        self.assertTrue(metrics["synthesis_fallback_used"])
        self.assertEqual(metrics["synthesis_fallback_type"], "deterministic")

    def test_04_fast_primary_success(self):
        """Verify fast primary LLM call (< 2.0s) succeeds cleanly without triggering fallback."""
        def fast_primary(*args, **kwargs):
            return {
                "content": (
                    "# Research Report: Solid State Batteries\n\n"
                    "## Executive Summary\n"
                    "Solid-state lithium metal batteries reach 450 Wh/kg in testing [S1].\n\n"
                    "## Key Findings\n"
                    "- 450 Wh/kg achieved [S1]\n"
                    "- Commercial lines scheduled for 2026 [S2]\n\n"
                    "## Detailed Analysis\n"
                    "Technical testing confirms stable cycling.\n\n"
                    "## Sources\n"
                    "- [S1] TechOrg\n"
                    "- [S2] AutoCom"
                )
            }

        self.engine.provider.chat = MagicMock(side_effect=fast_primary)

        t0 = time.perf_counter()
        report = self.engine.synthesize_report(
            question="What is the battery density?",
            evidence_pack=self.sample_evidence,
            depth="standard",
            synthesis_budget_sec=3.5
        )
        elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 1.0)
        self.assertIn("450 Wh/kg", report)
        metrics = self.engine.last_synthesis_metrics
        self.assertFalse(metrics["synthesis_fallback_used"])
        self.assertEqual(metrics["synthesis_fallback_type"], "none")
        self.assertFalse(metrics["synthesis_network_abandoned"])
        self.assertFalse(metrics["synthesis_deadline_hit"])

    def test_05_remote_fallback_allowed_when_time_remains(self):
        """Verify remote fallback is executed when sufficient time remains (>= 1.5s)."""
        call_models = []

        def mock_chat(*args, **kwargs):
            m = kwargs.get("model", "")
            call_models.append(m)
            if "8b" in m:
                raise RuntimeError("Primary 500 error")
            return {
                "content": (
                    "# Research Report: Solid State Batteries\n\n"
                    "## Executive Summary\n"
                    "Fallback report verified 450 Wh/kg [S1].\n\n"
                    "## Key Findings\n"
                    "- Verified [S1]\n\n"
                    "## Detailed Analysis\n"
                    "Details.\n\n"
                    "## Sources\n"
                    "- [S1] TechOrg"
                )
            }

        self.engine.provider.chat = MagicMock(side_effect=mock_chat)

        report = self.engine.synthesize_report(
            question="What is the battery density?",
            evidence_pack=self.sample_evidence,
            depth="standard",
            synthesis_budget_sec=3.5
        )

        self.assertEqual(len(call_models), 2)
        self.assertIn("mistralai/ministral-8b", call_models[0])
        self.assertIn("mistralai/ministral-14b", call_models[1])
        self.assertIn("Fallback report verified", report)
        metrics = self.engine.last_synthesis_metrics
        self.assertTrue(metrics["synthesis_fallback_used"])
        self.assertEqual(metrics["synthesis_fallback_type"], "remote_llm")

    def test_06_context_compression_caps(self):
        """Verify context compression enforces Multi (<= 3500) and Deep (<= 6000) limits."""
        long_evidence = [
            {
                "id": f"S{i}",
                "title": f"Source {i}",
                "url": f"https://example.com/{i}",
                "content": f"Detailed paragraph {i} with key battery metrics. " * 30
            }
            for i in range(1, 10)
        ]

        compressed_multi, stats_multi = compress_research_context(
            evidence_pack=long_evidence,
            query="battery energy density",
            mode="standard"
        )
        total_multi_chars = sum(len(s.get("compact_content", "")) for s in compressed_multi)
        self.assertLessEqual(total_multi_chars, MULTI_TOTAL_CONTEXT_CHARS)

        compressed_deep, stats_deep = compress_research_context(
            evidence_pack=long_evidence,
            query="battery energy density",
            mode="deep"
        )
        total_deep_chars = sum(len(s.get("compact_content", "")) for s in compressed_deep)
        self.assertLessEqual(total_deep_chars, DEEP_TOTAL_CONTEXT_CHARS)

    def test_07_deterministic_local_synthesis_speed_and_structure(self):
        """Verify _generate_deterministic_report runs in < 5ms with proper citations and markdown structure."""
        t0 = time.perf_counter()
        multi_rep = self.engine._generate_deterministic_report(
            question="What is the energy density of solid state batteries?",
            evidence_pack=self.sample_evidence,
            depth="standard"
        )
        elapsed_multi = time.perf_counter() - t0

        self.assertLess(elapsed_multi, 0.005)  # < 5ms
        self.assertIn("# Research Report:", multi_rep)
        self.assertIn("Executive Summary", multi_rep)
        self.assertIn("Key Findings", multi_rep)
        self.assertIn("Detailed Analysis", multi_rep)
        self.assertIn("Sources", multi_rep)
        self.assertIn("[S1]", multi_rep)

        t1 = time.perf_counter()
        deep_rep = self.engine._generate_deterministic_report(
            question="What is the energy density of solid state batteries?",
            evidence_pack=self.sample_evidence,
            depth="deep"
        )
        elapsed_deep = time.perf_counter() - t1

        self.assertLess(elapsed_deep, 0.005)  # < 5ms
        self.assertIn("# Research Report:", deep_rep)
        self.assertIn("Executive Summary", deep_rep)
        self.assertIn("Key Findings", deep_rep)
        self.assertIn("Detailed Analysis", deep_rep)
        self.assertIn("Limitations & Uncertainty", deep_rep)
        self.assertIn("Sources", deep_rep)
        self.assertIn("[S1]", deep_rep)

    def test_08_all_telemetry_fields_present(self):
        """Verify all 11 synthesis telemetry fields are recorded in last_synthesis_metrics."""
        self.engine.provider.chat = MagicMock(side_effect=RuntimeError("Primary failure"))

        self.engine.synthesize_report(
            question="What is the energy density?",
            evidence_pack=self.sample_evidence,
            depth="standard",
            synthesis_budget_sec=0.2  # Skips remote fallback
        )

        m = self.engine.last_synthesis_metrics
        required_fields = [
            "synthesis_budget_ms",
            "synthesis_actual_ms",
            "synthesis_model_ms",
            "synthesis_parse_ms",
            "synthesis_deadline_hit",
            "synthesis_network_abandoned",
            "synthesis_fallback_used",
            "synthesis_fallback_type",
            "remaining_total_before_synthesis_ms",
            "context_chars",
            "output_chars"
        ]
        for field in required_fields:
            self.assertIn(field, m, f"Missing telemetry field: {field}")


if __name__ == "__main__":
    unittest.main()
