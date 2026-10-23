import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.research.research_engine import (
    ResearchEngine,
    RESEARCH_MODEL_CONFIG,
    DEPTH_PROFILES
)

class TestNexusQuickFastPath(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()

    def test_01_quick_normal_query_no_subquery_llm(self):
        """TEST 1: QUICK normal query -> no subquery LLM expansion (0ms, 1 subquery)."""
        question = "What is quantum computing?"
        subqueries = self.engine.generate_subqueries(question, depth="quick")
        self.assertEqual(subqueries, [question])
        self.assertEqual(len(subqueries), 1)

    def test_02_quick_single_search_query(self):
        """TEST 2: QUICK uses exactly 1 search query in DEPTH_PROFILES."""
        self.assertEqual(DEPTH_PROFILES["quick"]["subqueries_count"], 1)

    def test_03_good_snippets_zero_page_fetches(self):
        """TEST 3: Good snippets available -> 0 page fetches, extraction_ms == 0."""
        mock_search_results = [
            {
                "title": "Solid-State Batteries: 2026 Overview",
                "url": "https://example.com/battery-2026",
                "snippet": "Solid-state batteries are advancing rapidly with sulfide electrolytes offering high ionic conductivity and superior safety profiles in modern electric vehicles.",
                "score": 0.95,
                "provider": "serper",
                "providers": ["serper"]
            },
            {
                "title": "Automotive Battery Advancements",
                "url": "https://example.com/auto-batteries",
                "snippet": "Major automakers are piloting solid-state battery cells aiming for commercial rollouts by 2027 with higher energy densities.",
                "score": 0.90,
                "provider": "serper",
                "providers": ["serper"]
            },
            {
                "title": "Electrolyte Innovations",
                "url": "https://example.com/electrolytes",
                "snippet": "Recent breakthroughs in ceramic and polymer hybrid solid-state electrolytes prevent dendrite formation effectively.",
                "score": 0.88,
                "provider": "serper",
                "providers": ["serper"]
            }
        ]

        search_telemetry = {
            "providers_requested": ["serper"],
            "providers_succeeded": {"serper"},
            "providers_failed": set(),
            "results_by_provider": {"serper": 3},
            "search_by_provider_ms": {"serper": 120.0},
            "usage": {"serper": {"searches": 1, "credits": 1}}
        }
        smart_stopping_info = {"enabled": True, "stop_reason": "max_depth_reached"}

        with patch.object(self.engine, 'search_subqueries_smart', return_value=(mock_search_results, search_telemetry, smart_stopping_info)):
            with patch.object(self.engine.provider, 'chat', return_value={
                "content": "# Answer\n\nSolid-state battery tech is making rapid strides [S1]. Pilot cells are aiming for 2027 commercialization [S2].\n\n## Key Findings\n- High conductivity [S1]\n- Commercial pilots [S2]\n\n## Sources\n- [S1] https://example.com/battery-2026\n- [S2] https://example.com/auto-batteries",
                "model": "mistralai/ministral-8b"
            }):
                res = self.engine.run_research("What are solid state batteries?", depth="quick")
                self.assertTrue(res["success"])
                meta = res["metadata"]
                self.assertTrue(meta.get("quick_fast_path"))
                self.assertEqual(meta.get("full_page_fetches"), 0)
                self.assertTrue(meta.get("claim_llm_skipped"))
                self.assertEqual(res["timings_ms"]["query_generation_ms"], 0.0)
                self.assertEqual(res["timings_ms"]["extraction_total_ms"], 0.0)
                self.assertEqual(res["timings_ms"]["claim_analysis_ms"], 0.0)

    def test_04_insufficient_snippets_max_one_page_fetch(self):
        """TEST 4: Insufficient snippets (<80 chars total) -> max 1 page fetch."""
        from services.research.quick_research_engine import quick_research_engine

        mock_short_results = {
            "results": [
                {
                    "title": "Page 1",
                    "url": "https://example.com/p1",
                    "snippet": "Short snippet.",  # 14 chars
                    "source": "example.com"
                }
            ]
        }
        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "Extracted content summary [S1] with sufficient details exceeding one hundred characters in length.\n\n"
            "## Key Findings\n"
            "- Good [S1]\n\n"
            "## Sources\n"
            "- [S1] https://example.com/p1"
        )
        with patch.object(quick_research_engine.searxng, 'search_web', return_value=mock_short_results):
            with patch.object(quick_research_engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.return_value = mock_gemini_resp
                mock_client_getter.return_value = mock_client
                res = quick_research_engine.run_quick_research("Rare query topic")
                self.assertTrue(res["success"])
                meta = res["metadata"]
                self.assertLessEqual(meta.get("full_page_fetches", 0), 1)

    def test_05_quick_claim_analysis_llm_skipped(self):
        """TEST 5: QUICK skips structured claim analysis LLM call."""
        search_telemetry = {
            "providers_requested": ["serper"],
            "providers_succeeded": {"serper"},
            "providers_failed": set(),
            "results_by_provider": {"serper": 1},
            "search_by_provider_ms": {"serper": 50.0},
            "usage": {"serper": {"searches": 1, "credits": 1}}
        }
        smart_stopping_info = {"enabled": True, "stop_reason": "max_depth_reached"}

        with patch.object(self.engine, 'cross_check_claims') as mock_claim:
            with patch.object(self.engine, 'search_subqueries_smart', return_value=([
                {
                    "title": "T1",
                    "url": "https://a.com",
                    "snippet": "A very comprehensive informative search snippet about fusion roadmap with plenty of facts.",
                    "score": 0.9,
                    "provider": "serper",
                    "providers": ["serper"]
                }
            ], search_telemetry, smart_stopping_info)):
                with patch.object(self.engine.provider, 'chat', return_value={
                    "content": "# Answer\n\nFusion roadmap details are accelerating towards private sector demonstrators by 2030 [S1].\n\n## Key Findings\n- Private sector momentum [S1]\n\n## Sources\n- [S1] https://a.com",
                    "model": "mistralai/ministral-8b"
                }):
                    res = self.engine.run_research("Fusion roadmap", depth="quick")
                    self.assertTrue(res["success"])
                    self.assertTrue(res["metadata"]["claim_llm_skipped"])
                    mock_claim.assert_not_called()

    def test_06_quick_synthesis_model_config(self):
        """TEST 6: QUICK synthesis uses Ministral-8B with Ministral-14B fallback."""
        quick_cfg = RESEARCH_MODEL_CONFIG.get("quick_synthesis", {})
        self.assertEqual(quick_cfg.get("model"), "mistralai/ministral-8b")
        self.assertEqual(quick_cfg.get("fallback_model"), "mistralai/ministral-14b")
        self.assertEqual(quick_cfg.get("max_output_tokens"), 1500)

    def test_07_quick_citations_validated(self):
        """TEST 7: QUICK citations validated (zero fabricated citations)."""
        valid_ids = ["S1", "S2"]
        raw_report = "Report references [S1], [S2], and invalid [S99]."
        validated, cited = self.engine.validate_citations(raw_report, valid_ids)
        self.assertIn("[S1]", validated)
        self.assertIn("[S2]", validated)
        self.assertNotIn("[S99]", validated)
        self.assertEqual(set(cited), {"S1", "S2"})

    def test_08_xkiro_circuit_breaker_immediate_serper(self):
        """TEST 8: xKiro circuit breaker open -> immediate Serper routing."""
        self.engine.xkiro_search_circuit_open = True
        self.engine.xkiro_search_circuit_reason = "HTTP 402 insufficient_balance"

        with patch.object(self.engine, '_execute_provider_search', return_value={"results": [{"title": "A", "url": "https://a.com", "snippet": "Text"}]}) as mock_search:
            raw_res, telem, stopping = self.engine.search_subqueries_smart(
                question="test topic",
                subqueries=["test topic"],
                results_per_query=3,
                warnings=[],
                providers=["xkiro"],
                depth="quick"
            )
            self.assertEqual(telem["providers_requested"], ["serper"])
            self.assertTrue(telem["quick_provider_fallback"]["triggered"])
            self.assertEqual(telem["quick_provider_fallback"]["fallback"], "serper")
            mock_search.assert_called_with("serper", "test topic", 3, timeout=2.5, profile='fast')

    def test_09_standard_pipeline_retains_full_fidelity(self):
        """TEST 9: STANDARD pipeline retains query expansion, claim analysis & multi-provider."""
        self.assertEqual(DEPTH_PROFILES["standard"]["subqueries_count"], 2)
        self.assertEqual(DEPTH_PROFILES["standard"]["providers"], ["searxng", "xkiro", "serper"])
        self.assertEqual(DEPTH_PROFILES["standard"]["max_fetch_pages"], 2)

    def test_10_deep_pipeline_retains_full_fidelity(self):
        """TEST 10: DEEP pipeline retains 4 subqueries, 3 providers, max 4 page fetches."""
        self.assertEqual(DEPTH_PROFILES["deep"]["subqueries_count"], 4)
        self.assertEqual(DEPTH_PROFILES["deep"]["providers"], ["searxng", "xkiro", "serper"])
        self.assertEqual(DEPTH_PROFILES["deep"]["max_fetch_pages"], 4)

if __name__ == "__main__":
    unittest.main(verbosity=2)
