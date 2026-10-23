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

class TestClaimModelRouting(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()
        self.evidence_pack = [
            {
                "id": "S1",
                "title": "Battery Lab Alpha Test",
                "source": "labalpha.com",
                "source_type": "academic",
                "cluster_id": "C1",
                "is_primary_source": True,
                "content": "Lab Alpha demonstrated a solid electrolyte with 400 Wh/kg energy density."
            },
            {
                "id": "S2",
                "title": "QuantumVolt Corporate Announcement",
                "source": "quantumvolt.com",
                "source_type": "official",
                "cluster_id": "C2",
                "is_primary_source": False,
                "content": "QuantumVolt announced a 500 Wh/kg solid-state battery prototype."
            }
        ]

    def test_test1_centralized_model_config_structure(self):
        """TEST 1: RESEARCH_MODEL_CONFIG exists and defines required model routes."""
        self.assertIn("claim_analysis", RESEARCH_MODEL_CONFIG)
        self.assertIn("synthesis", RESEARCH_MODEL_CONFIG)
        self.assertIn("subquery_generation", RESEARCH_MODEL_CONFIG)
        
        claim_cfg = RESEARCH_MODEL_CONFIG["claim_analysis"]
        self.assertEqual(claim_cfg.get("model"), "mistralai/ministral-8b")
        self.assertEqual(claim_cfg.get("fallback_model"), "mistralai/ministral-14b")
        self.assertEqual(claim_cfg.get("temperature"), 0.0)

    def test_test2_synthesis_model_routing(self):
        """TEST 2: Synthesis model routing defines ministral-8b with ministral-14b fallback."""
        synth_cfg = RESEARCH_MODEL_CONFIG["synthesis"]
        self.assertEqual(synth_cfg.get("model"), "mistralai/ministral-8b")
        self.assertEqual(synth_cfg.get("fallback_model"), "mistralai/ministral-14b")

    def test_test3_primary_claim_model_invocation(self):
        """TEST 3: cross_check_claims invokes primary model mistralai/ministral-8b with temp=0.0."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.return_value = {
                "content": json.dumps({
                    "claims": [
                        {
                            "claim_id": "CL1",
                            "statement": "Lab Alpha demonstrated a solid electrolyte with 400 Wh/kg.",
                            "claim_type": "performance_metric",
                            "supporting_sources": ["S1"],
                            "contradicting_sources": [],
                            "attribution": None
                        }
                    ]
                })
            }
            claims, tel = self.engine.cross_check_claims(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard"
            )
            mock_chat.assert_called_once()
            _, kwargs = mock_chat.call_args
            self.assertEqual(kwargs.get("model"), "mistralai/ministral-8b")
            self.assertEqual(kwargs.get("temperature"), 0.0)
            self.assertEqual(len(claims), 1)
            self.assertEqual(claims[0]["claim_id"], "CL1")

    def test_test4_fallback_model_triggered_on_primary_failure(self):
        """TEST 4: When primary claim model fails, fallback model mistralai/ministral-14b is invoked."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            # First call (primary) raises Exception; second call (fallback) succeeds
            mock_chat.side_effect = [
                Exception("Primary model 500 error"),
                {
                    "content": json.dumps({
                        "claims": [
                            {
                                "claim_id": "CL1",
                                "statement": "QuantumVolt announced a 500 Wh/kg battery.",
                                "claim_type": "announcement",
                                "supporting_sources": ["S2"],
                                "contradicting_sources": [],
                                "attribution": "QuantumVolt announced"
                            }
                        ]
                    })
                }
            ]
            warnings = []
            claims, tel = self.engine.cross_check_claims(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                warnings=warnings
            )
            self.assertEqual(mock_chat.call_count, 2)
            first_call_model = mock_chat.call_args_list[0][1].get("model")
            second_call_model = mock_chat.call_args_list[1][1].get("model")
            self.assertEqual(first_call_model, "mistralai/ministral-8b")
            self.assertEqual(second_call_model, "mistralai/ministral-14b")
            self.assertEqual(len(claims), 1)

    def test_test5_deterministic_fallback_on_double_failure(self):
        """TEST 5: When both primary and secondary models fail, deterministic fallback handles it gracefully."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.side_effect = [
                Exception("Primary model failure"),
                Exception("Secondary model failure")
            ]
            warnings = []
            claims, tel = self.engine.cross_check_claims(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard",
                warnings=warnings
            )
            self.assertEqual(mock_chat.call_count, 2)
            self.assertGreater(len(claims), 0)
            self.assertTrue(any("deterministic" in w.lower() for w in warnings))

    def test_test6_reasoning_metrics_populated(self):
        """TEST 6: Reasoning metrics telemetry is completely populated."""
        with patch.object(self.engine.provider, "chat") as mock_chat:
            mock_chat.return_value = {
                "content": json.dumps({"claims": []})
            }
            claims, tel = self.engine.cross_check_claims(
                question="What is the energy density?",
                evidence_pack=self.evidence_pack,
                depth="standard"
            )
            metrics = tel.get("reasoning_metrics", {})
            self.assertIn("input_chars", metrics)
            self.assertIn("approx_input_tokens", metrics)
            self.assertIn("output_chars", metrics)
            self.assertIn("approx_output_tokens", metrics)
            self.assertIn("duration_ms", metrics)
            self.assertIn("claims_requested", metrics)
            self.assertIn("claims_extracted", metrics)

if __name__ == "__main__":
    unittest.main()
