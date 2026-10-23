"""
Comprehensive Unit & Mock Test Suite for Phase 3: Claim-Level Evidence Cross-Checking
======================================================================================
Tests:
  TEST 1: Two sources in SAME Phase-2 cluster repeat same claim -> independent_support_count = 1
  TEST 2: Two sources in DIFFERENT clusters independently support same claim -> corroborated (count = 2)
  TEST 3: Three independent clusters support same claim -> strongly_corroborated (count >= 3)
  TEST 4: Company press release + 3 rewrites -> attribution preserved, not counted as 4 independent confirmations
  TEST 5: Source A says 400 Wh/kg, Source B says 500 Wh/kg for same entity/context -> conflicting evidence (mixed)
  TEST 6: Two different companies both report 500 Wh/kg -> NOT merged into same claim
  TEST 7: Two academic studies on different materials -> remain separate claims
  TEST 8: Claim extraction failure -> research falls back safely with deterministic claims
  TEST 9: Existing citation validation still passes
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import ResearchEngine, research_engine


class TestClaimCrossChecking(unittest.TestCase):

    def setUp(self):
        self.engine = ResearchEngine()

    def test_test1_same_cluster_repeat_claim_counts_as_one_origin(self):
        """
        TEST 1: Two sources in SAME Phase-2 cluster repeat same claim -> independent_support_count = 1.
        """
        evidence_pack = [
            {
                "id": "S1",
                "title": "QuantumScape achieves 500 Wh/kg solid-state cell",
                "cluster_id": "C1",
                "source_type": "official",
                "is_primary_source": True,
                "content": "QuantumScape announced its solid-state prototype reached 500 Wh/kg."
            },
            {
                "id": "S2",
                "title": "QuantumScape announces 500 Wh/kg battery milestone",
                "cluster_id": "C1",  # SAME cluster C1
                "source_type": "news",
                "is_primary_source": False,
                "content": "According to reports, QuantumScape has achieved 500 Wh/kg."
            }
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "QuantumScape achieved 500 Wh/kg energy density in solid-state prototype.",
                    "claim_type": "performance_metric",
                    "entities": ["QuantumScape"],
                    "metrics": {"energy_density": "500 Wh/kg"},
                    "supporting_sources": ["S1", "S2"],
                    "contradicting_sources": []
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": f"```json\n{import_json_dumps(mock_llm_json)}\n```"}):
            claims, telemetry = self.engine.cross_check_claims(
                question="QuantumScape battery metrics",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 1)
        c = claims[0]
        # Despite 2 supporting sources S1 and S2, because both are in C1, independent count MUST be 1
        self.assertEqual(c["supporting_sources"], ["S1", "S2"])
        self.assertEqual(c["supporting_clusters"], ["C1", "C1"])
        self.assertEqual(c["independent_support_count"], 1)
        self.assertEqual(c["evidence_status"], "single_source")
        self.assertEqual(telemetry["single_source"], 1)
        self.assertEqual(telemetry["corroborated"], 0)

    def test_test2_different_clusters_support_claim_corroborated(self):
        """
        TEST 2: Two sources in DIFFERENT clusters independently support same claim -> corroborated.
        """
        evidence_pack = [
            {
                "id": "S1",
                "title": "Nature Materials: Halide solid electrolyte conductivity breakthrough",
                "cluster_id": "C1",
                "source_type": "academic",
                "is_primary_source": True,
                "content": "Halide solid electrolytes demonstrate ionic conductivity exceeding 10 mS/cm at room temperature."
            },
            {
                "id": "S2",
                "title": "Science Direct: Independent validation of halide solid electrolyte conductivity",
                "cluster_id": "C2",  # DIFFERENT cluster C2
                "source_type": "academic",
                "is_primary_source": True,
                "content": "Laboratory testing confirms halide electrolyte conductivity above 10 mS/cm under ambient conditions."
            }
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Halide solid electrolytes achieve ionic conductivity exceeding 10 mS/cm at room temperature.",
                    "claim_type": "technical_finding",
                    "entities": ["Halide solid electrolytes"],
                    "supporting_sources": ["S1", "S2"],
                    "contradicting_sources": []
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Halide electrolyte conductivity",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 1)
        c = claims[0]
        self.assertEqual(c["independent_support_count"], 2)
        self.assertEqual(c["evidence_status"], "corroborated")
        self.assertEqual(telemetry["corroborated"], 1)

    def test_test3_three_independent_clusters_strongly_corroborated(self):
        """
        TEST 3: Three independent clusters support same claim -> strongly_corroborated.
        """
        evidence_pack = [
            {"id": "S1", "cluster_id": "C1", "source_type": "academic", "is_primary_source": True, "content": "Silicon anodes swell up to 300% during lithiation."},
            {"id": "S2", "cluster_id": "C2", "source_type": "academic", "is_primary_source": True, "content": "Volumetric expansion of silicon anodes reaches 300% causing pulverization."},
            {"id": "S3", "cluster_id": "C3", "source_type": "official", "is_primary_source": True, "content": "DOE reports silicon anode volume expansion is approximately 300%."}
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Silicon anodes experience volumetric expansion of approximately 300% during lithiation.",
                    "claim_type": "technical_finding",
                    "entities": ["Silicon anodes"],
                    "supporting_sources": ["S1", "S2", "S3"],
                    "contradicting_sources": []
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Silicon anode expansion",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 1)
        c = claims[0]
        self.assertEqual(c["independent_support_count"], 3)
        self.assertEqual(c["evidence_status"], "strongly_corroborated")
        self.assertEqual(telemetry["strongly_corroborated"], 1)

    def test_test4_company_press_release_and_rewrites_preserve_attribution(self):
        """
        TEST 4: Company press release + 3 rewrites in same cluster:
        - attribution preserved
        - not counted as 4 independent confirmations (independent_support_count = 1).
        """
        evidence_pack = [
            {"id": "S1", "cluster_id": "C1", "source_type": "official", "is_primary_source": True, "content": "Toyota announced commercial solid-state EVs by 2027."},
            {"id": "S2", "cluster_id": "C1", "source_type": "news", "is_primary_source": False, "content": "Toyota targets 2027 for solid-state batteries."},
            {"id": "S3", "cluster_id": "C1", "source_type": "news", "is_primary_source": False, "content": "Auto blog: Toyota promises solid-state vehicles in 2027."},
            {"id": "S4", "cluster_id": "C1", "source_type": "news", "is_primary_source": False, "content": "Tech site reports Toyota 2027 solid-state rollout."}
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Toyota plans commercial solid-state EV deployment by 2027.",
                    "claim_type": "timeline",
                    "entities": ["Toyota"],
                    "supporting_sources": ["S1", "S2", "S3", "S4"],
                    "contradicting_sources": [],
                    "attribution": "Toyota announced"
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Toyota solid state timeline",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 1)
        c = claims[0]
        self.assertEqual(c["independent_support_count"], 1)
        self.assertEqual(c["evidence_status"], "single_source")
        self.assertIn("Toyota", c["attribution"])

    def test_test5_conflicting_numbers_same_entity_marked_mixed(self):
        """
        TEST 5: Source A says 400 Wh/kg, Source B says 500 Wh/kg for same prototype context -> conflicting evidence (mixed).
        """
        evidence_pack = [
            {"id": "S1", "cluster_id": "C1", "source_type": "news", "is_primary_source": False, "content": "Lab X reported cell energy density of 400 Wh/kg under standard cycle testing."},
            {"id": "S2", "cluster_id": "C2", "source_type": "news", "is_primary_source": False, "content": "Lab X claimed cell energy density of 500 Wh/kg in initial unconstrained test."}
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Lab X solid-state cell energy density is reported between 400 Wh/kg and 500 Wh/kg across differing test conditions.",
                    "claim_type": "performance_metric",
                    "entities": ["Lab X"],
                    "metrics": {"energy_density": "400-500 Wh/kg"},
                    "supporting_sources": ["S1"],
                    "contradicting_sources": ["S2"]
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Lab X energy density",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 1)
        c = claims[0]
        self.assertEqual(c["evidence_status"], "mixed")
        self.assertEqual(telemetry["mixed"], 1)
        self.assertEqual(telemetry["claims_with_conflicts"], 1)

    def test_test6_different_companies_same_number_not_merged(self):
        """
        TEST 6: Two different companies (Toyota vs QuantumScape) both report 500 Wh/kg -> NOT merged into same claim.
        """
        evidence_pack = [
            {"id": "S1", "cluster_id": "C1", "source_type": "official", "is_primary_source": True, "content": "Toyota target energy density is 500 Wh/kg."},
            {"id": "S2", "cluster_id": "C2", "source_type": "official", "is_primary_source": True, "content": "QuantumScape announced a 500 Wh/kg prototype."}
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "Toyota targets 500 Wh/kg energy density for its future solid-state vehicles.",
                    "claim_type": "performance_metric",
                    "entities": ["Toyota"],
                    "supporting_sources": ["S1"],
                    "contradicting_sources": []
                },
                {
                    "claim_id": "CL2",
                    "statement": "QuantumScape reported prototype energy density of 500 Wh/kg.",
                    "claim_type": "performance_metric",
                    "entities": ["QuantumScape"],
                    "supporting_sources": ["S2"],
                    "contradicting_sources": []
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Battery energy density targets",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 2)
        self.assertEqual(claims[0]["entities"], ["Toyota"])
        self.assertEqual(claims[1]["entities"], ["QuantumScape"])
        self.assertNotEqual(claims[0]["supporting_sources"], claims[1]["supporting_sources"])

    def test_test7_two_academic_studies_different_materials_remain_separate(self):
        """
        TEST 7: Two academic studies on different materials (LLZO garnet vs LPS chloride) remain separate claims.
        """
        evidence_pack = [
            {"id": "S1", "cluster_id": "C1", "source_type": "academic", "is_primary_source": True, "content": "LLZO garnet solid electrolytes show high stability against lithium metal."},
            {"id": "S2", "cluster_id": "C2", "source_type": "academic", "is_primary_source": True, "content": "LPS sulfide electrolytes provide high cold-temperature ionic conductivity."}
        ]

        mock_llm_json = {
            "claims": [
                {
                    "claim_id": "CL1",
                    "statement": "LLZO garnet solid electrolytes demonstrate chemical stability against lithium metal anodes.",
                    "claim_type": "technical_finding",
                    "entities": ["LLZO garnet"],
                    "supporting_sources": ["S1"],
                    "contradicting_sources": []
                },
                {
                    "claim_id": "CL2",
                    "statement": "LPS sulfide electrolytes exhibit high low-temperature ionic conductivity.",
                    "claim_type": "technical_finding",
                    "entities": ["LPS sulfide"],
                    "supporting_sources": ["S2"],
                    "contradicting_sources": []
                }
            ]
        }

        with patch.object(self.engine.provider, "chat", return_value={"content": import_json_dumps(mock_llm_json)}):
            claims, telemetry = self.engine.cross_check_claims(
                question="Solid electrolyte materials",
                evidence_pack=evidence_pack,
                depth="standard"
            )

        self.assertEqual(len(claims), 2)
        self.assertEqual(claims[0]["claim_id"], "CL1")
        self.assertEqual(claims[1]["claim_id"], "CL2")
        self.assertEqual(claims[0]["independent_support_count"], 1)
        self.assertEqual(claims[1]["independent_support_count"], 1)

    def test_test8_claim_extraction_failure_falls_back_safely(self):
        """
        TEST 8: Claim extraction LLM error -> research falls back safely to deterministic local sentences without crashing.
        """
        evidence_pack = [
            {
                "id": "S1",
                "cluster_id": "C1",
                "source": "Nature Energy",
                "source_type": "academic",
                "is_primary_source": True,
                "content": "Solid-state electrolyte achieved 15 mS/cm conductivity in laboratory tests conducted in 2024."
            }
        ]

        warnings = []
        # Mock LLM chat to raise Exception
        with patch.object(self.engine.provider, "chat", side_effect=Exception("API timeout")):
            claims, telemetry = self.engine.cross_check_claims(
                question="Solid-state conductivity",
                evidence_pack=evidence_pack,
                depth="quick",
                warnings=warnings
            )

        self.assertTrue(len(claims) >= 1)
        self.assertEqual(claims[0]["supporting_sources"], ["S1"])
        self.assertEqual(claims[0]["evidence_status"], "single_source")
        self.assertTrue(any("fallback" in w.lower() for w in warnings))

    def test_test9_citation_validation_still_passes(self):
        """
        TEST 9: Citation validation preserves valid citations and strips invalid ones cleanly.
        """
        report_text = "Halide electrolytes achieve high ionic conductivity [S1]. DOE targets 500 Wh/kg [S2]. Hallucinated metric [S99]."
        valid_ids = ["S1", "S2"]
        cleaned_report, cited_ids = self.engine.validate_citations(report_text, valid_ids)

        self.assertIn("[S1]", cleaned_report)
        self.assertIn("[S2]", cleaned_report)
        self.assertNotIn("[S99]", cleaned_report)
        self.assertEqual(cited_ids, ["S1", "S2"])


def import_json_dumps(obj):
    import json
    return json.dumps(obj)


if __name__ == "__main__":
    unittest.main()
