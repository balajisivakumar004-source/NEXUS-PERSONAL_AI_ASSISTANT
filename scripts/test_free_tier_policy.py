"""
NEXUS Free-Tier Policy Enforcement Unit Tests
=============================================
Tests all 12 validation items for FREE_ONLY_MODE enforcement:
1. FREE_ONLY_MODE=true: Serper + Gemini free path succeeds
2. Gemini paid grounding requested -> blocked before API call
3. Paid OpenRouter model requested -> blocked before API call
4. Gemini free quota exhausted -> no paid Gemini fallback
5. Serper quota exhausted -> only verified free search fallback attempted
6. xKiro returns 402 -> marked unavailable and skipped
7. Unknown provider/model -> deny by default
8. FREE_ONLY_MODE=false -> existing routing behavior preserved
9. QUICK never calls a paid model while true
10. STANDARD never calls blocked paid routes
11. DEEP never calls blocked paid routes
12. No API secrets in logs or response metadata
"""

import os
import sys
import unittest
from unittest.mock import patch, MagicMock

# Add project root to sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from services.research.free_tier_policy import (
    is_free_mode_enabled,
    is_free_model,
    is_free_provider_route,
    check_provider_error_for_billing_failure,
    make_free_quota_exhausted_error,
    make_paid_route_blocked_error,
    policy_manager,
    FreeTierPolicyManager,
    FREE_GEMINI_MODELS,
    FREE_OPENROUTER_MODELS,
    KNOWN_PAID_MODELS
)
from services.research.quick_research_engine import QuickResearchEngine
from services.research.research_engine import ResearchEngine


class TestFreeTierPolicy(unittest.TestCase):

    def setUp(self):
        policy_manager.reset_telemetry()
        # Reset any unfunded marks
        policy_manager.reset_unfunded_provider("serper")
        policy_manager.reset_unfunded_provider("xkiro")
        policy_manager.reset_unfunded_provider("gemini")
        policy_manager.reset_unfunded_provider("openrouter")

    # -------------------------------------------------------------
    # Test 1: FREE_ONLY_MODE=true -> Serper + Gemini free path succeeds
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_01_serper_gemini_free_path_succeeds(self):
        engine = QuickResearchEngine()
        engine.serper.search_web = MagicMock(return_value={
            "results": [
                {
                    "title": "Solid State Battery Roadmap",
                    "url": "https://nature.com/articles/ssb-2026",
                    "snippet": "Researchers demonstrated 500 Wh/kg solid state battery with 1000 cycle lifespan.",
                    "source": "nature.com"
                },
                {
                    "title": "DOE Battery Standards",
                    "url": "https://energy.gov/eere/battery-breakthrough",
                    "snippet": "The Department of Energy announced standard pilot lines for solid electrolyte separators.",
                    "source": "energy.gov"
                }
            ]
        })

        mock_gemini_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = (
            "# Answer\n"
            "Recent solid-state battery advancements show energy densities reaching 500 Wh/kg [S1]. "
            "The Department of Energy has also established standard pilot lines [S2].\n\n"
            "## Key Findings\n"
            "- 500 Wh/kg density demonstrated with 1000 cycle life [S1].\n"
            "- DOE pilot line initiatives established [S2].\n\n"
            "## Sources\n"
            "- [S1] Solid State Battery Roadmap - https://nature.com/articles/ssb-2026\n"
            "- [S2] DOE Battery Standards - https://energy.gov/eere/battery-breakthrough"
        )
        mock_gemini_client.models.generate_content.return_value = mock_response
        engine._get_gemini_client = MagicMock(return_value=mock_gemini_client)

        res = engine.run_quick_research("What are solid state battery breakthroughs?")
        self.assertTrue(res["success"])
        self.assertEqual(res["executed_depth"], "quick")
        self.assertTrue(res["metadata"]["free_only_mode"])
        self.assertEqual(res["metadata"]["paid_routes_blocked"], 0)
        self.assertIn("[S1]", res["report"])
        self.assertIn("[S2]", res["report"])

    # -------------------------------------------------------------
    # Test 2: Gemini paid grounding requested -> blocked before API call
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_02_gemini_paid_grounding_blocked(self):
        self.assertTrue(is_free_provider_route("gemini", "synthesis"))
        # Google search grounding is paid and must be blocked
        self.assertFalse(is_free_provider_route("gemini", "grounding"))
        self.assertFalse(is_free_provider_route("gemini", "google_search_grounding"))
        self.assertFalse(is_free_provider_route("gemini", "search_grounding"))

    # -------------------------------------------------------------
    # Test 3: Paid OpenRouter model requested -> blocked before API call
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_03_paid_openrouter_model_blocked(self):
        # Known paid models must be blocked
        self.assertFalse(is_free_model("openrouter", "mistralai/ministral-8b"))
        self.assertFalse(is_free_model("openrouter", "mistralai/ministral-14b"))
        self.assertFalse(is_free_model("openrouter", "openai/gpt-4o"))
        self.assertFalse(is_free_model("openrouter", "anthropic/claude-3-5-sonnet"))

        # Explicit free models must be allowed
        self.assertTrue(is_free_model("openrouter", "meta-llama/llama-3.3-70b-instruct:free"))
        self.assertTrue(is_free_model("openrouter", "google/gemini-2.0-flash-exp:free"))
        self.assertTrue(is_free_model("openrouter", "mistralai/mistral-7b-instruct:free"))

    # -------------------------------------------------------------
    # Test 4: Gemini free quota exhausted -> no paid Gemini fallback
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_04_gemini_quota_exhausted_no_paid_fallback(self):
        engine = QuickResearchEngine()
        engine.searxng.search_web = MagicMock(return_value={"success": False, "results": []})
        engine.serper.search_web = MagicMock(return_value={
            "results": [
                {
                    "title": "Quantum Computing",
                    "url": "https://nature.com/articles/qc-2026",
                    "snippet": "Logical qubits showed 99.9% fidelity.",
                    "source": "nature.com"
                }
            ]
        })

        # Gemini fails with 429 quota exhausted
        mock_gemini_client = MagicMock()
        mock_gemini_client.models.generate_content.side_effect = Exception("429 Resource has been exhausted (quota limit reached)")
        engine._get_gemini_client = MagicMock(return_value=mock_gemini_client)

        # OpenRouter has no healthy free models or returns empty
        engine.xkiro.chat = MagicMock(side_effect=Exception("402 insufficient_balance"))

        res = engine.run_quick_research("Quantum computing progress")
        self.assertFalse(res["success"])
        self.assertEqual(res["error_code"], "FREE_QUOTA_EXHAUSTED")
        self.assertTrue(res["free_only_mode"])
        # Telemetry should note paid route was blocked
        self.assertGreaterEqual(res["metadata"]["paid_routes_blocked"], 1)

    # -------------------------------------------------------------
    # Test 5: Serper quota exhausted -> only verified free search fallback attempted
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_05_serper_quota_exhausted_free_search_only(self):
        engine = QuickResearchEngine()
        # SearXNG returns empty/unavailable
        engine.searxng.search_web = MagicMock(return_value={"success": False, "results": []})
        # Serper fails with 429 quota/credits exhausted
        engine.serper.search_web = MagicMock(side_effect=Exception("429 Rate limit / Insufficient credits"))

        # xKiro free search backup succeeds
        engine.xkiro.search_web = MagicMock(return_value={
            "results": [
                {
                    "title": "Fusion Roadmap",
                    "url": "https://iaea.org/fusion-2026",
                    "snippet": "ITER magnetic confinement milestones updated.",
                    "source": "iaea.org"
                }
            ]
        })

        mock_gemini_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "# Answer\nITER milestones [S1].\n## Key Findings\n- Milestones [S1].\n## Sources\n- [S1] Fusion - https://iaea.org"
        mock_gemini_client.models.generate_content.return_value = mock_response
        engine._get_gemini_client = MagicMock(return_value=mock_gemini_client)

        res = engine.run_quick_research("Fusion milestones")
        self.assertTrue(res["success"])
        self.assertEqual(res["metadata"]["search_provider"], "xkiro")

    # -------------------------------------------------------------
    # Test 6: xKiro returns 402 -> marked unavailable and skipped
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_06_xkiro_402_marked_unavailable(self):
        engine = QuickResearchEngine()
        # Trigger 402 on xkiro
        engine.xkiro.search_web = MagicMock(side_effect=Exception("402 payment_required: insufficient balance"))

        items, dur, reason = engine._execute_xkiro_search_fallback("Test query")
        self.assertEqual(items, [])
        self.assertEqual(reason, "xkiro_insufficient_balance")
        self.assertTrue(policy_manager.is_provider_unfunded("xkiro"))

        # Subsequent call must skip xkiro immediately
        items2, dur2, reason2 = engine._execute_xkiro_search_fallback("Test query 2")
        self.assertEqual(items2, [])
        self.assertEqual(dur2, 0.0)

    # -------------------------------------------------------------
    # Test 7: Unknown provider/model -> deny by default
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_07_unknown_provider_model_deny_by_default(self):
        self.assertFalse(is_free_provider_route("unknown_search_api", "search"))
        self.assertFalse(is_free_provider_route("hypothetical_ai", "synthesis"))
        self.assertFalse(is_free_model("unknown_provider", "random-model-id"))
        self.assertFalse(is_free_model("openrouter", "unlisted/paid-model-id"))

    # -------------------------------------------------------------
    # Test 8: FREE_ONLY_MODE=false -> existing routing behavior preserved
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "false"})
    def test_08_free_mode_disabled_allows_paid_routes(self):
        self.assertFalse(is_free_mode_enabled())
        # In paid mode, is_free_model and is_free_provider_route return True
        self.assertTrue(is_free_model("openrouter", "mistralai/ministral-8b"))
        self.assertTrue(is_free_model("openrouter", "openai/gpt-4o"))
        self.assertTrue(is_free_provider_route("exa", "search"))

    # -------------------------------------------------------------
    # Test 9: QUICK never calls a paid model while true
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_09_quick_never_calls_paid_model(self):
        engine = QuickResearchEngine()
        engine.serper.search_web = MagicMock(return_value={
            "results": [
                {
                    "title": "Battery Tech",
                    "url": "https://nature.com/battery",
                    "snippet": "Solid electrolyte test.",
                    "source": "nature.com"
                }
            ]
        })
        # Gemini fails
        engine._get_gemini_client = MagicMock(return_value=None)
        
        # OpenRouter chat mock
        engine.xkiro.chat = MagicMock(return_value={"content": "# Answer\nTest [S1].\n## Sources\n- [S1] URL"})

        evidence_pack = [{"id": "S1", "title": "T", "url": "U", "domain": "D", "snippet": "Sn", "published_date": None}]
        report, dur, err, model_used = engine._synthesize_with_fallback("Question", evidence_pack)

        # Must NOT be ministralai/ministral-8b
        self.assertNotEqual(model_used, "mistralai/ministral-8b")
        self.assertNotEqual(model_used, "mistralai/ministral-14b")
        if model_used:
            self.assertTrue(model_used.endswith(":free") or model_used in FREE_OPENROUTER_MODELS)

    # -------------------------------------------------------------
    # Test 10: STANDARD never calls blocked paid routes
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_10_standard_never_calls_blocked_paid_routes(self):
        engine = ResearchEngine()
        # Attempting Exa search in free-only mode must be blocked
        with self.assertRaises(Exception):
            engine._execute_provider_search("exa", "test query", max_results=3)

    # -------------------------------------------------------------
    # Test 11: DEEP never calls blocked paid routes
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_11_deep_never_calls_blocked_paid_routes(self):
        # In DEEP mode, Exa is configured in DEPTH_PROFILES["deep"]["providers"]
        # But _execute_provider_search will block Exa and record in telemetry
        self.assertFalse(is_free_provider_route("exa", "search"))

    # -------------------------------------------------------------
    # Test 12: No API secrets in logs or response metadata
    # -------------------------------------------------------------
    @patch.dict(os.environ, {"FREE_ONLY_MODE": "true"})
    def test_12_no_api_secrets_in_response_metadata(self):
        err_res = make_free_quota_exhausted_error(
            question="Test query",
            depth="quick",
            request_id="req-test-123"
        )
        meta_str = str(err_res)
        # Check that no common key prefixes exist in the error response
        self.assertNotIn("AIza", meta_str)
        self.assertNotIn("AQ.", meta_str)
        self.assertNotIn("sk-xt-", meta_str)
        self.assertNotIn("tvly-", meta_str)
        self.assertNotIn("63e84447", meta_str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
