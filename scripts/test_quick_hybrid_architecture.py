import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.research.quick_research_engine import (
    QuickResearchEngine,
    run_quick_research,
    validate_quick_citations
)
from services.research.research_engine import ResearchEngine, DEPTH_PROFILES


from services.research.free_tier_policy import policy_manager


from services.research.speed_optimizer import global_search_cache, global_page_cache


class TestQuickHybridArchitecture(unittest.TestCase):
    def setUp(self):
        global_search_cache.clear()
        global_page_cache.clear()
        self.engine = QuickResearchEngine()
        # Default mock searxng empty so serper/xkiro specific tests trigger cleanly
        self.engine.searxng.search_web = MagicMock(return_value={"success": False, "results": []})
        policy_manager.reset_telemetry()
        policy_manager.reset_unfunded_provider("serper")
        policy_manager.reset_unfunded_provider("xkiro")
        policy_manager.reset_unfunded_provider("gemini")
        policy_manager.reset_unfunded_provider("openrouter")

    def test_00_searxng_succeeds_gemini_succeeds(self):
        """TEST 0: SearXNG succeeds as primary, Gemini succeeds -> engine = searxng_gemini."""
        mock_searxng_results = {
            "provider": "searxng",
            "success": True,
            "results": [
                {
                    "title": "Solid State Battery Breakthrough",
                    "url": "https://nature.com/articles/battery-1",
                    "snippet": "Researchers developed high conductivity solid electrolyte reaching 450 Wh/kg.",
                    "source": "nature.com"
                }
            ]
        }

        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = "# Answer\nSolid-state batteries reach 450 Wh/kg [S1].\n## Sources\n- [S1] Battery - https://nature.com"

        self.engine.searxng.search_web = MagicMock(return_value=mock_searxng_results)
        with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
            mock_client = MagicMock()
            mock_client.models.generate_content.return_value = mock_gemini_resp
            mock_client_getter.return_value = mock_client

            res = self.engine.run_quick_research("What are solid state batteries?")
            self.assertTrue(res["success"])
            self.assertEqual(res["metadata"]["quick_engine"], "searxng_gemini")
            self.assertEqual(res["metadata"]["search_provider"], "searxng")
            self.assertEqual(res["metadata"]["synthesis_provider"], "gemini-3.5-flash-lite")
            self.assertFalse(res["metadata"]["fallback_triggered"])

    def test_01_serper_succeeds_gemini_succeeds(self):
        """TEST 1: Serper succeeds, Gemini succeeds -> engine = serper_gemini, 1 search, 0 claim analysis calls."""
        mock_serper_results = {
            "results": [
                {
                    "title": "Solid State Battery Breakthrough",
                    "url": "https://nature.com/articles/battery-1",
                    "snippet": "Researchers developed high conductivity solid electrolyte reaching 450 Wh/kg.",
                    "source": "nature.com"
                },
                {
                    "title": "Automotive Cell Prototypes",
                    "url": "https://energy.gov/articles/auto-cells",
                    "snippet": "DOE validates 2026 pilot lines for solid-state batteries in automotive applications.",
                    "source": "energy.gov"
                },
                {
                    "title": "Commercial Rollout Roadmap",
                    "url": "https://arstechnica.com/tech/batteries-2026",
                    "snippet": "Carmakers establish 2027 commercial timelines for next-generation solid-state cells.",
                    "source": "arstechnica.com"
                }
            ]
        }

        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "Solid-state battery technology is advancing with high-conductivity electrolytes reaching 450 Wh/kg [S1]. "
            "DOE validation confirms 2026 pilot lines [S2] with commercial rollout targeted for 2027 [S3].\n\n"
            "## Key Findings\n"
            "- High conductivity [S1]\n"
            "- DOE pilot validation [S2]\n\n"
            "## Sources\n"
            "- [S1] Solid State Battery Breakthrough - https://nature.com/articles/battery-1"
        )

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results) as mock_serper_search:
            with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.return_value = mock_gemini_resp
                mock_client_getter.return_value = mock_client

                res = self.engine.run_quick_research("What are solid state batteries?")
                self.assertTrue(res["success"])
                self.assertEqual(res["metadata"]["quick_engine"], "serper_gemini")
                self.assertEqual(res["metadata"]["search_provider"], "serper")
                self.assertEqual(res["metadata"]["synthesis_provider"], "gemini-3.5-flash-lite")
                self.assertTrue(res["metadata"]["fallback_triggered"])
                self.assertEqual(res["metadata"]["fallback_reason"], "searxng_search_empty")
                self.assertEqual(res["metadata"]["search_queries"], 1)
                self.assertEqual(res["metadata"]["claim_analysis_calls"], 0)
                mock_serper_search.assert_called_once()

    @patch.dict(os.environ, {"FREE_ONLY_MODE": "false"})
    def test_02_serper_succeeds_gemini_429_ministral_fallback(self):
        """TEST 2: Serper succeeds, Gemini 429 -> Serper not repeated, Ministral synthesis -> engine = serper_ministral."""
        mock_serper_results = {
            "results": [
                {
                    "title": "Solid State Battery Breakthrough",
                    "url": "https://nature.com/articles/battery-1",
                    "snippet": "Researchers developed high conductivity solid electrolyte reaching 450 Wh/kg.",
                    "source": "nature.com"
                },
                {
                    "title": "Commercial Rollout Roadmap",
                    "url": "https://arstechnica.com/tech/batteries-2026",
                    "snippet": "Carmakers establish 2027 commercial timelines for next-generation solid-state cells.",
                    "source": "arstechnica.com"
                }
            ]
        }

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results) as mock_serper_search:
            with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.side_effect = Exception("429 ResourceExhausted: Quota exceeded")
                mock_client_getter.return_value = mock_client

                with patch.object(self.engine.xkiro, 'chat', return_value={
                    "content": "# Answer\nMinistral synthesis using Serper evidence [S1].\n\n## Key Findings\n- Good [S1]"
                }) as mock_ministral_chat:
                    res = self.engine.run_quick_research("What are solid state batteries?")
                    self.assertTrue(res["success"])
                    self.assertEqual(res["metadata"]["quick_engine"], "serper_ministral")
                    self.assertEqual(res["metadata"]["search_provider"], "serper")
                    self.assertEqual(res["metadata"]["synthesis_provider"], "mistralai/ministral-8b")
                    self.assertTrue(res["metadata"]["fallback_triggered"])
                    self.assertIn("gemini_quota", str(res["metadata"]["fallback_reason"]))
                    # Assert Serper search was called exactly once and not repeated!
                    mock_serper_search.assert_called_once()
                    mock_ministral_chat.assert_called_once()

    def test_03_serper_timeout_xkiro_healthy_gemini_succeeds(self):
        """TEST 3: Serper timeout, xKiro healthy -> xKiro search once, Gemini synthesis -> engine = xkiro_gemini."""
        mock_xkiro_results = {
            "results": [
                {
                    "title": "Fusion Energy Milestones",
                    "url": "https://iter.org/fusion-2026",
                    "snippet": "Magnetic confinement tokamaks demonstrate plasma stability targets for 2030.",
                    "source": "iter.org"
                }
            ]
        }

        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = "# Answer\nFusion roadmap details from xKiro evidence [S1].\n\n## Key Findings\n- Fusion [S1]"

        with patch.object(self.engine.serper, 'search_web', side_effect=Exception("ReadTimeout: Connection timed out")):
            with patch.object(self.engine.xkiro, 'search_web', return_value=mock_xkiro_results) as mock_xkiro_search:
                with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                    mock_client = MagicMock()
                    mock_client.models.generate_content.return_value = mock_gemini_resp
                    mock_client_getter.return_value = mock_client

                    res = self.engine.run_quick_research("Fusion roadmap")
                    self.assertTrue(res["success"])
                    self.assertEqual(res["metadata"]["quick_engine"], "xkiro_gemini")
                    self.assertEqual(res["metadata"]["search_provider"], "xkiro")
                    self.assertEqual(res["metadata"]["synthesis_provider"], "gemini-3.5-flash-lite")
                    self.assertTrue(res["metadata"]["fallback_triggered"])
                    self.assertIn("serper_timeout", str(res["metadata"]["fallback_reason"]))
                    mock_xkiro_search.assert_called_once()

    @patch.dict(os.environ, {"FREE_ONLY_MODE": "false"})
    def test_04_serper_fails_xkiro_succeeds_gemini_fails_ministral_succeeds(self):
        """TEST 4: Serper fails, xKiro succeeds, Gemini fails -> Ministral uses xKiro evidence -> engine = xkiro_ministral."""
        mock_xkiro_results = {
            "results": [
                {
                    "title": "Fusion Reactor Overview",
                    "url": "https://iter.org/fusion",
                    "snippet": "Global fusion roadmap targets commercial pilots by 2035.",
                    "source": "iter.org"
                }
            ]
        }

        with patch.object(self.engine.serper, 'search_web', side_effect=Exception("HTTP 500 Internal Server Error")):
            with patch.object(self.engine.xkiro, 'search_web', return_value=mock_xkiro_results) as mock_xkiro_search:
                with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                    mock_client = MagicMock()
                    mock_client.models.generate_content.side_effect = Exception("503 Service Unavailable")
                    mock_client_getter.return_value = mock_client

                    with patch.object(self.engine.xkiro, 'chat', return_value={
                        "content": "# Answer\nMinistral output using xKiro evidence [S1].\n\n## Key Findings\n- ITER [S1]"
                    }) as mock_ministral_chat:
                        res = self.engine.run_quick_research("Fusion roadmap")
                        self.assertTrue(res["success"])
                        self.assertEqual(res["metadata"]["quick_engine"], "xkiro_ministral")
                        self.assertEqual(res["metadata"]["search_provider"], "xkiro")
                        self.assertEqual(res["metadata"]["synthesis_provider"], "mistralai/ministral-8b")
                        self.assertTrue(res["metadata"]["fallback_triggered"])
                        self.assertIn("serper_server_error", res["metadata"]["fallback_reason"])
                        self.assertIn("gemini_server_error", res["metadata"]["fallback_reason"])
                        mock_xkiro_search.assert_called_once()
                        mock_ministral_chat.assert_called_once()

    def test_05_serper_fails_xkiro_circuit_breaker_open(self):
        """TEST 5: Serper fails, xKiro circuit breaker open -> fails cleanly without calling xKiro."""
        self.engine.xkiro_search_circuit_open = True
        self.engine.xkiro_search_circuit_reason = "insufficient_balance"

        with patch.object(self.engine.serper, 'search_web', side_effect=Exception("HTTP 429 Rate limit")):
            with patch.object(self.engine.xkiro, 'search_web') as mock_xkiro_search:
                res = self.engine.run_quick_research("Test question")
                self.assertFalse(res["success"])
                self.assertEqual(res["metadata"]["quick_engine"], "failed")
                mock_xkiro_search.assert_not_called()

    def test_06_good_serper_snippets_zero_page_fetches(self):
        """TEST 6: Good Serper snippets -> full_page_fetches = 0."""
        mock_serper_results = {
            "results": [
                {
                    "title": "Good Snippet 1",
                    "url": "https://a.com/1",
                    "snippet": "This is a detailed snippet that has plenty of characters to explain battery tech.",
                    "source": "a.com"
                }
            ]
        }
        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "Summary of solid state battery findings based on retrieved evidence [S1]. "
            "Extensive laboratory trials demonstrate high conductivity and thermal stability.\n\n"
            "## Sources\n- [S1] Good Snippet 1 - https://a.com/1"
        )

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results):
            with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.return_value = mock_gemini_resp
                mock_client_getter.return_value = mock_client

                res = self.engine.run_quick_research("Battery question")
                self.assertEqual(res["metadata"]["full_page_fetches"], 0)

    def test_07_weak_snippets_optional_fetch_max_one(self):
        """TEST 7: Weak snippets (<80 chars total) -> optional fetch <= 1."""
        mock_serper_results = {
            "results": [
                {
                    "title": "Official NASA Report",
                    "url": "https://nasa.gov/battery",
                    "snippet": "Short.",  # 6 chars
                    "source": "nasa.gov"
                }
            ]
        }
        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "NASA report confirms development of high reliability solid-state cells for spaceflight [S1]. "
            "Validation milestones indicate flight readiness by next year.\n\n"
            "## Sources\n- [S1] Official NASA Report - https://nasa.gov/battery"
        )

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results):
            with patch.object(self.engine.xkiro, 'fetch_pages', return_value={
                "results": [{"url": "https://nasa.gov/battery", "success": True, "content": "Full NASA battery report."}]
            }) as mock_fetch:
                with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                    mock_client = MagicMock()
                    mock_client.models.generate_content.return_value = mock_gemini_resp
                    mock_client_getter.return_value = mock_client

                    res = self.engine.run_quick_research("NASA battery")
                    self.assertEqual(res["metadata"]["full_page_fetches"], 1)
                    mock_fetch.assert_called_once()

    def test_08_quick_claim_analysis_calls_zero(self):
        """TEST 8: QUICK sets claim_analysis_calls = 0 and claim_llm_skipped = True."""
        mock_serper_results = {
            "results": [
                {"title": "Title", "url": "https://a.com", "snippet": "A rich informative snippet with lots of facts.", "source": "a.com"}
            ]
        }
        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "Quick summary of technical achievements based on verified sources [S1]. "
            "Efficiency gains and throughput improvements confirmed across all parameters.\n\n"
            "## Sources\n- [S1] Title - https://a.com"
        )

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results):
            with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.return_value = mock_gemini_resp
                mock_client_getter.return_value = mock_client

                res = self.engine.run_quick_research("Query")
                self.assertEqual(res["metadata"]["claim_analysis_calls"], 0)
                self.assertTrue(res["metadata"]["claim_llm_skipped"])

    def test_09_unknown_citation_stripped(self):
        """TEST 9: Unknown citation [S99] is repaired/removed -> zero invalid citations."""
        valid_ids = ["S1", "S2"]
        raw = "Report with [S1], [S2], and fabricated [S99] or [S45]."
        cleaned, cited = validate_quick_citations(raw, valid_ids)
        self.assertIn("[S1]", cleaned)
        self.assertIn("[S2]", cleaned)
        self.assertNotIn("[S99]", cleaned)
        self.assertNotIn("[S45]", cleaned)
        self.assertEqual(set(cited), {"S1", "S2"})

    def test_10_one_user_request_one_api_call(self):
        """TEST 10: run_quick_research returns stable requestId and metadata."""
        mock_serper_results = {
            "results": [
                {"title": "Title", "url": "https://a.com", "snippet": "Informative snippet.", "source": "a.com"}
            ]
        }
        mock_gemini_resp = MagicMock()
        mock_gemini_resp.text = (
            "# Answer\n"
            "Answer details confirming successful execution of single request cycle [S1]. "
            "Data validation complete with no extra calls.\n\n"
            "## Sources\n- [S1] Title - https://a.com"
        )

        with patch.object(self.engine.serper, 'search_web', return_value=mock_serper_results):
            with patch.object(self.engine, '_get_gemini_client') as mock_client_getter:
                mock_client = MagicMock()
                mock_client.models.generate_content.return_value = mock_gemini_resp
                mock_client_getter.return_value = mock_client

                res = self.engine.run_quick_research("Test Question", request_id="custom-req-123")
                self.assertEqual(res["requestId"], "custom-req-123")
                self.assertEqual(res["metadata"]["requestId"], "custom-req-123")

    def test_11_standard_pipeline_unchanged(self):
        """TEST 11: STANDARD pipeline retains 3 subqueries, SearXNG+xKiro+Serper search, and max 5 fetch pages."""
        self.assertEqual(DEPTH_PROFILES["standard"]["subqueries_count"], 3)
        self.assertEqual(DEPTH_PROFILES["standard"]["providers"], ["searxng", "xkiro", "serper"])
        self.assertEqual(DEPTH_PROFILES["standard"]["max_fetch_pages"], 5)

    def test_12_deep_pipeline_unchanged(self):
        """TEST 12: DEEP pipeline retains 4 subqueries, SearXNG+xKiro+Serper+Exa search, and max 8 fetch pages."""
        self.assertEqual(DEPTH_PROFILES["deep"]["subqueries_count"], 4)
        self.assertEqual(DEPTH_PROFILES["deep"]["providers"], ["searxng", "xkiro", "serper", "exa"])
        self.assertEqual(DEPTH_PROFILES["deep"]["max_fetch_pages"], 8)


if __name__ == "__main__":
    unittest.main(verbosity=2)
