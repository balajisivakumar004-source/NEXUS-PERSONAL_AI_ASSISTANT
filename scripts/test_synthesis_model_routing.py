import unittest
from unittest.mock import patch, MagicMock
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.research.research_engine import (
    ResearchEngine,
    RESEARCH_MODEL_CONFIG,
    TIMEOUT_CONFIG
)

class TestSynthesisModelRouting(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()
        self.evidence_pack = [
            {
                "id": "S1",
                "title": "Solid State Battery Analysis",
                "source": "cas.org",
                "url": "https://cas.org/battery",
                "source_type": "academic",
                "cluster_id": "C1",
                "is_primary_source": True,
                "content": "Lab test shows 480 Wh/kg and 1000 cycles."
            }
        ]
        self.claim_matrix = [
            {
                "claim_id": "CL1",
                "statement": "Solid-state batteries reach 480 Wh/kg.",
                "supporting_sources": ["S1"],
                "evidence_status": "single_source",
                "attribution": "Lab Alpha reported"
            }
        ]

    def test_test1_synthesis_config_structure(self):
        """TEST 1: RESEARCH_MODEL_CONFIG defines synthesis model routing with 8B primary and 14B fallback."""
        self.assertIn("synthesis", RESEARCH_MODEL_CONFIG)
        cfg = RESEARCH_MODEL_CONFIG["synthesis"]
        self.assertEqual(cfg.get("model"), "mistralai/ministral-8b")
        self.assertEqual(cfg.get("fallback_model"), "mistralai/ministral-14b")
        self.assertEqual(cfg.get("temperature"), 0.2)
        self.assertEqual(cfg.get("max_output_tokens"), 3500)

    def test_test2_primary_synthesis_model_invocation(self):
        """TEST 2: synthesize_report calls primary model mistralai/ministral-8b."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.return_value = {
                "content": "# Battery Report\n\n## Executive Summary\nSSB reaches 480 Wh/kg [S1].\n\n## Key Findings\n- 480 Wh/kg [S1]\n\n## Detailed Analysis\nDetails here.\n\n## Limitations & Uncertainties\nNone.\n\n## Sources\n[S1] CAS - https://cas.org"
            }
            rep = self.engine.synthesize_report(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                claim_matrix=self.claim_matrix
            )
            mock_chat.assert_called_once()
            _, kwargs = mock_chat.call_args
            self.assertEqual(kwargs.get("model"), "mistralai/ministral-8b")
            self.assertEqual(kwargs.get("temperature"), 0.2)
            self.assertIn("480 Wh/kg", rep)

    def test_test3_synthesis_fallback_to_14b_on_failure(self):
        """TEST 3: When primary model fails, fallback model mistralai/ministral-14b is invoked."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.side_effect = [
                Exception("Primary model 500 error"),
                {
                    "content": "# Battery Report (Fallback)\n\n## Executive Summary\nSSB reaches 480 Wh/kg [S1].\n\n## Key Findings\n- 480 Wh/kg [S1]\n\n## Detailed Analysis\nDetails here.\n\n## Limitations & Uncertainties\nNone.\n\n## Sources\n[S1] CAS - https://cas.org"
                }
            ]
            rep = self.engine.synthesize_report(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                claim_matrix=self.claim_matrix
            )
            self.assertEqual(mock_chat.call_count, 2)
            self.assertEqual(mock_chat.call_args_list[0][1].get("model"), "mistralai/ministral-8b")
            self.assertEqual(mock_chat.call_args_list[1][1].get("model"), "mistralai/ministral-14b")
            self.assertIn("480 Wh/kg", rep)

    def test_test4_deterministic_fallback_on_double_failure(self):
        """TEST 4: When both primary and fallback models fail, clean structured summary is returned."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.side_effect = [
                Exception("Primary model failure"),
                Exception("Fallback model failure")
            ]
            rep = self.engine.synthesize_report(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                claim_matrix=self.claim_matrix
            )
            self.assertEqual(mock_chat.call_count, 2)
            self.assertIn("Executive Summary", rep)
            self.assertIn("Key Findings", rep)
            self.assertIn("Detailed Analysis", rep)
            self.assertIn("Sources", rep)

    def test_test5_synthesis_metrics_populated(self):
        """TEST 5: last_synthesis_metrics includes timing and character counts."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.return_value = {
                "content": "# Report\n\nExecutive Summary\nInfo [S1]\n" * 10
            }
            self.engine.synthesize_report(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                claim_matrix=self.claim_matrix
            )
            metrics = self.engine.last_synthesis_metrics
            self.assertIn("input_chars", metrics)
            self.assertIn("approx_input_tokens", metrics)
            self.assertIn("output_chars", metrics)
            self.assertIn("approx_output_tokens", metrics)
            self.assertIn("duration_ms", metrics)
            self.assertIn("claims_supplied", metrics)

    def test_test6_claim_model_remains_8b(self):
        """TEST 6: Claim analysis model remains ministral-8b as verified in Phase 7."""
        claim_cfg = RESEARCH_MODEL_CONFIG["claim_analysis"]
        self.assertEqual(claim_cfg.get("model"), "mistralai/ministral-8b")
        self.assertEqual(claim_cfg.get("fallback_model"), "mistralai/ministral-14b")

if __name__ == "__main__":
    unittest.main()
