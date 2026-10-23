"""
Unit and Integration Mock Test Suite for Multi-Provider ResearchEngine
=====================================================================
Tests provider routing for Quick, Standard, and Deep modes, cross-provider
URL deduplication and provenance merging, partial failure resilience,
and citation integrity without consuming live API credits.
"""

import sys
import os
import unittest
from unittest.mock import MagicMock, patch

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import (
    ResearchEngine,
    DEPTH_PROFILES,
    canonicalize_url,
    clean_page_content
)


class TestMultiProviderResearchEngine(unittest.TestCase):

    def setUp(self):
        # Create mock providers
        self.mock_xkiro = MagicMock()
        self.mock_serper = MagicMock()
        self.mock_exa = MagicMock()

        # Default xKiro mocks
        self.mock_xkiro.chat.return_value = {
            "success": True,
            "content": "# Research Report\n\n## Summary\nSolid state batteries show high energy density [S1]. Commercialization challenges remain [S2].\n\n## Sources\n[S1] Nature - https://nature.com/article1\n[S2] Science - https://science.org/article2"
        }
        self.mock_xkiro.search_web.return_value = {
            "success": True,
            "provider": "xkiro",
            "results": [
                {"title": "xKiro Result 1", "url": "https://nature.com/article1?utm_source=test", "snippet": "Solid state battery overview from xKiro", "source": "nature.com"},
                {"title": "xKiro Result 2", "url": "https://science.org/article2", "snippet": "Anode-free design details from xKiro", "source": "science.org"}
            ],
            "usage": {"remainingToday": 15}
        }
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state battery energy density."},
                {"url": "https://science.org/article2", "success": True, "content": "Science article text on manufacturing barriers and safety."}
            ],
            "usage": {"remainingToday": 10}
        }

        # Default Serper mocks
        self.mock_serper.search_web.return_value = {
            "success": True,
            "provider": "serper",
            "results": [
                {"title": "Serper Result 1", "url": "https://nature.com/article1", "snippet": "Richer snippet from Google Search on solid state batteries", "source": "nature.com", "published_date": "2025-06-15"},
                {"title": "Serper Result 3", "url": "https://reuters.com/tech-battery-news", "snippet": "Automakers testing solid-state prototypes in 2025", "source": "reuters.com", "published_date": "2025-08-20"}
            ],
            "credits": 1
        }

        # Default Exa mocks
        self.mock_exa.search_web.return_value = {
            "success": True,
            "provider": "exa",
            "results": [
                {"title": "Exa Neural 1", "url": "https://arxiv.org/abs/2501.12345", "snippet": "Neural search discovery on solid electrolyte conductivity", "source": "arxiv.org", "published_date": "2025-01-10", "score": 0.89}
            ],
            "cost_dollars": {"total": 0.001}
        }

        self.engine = ResearchEngine(
            xkiro=self.mock_xkiro,
            serper=self.mock_serper,
            exa=self.mock_exa
        )

    def test_quick_depth_routing(self):
        """QUICK mode MUST only query xKiro. Serper and Exa MUST NOT be called."""
        res = self.engine.run_research("Solid state batteries", depth="quick")
        
        self.assertTrue(res["success"])
        self.assertEqual(res["depth"], "quick")
        self.mock_xkiro.search_web.assert_called()
        self.mock_serper.search_web.assert_not_called()
        self.mock_exa.search_web.assert_not_called()
        
        meta = res["metadata"]
        self.assertEqual(meta["providers_requested"], ["xkiro"])
        self.assertEqual(meta["providers_succeeded"], ["xkiro"])
        self.assertEqual(meta["providers_failed"], [])

    def test_standard_depth_routing(self):
        """STANDARD mode MUST query xKiro + Serper. Exa MUST NOT be called."""
        res = self.engine.run_research("Solid state batteries", depth="standard")
        
        self.assertTrue(res["success"])
        self.assertEqual(res["depth"], "standard")
        self.mock_xkiro.search_web.assert_called()
        self.mock_serper.search_web.assert_called()
        self.mock_exa.search_web.assert_not_called()
        
        meta = res["metadata"]
        self.assertIn("xkiro", meta["providers_requested"])
        self.assertIn("serper", meta["providers_requested"])
        self.assertNotIn("exa", meta["providers_requested"])
        self.assertIn("xkiro", meta["providers_succeeded"])
        self.assertIn("serper", meta["providers_succeeded"])

    def test_deep_depth_routing(self):
        """DEEP mode MUST query xKiro + Serper + Exa."""
        res = self.engine.run_research("Solid state batteries", depth="deep")
        
        self.assertTrue(res["success"])
        self.assertEqual(res["depth"], "deep")
        self.mock_xkiro.search_web.assert_called()
        self.mock_serper.search_web.assert_called()
        self.mock_exa.search_web.assert_called()
        
        meta = res["metadata"]
        self.assertEqual(set(meta["providers_requested"]), {"xkiro", "serper", "exa"})
        self.assertEqual(set(meta["providers_succeeded"]), {"xkiro", "serper", "exa"})

    def test_cross_provider_url_deduplication_and_provenance(self):
        """Verifies duplicate URLs from different providers merge provenance & enrich snippets."""
        raw_items = [
            {"title": "xKiro Short", "url": "https://nature.com/article1?utm_source=foo", "snippet": "short", "source": "nature.com", "provider": "xkiro", "providers": ["xkiro"]},
            {"title": "Serper Rich", "url": "https://nature.com/article1", "snippet": "A much richer snippet explaining solid-state ions", "source": "nature.com", "published_date": "2025-05-01", "provider": "serper", "providers": ["serper"]}
        ]
        deduped = self.engine.deduplicate_urls(raw_items)
        self.assertEqual(len(deduped), 1)
        item = deduped[0]
        self.assertEqual(item["canonical_url"], "https://nature.com/article1")
        self.assertEqual(set(item["providers"]), {"xkiro", "serper"})
        self.assertEqual(item["snippet"], "A much richer snippet explaining solid-state ions")
        self.assertEqual(item["published_date"], "2025-05-01")

    def test_partial_provider_failure_resilience(self):
        """When one provider fails, research succeeds with remaining providers and logs warning."""
        self.mock_serper.search_web.side_effect = Exception("Serper rate limit exceeded HTTP 429")
        
        res = self.engine.run_research("Solid state batteries", depth="standard")
        
        self.assertTrue(res["success"])
        meta = res["metadata"]
        self.assertIn("serper", meta["providers_failed"])
        self.assertIn("xkiro", meta["providers_succeeded"])
        self.assertTrue(any("serper" in w.lower() for w in meta["warnings"]))

    def test_all_providers_failure(self):
        """When all providers fail, returns success: False with appropriate error."""
        self.mock_xkiro.search_web.side_effect = Exception("xKiro timeout")
        self.mock_serper.search_web.side_effect = Exception("Serper network error")
        
        res = self.engine.run_research("Solid state batteries", depth="standard")
        
        self.assertFalse(res["success"])
        self.assertIn("No usable research sources", res["error"])
        self.assertEqual(set(res["metadata"]["providers_failed"]), {"xkiro", "serper"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
