"""
NEXUS SearXNG Provider Integration Verification Suite
=====================================================
Validates SearXNG provider registration, routing priority, normalization format,
fallback behavior, free tier policy compliance, and engine integrations.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.providers.searxng_provider import SearxNGProvider, searxng_provider
from core.providers.search_router import SearchProviderRouter, FREE_SEARCH_PROVIDERS
from core.providers.manager import APIProviderManager
from services.research.free_tier_policy import (
    is_free_provider_route,
    FREE_SEARCH_PROVIDERS as POLICY_FREE_SEARCH_PROVIDERS
)
from services.research.quick_research_engine import QuickResearchEngine
from services.research.research_engine import ResearchEngine, DEPTH_PROFILES


class TestSearxNGIntegration(unittest.TestCase):

    def test_searxng_provider_basics(self):
        """Test SearXNG provider initialization, config reloading, and availability."""
        p = SearxNGProvider()
        self.assertTrue(p.is_available())
        self.assertEqual(p.base_url, os.environ.get("SEARXNG_URL", "http://127.0.0.1:8888").rstrip("/"))

        p.reload_config()
        self.assertTrue(p.is_available())

    def test_router_registration_and_free_allowlist(self):
        """Test SearXNG registration in SearchProviderRouter and FREE_SEARCH_PROVIDERS."""
        router = SearchProviderRouter()
        self.assertIn("searxng", router.providers)
        self.assertIsInstance(router.providers["searxng"], SearxNGProvider)
        self.assertIn("searxng", FREE_SEARCH_PROVIDERS)
        self.assertIn("searxng", POLICY_FREE_SEARCH_PROVIDERS)
        self.assertTrue(is_free_provider_route("searxng", "search"))
        self.assertTrue(is_free_provider_route("searx", "search"))

    def test_manager_registration(self):
        """Test SearXNG provider initialized in ProviderManager."""
        manager = APIProviderManager()
        self.assertTrue(hasattr(manager, "searxng"))
        self.assertIn("searxng", manager.search_router.providers)

    def test_searxng_normalized_search_format(self):
        """Test that SearXNG output format matches normalized requirements."""
        mock_results = {
            "results": [
                {
                    "title": "Quantum Computing Breakthrough",
                    "url": "https://nature.com/articles/quantum123",
                    "content": "Researchers have demonstrated error correction in superconducting qubits.",
                    "engine": "google",
                    "score": 0.95,
                    "publishedDate": "2026-03-01"
                }
            ]
        }

        with patch.object(searxng_provider._session, "get") as mock_get:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = mock_results
            mock_get.return_value = mock_resp

            res = searxng_provider.search(query="quantum computing", max_results=2)
            self.assertTrue(res.get("success"))
            self.assertEqual(res.get("provider"), "searxng")
            self.assertEqual(res.get("status"), "SEARCH_SUCCESS")
            self.assertEqual(len(res.get("results", [])), 1)

            item = res["results"][0]
            self.assertEqual(item["title"], "Quantum Computing Breakthrough")
            self.assertEqual(item["url"], "https://nature.com/articles/quantum123")
            self.assertEqual(item["domain"], "nature.com")
            self.assertEqual(item["source"], "nature.com")
            self.assertIn("qubits", item["snippet"])
            self.assertIn("qubits", item["content"])
            self.assertEqual(item["score"], 0.95)
            self.assertEqual(item["engine"], "google")

    def test_router_search_searxng_primary_and_fallback(self):
        """Test SearchProviderRouter executes SearXNG as primary and falls back gracefully."""
        mock_searxng = MagicMock(spec=SearxNGProvider)
        mock_searxng.is_available.return_value = True
        mock_searxng.search.return_value = {
            "provider": "searxng",
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [
                {
                    "title": "Solid State Battery Advances",
                    "url": "https://sciencedirect.com/article/123",
                    "snippet": "Solid state electrolytes show 500 Wh/kg density.",
                    "content": "Solid state electrolytes show 500 Wh/kg density.",
                    "source": "sciencedirect.com",
                    "score": 0.9
                }
            ]
        }

        router = SearchProviderRouter(searxng=mock_searxng)
        out = router.search(query="solid state batteries", max_results=5)
        self.assertTrue(out.get("success"))
        self.assertIn("searxng", out.get("attempted_providers", []))
        self.assertIn("searxng", out.get("successful_providers", []))
        self.assertEqual(len(out.get("results", [])), 1)

    def test_quick_research_engine_prefers_searxng(self):
        """Test QuickResearchEngine attempts SearXNG first before falling back to Serper/xKiro."""
        mock_searxng = MagicMock()
        mock_searxng.search_web.return_value = {
            "provider": "searxng",
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [
                {
                    "title": "NEXUS AI Architecture",
                    "url": "https://nexus-ai.org/docs/arch",
                    "snippet": "NEXUS utilizes SearXNG as the primary free search provider.",
                    "source": "nexus-ai.org",
                    "score": 0.92
                }
            ]
        }
        mock_serper = MagicMock()
        mock_xkiro = MagicMock()

        engine = QuickResearchEngine(
            serper=mock_serper,
            xkiro=mock_xkiro,
            searxng=mock_searxng
        )

        items, dur_ms, err = engine._execute_searxng_search("test question")
        self.assertEqual(len(items), 1)
        self.assertIsNone(err)
        mock_searxng.search_web.assert_called_once_with(query="test question", max_results=5)
        # Serper and xKiro should not have been called for this execution
        mock_serper.search_web.assert_not_called()
        mock_xkiro.search_web.assert_not_called()

    def test_research_engine_depth_profiles_and_execution(self):
        """Test that ResearchEngine depth profiles include searxng first and executes properly."""
        self.assertEqual(DEPTH_PROFILES["quick"]["providers"][0], "searxng")
        self.assertEqual(DEPTH_PROFILES["standard"]["providers"][0], "searxng")
        self.assertEqual(DEPTH_PROFILES["deep"]["providers"][0], "searxng")

        mock_searxng = MagicMock()
        mock_searxng.search_web.return_value = {
            "provider": "searxng",
            "success": True,
            "results": [{"title": "Test Title", "url": "https://example.com/test", "snippet": "Test snippet"}]
        }
        engine = ResearchEngine(searxng=mock_searxng)
        res = engine._execute_provider_search("searxng", "test query", 3)
        self.assertTrue(res.get("success"))
        mock_searxng.search_web.assert_called_once_with(query="test query", max_results=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
