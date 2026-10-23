"""
Unit and Mock Integration Test Suite for Jina Reader Extraction Fallback
========================================================================
Validates all fallback conditions, provenance tracking, date safety, and
error resilience without consuming live API credits.
"""

import sys
import os
import unittest
from unittest.mock import MagicMock, patch

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import (
    ResearchEngine,
    canonicalize_url,
    clean_page_content
)
from services.research.jina_reader_provider import (
    JinaReaderProvider,
    parse_jina_text_response
)


class TestJinaExtractionFallback(unittest.TestCase):

    def setUp(self):
        self.mock_xkiro = MagicMock()
        self.mock_serper = MagicMock()
        self.mock_exa = MagicMock()
        self.mock_jina = MagicMock()

        # LLM Synthesizer Mock
        self.mock_xkiro.chat.return_value = {
            "success": True,
            "content": "# Battery Report\n\n## Key Findings\nSolid state electrolytes enable higher energy density [S1]. Anode-free cells show extended cycle life [S2].\n\n## Sources\n[S1] Nature - https://nature.com/article1\n[S2] Science - https://science.org/article2"
        }

        # Search Mocks
        self.mock_xkiro.search_web.return_value = {
            "success": True,
            "provider": "xkiro",
            "results": [
                {"title": "xKiro Doc 1", "url": "https://nature.com/article1", "snippet": "Solid state overview and specs", "source": "nature.com", "published_date": "2025-01-01"}
            ],
            "usage": {"remainingToday": 15}
        }
        self.mock_serper.search_web.return_value = {
            "success": True,
            "provider": "serper",
            "results": [
                {"title": "Serper Doc 2", "url": "https://science.org/article2", "snippet": "Anode-free breakthrough details", "source": "science.org", "published_date": "2025-02-02"}
            ],
            "credits": 1
        }

        # Jina is configured by default
        self.mock_jina.is_configured.return_value = True

        self.engine = ResearchEngine(
            xkiro=self.mock_xkiro,
            serper=self.mock_serper,
            exa=self.mock_exa,
            jina_reader=self.mock_jina
        )

    def test_jina_response_parser(self):
        """Tests parsing of Jina header and body."""
        raw_jina = (
            "Title: Advanced Lithium Metal Batteries\n"
            "URL Source: https://nature.com/article1\n"
            "Published Time: 2026-06-23T02:00:00Z\n\n"
            "Markdown Content:\n"
            "# Article Content\n"
            "We demonstrate high performance solid electrolytes with stress homogenization across interfaces."
        )
        parsed = parse_jina_text_response(raw_jina, "https://nature.com/article1")
        self.assertEqual(parsed["title"], "Advanced Lithium Metal Batteries")
        self.assertEqual(parsed["url_source"], "https://nature.com/article1")
        self.assertEqual(parsed["extracted_published_date"], "2026-06-23T02:00:00Z")
        self.assertIn("We demonstrate high performance", parsed["content"])
        self.assertNotIn("Title: Advanced", parsed["content"])

    def test_scenario_1_xkiro_succeeds_jina_called_zero_times(self):
        """When xKiro fetch succeeds for all pages, Jina must NOT be called."""
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state batteries providing comprehensive details on energy density."},
                {"url": "https://science.org/article2", "success": True, "content": "Science article text on anode-free technology demonstrating extended cycle life and thermal stability."}
            ],
            "usage": {"remainingToday": 10}
        }

        res = self.engine.run_research("Solid state batteries", depth="standard")
        self.assertTrue(res["success"])
        self.mock_jina.read_url.assert_not_called()

        stats = res["metadata"]["extraction_stats"]
        self.assertEqual(stats["xkiro_success"], 2)
        self.assertEqual(stats["xkiro_failed"], 0)
        self.assertEqual(stats["jina_fallback_attempted"], 0)
        self.assertEqual(stats["jina_fallback_success"], 0)

        for src in res["sources"]:
            self.assertEqual(src["extractor"], "xkiro")

    def test_scenario_2_and_3_one_xkiro_fails_jina_fallback_succeeds(self):
        """When one xKiro fetch fails, Jina is called for that URL only and succeeds."""
        # xKiro succeeds for article1, fails for article2
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state batteries providing comprehensive details on energy density."},
                {"url": "https://science.org/article2", "success": False, "error": "HTTP 403 Cloudflare Block", "content": ""}
            ]
        }

        self.mock_jina.read_url.return_value = {
            "success": True,
            "url": "https://science.org/article2",
            "title": "Science Anode-Free Report",
            "content": "Jina extracted content for science article on anode-free cells demonstrating extended cycle life.",
            "published_date": None,
            "extracted_published_date": "2026-05-10",
            "error": None,
            "extractor": "jina"
        }

        res = self.engine.run_research("Solid state batteries", depth="standard")
        self.assertTrue(res["success"])

        # Jina called exactly once for article2
        self.mock_jina.read_url.assert_called_once_with("https://science.org/article2")

        stats = res["metadata"]["extraction_stats"]
        self.assertEqual(stats["xkiro_success"], 1)
        self.assertEqual(stats["xkiro_failed"], 1)
        self.assertEqual(stats["jina_fallback_attempted"], 1)
        self.assertEqual(stats["jina_fallback_success"], 1)
        self.assertEqual(stats["jina_fallback_failed"], 0)

        # Check source extractors
        sources = {s["url"]: s for s in res["sources"]}
        self.assertEqual(sources["https://nature.com/article1"]["extractor"], "xkiro")
        self.assertEqual(sources["https://science.org/article2"]["extractor"], "jina")

        # Check source ID preservation
        self.assertEqual(sources["https://nature.com/article1"]["id"], "S1")
        self.assertEqual(sources["https://science.org/article2"]["id"], "S2")

        # Check date safety: search provider date (2025-02-02) preserved, not replaced by Jina (2026-05-10)
        self.assertEqual(sources["https://science.org/article2"]["published_date"], "2025-02-02")

    def test_scenario_4_jina_also_fails_graceful_degradation(self):
        """When Jina also fails, source is dropped/marked failed, but research continues with remaining source."""
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state batteries providing comprehensive details on energy density."},
                {"url": "https://science.org/article2", "success": False, "error": "HTTP 403 Block", "content": ""}
            ]
        }

        self.mock_jina.read_url.return_value = {
            "success": False,
            "url": "https://science.org/article2",
            "content": "",
            "error": "HTTP 429 Rate limit exceeded",
            "extractor": "jina"
        }

        res = self.engine.run_research("Solid state batteries", depth="standard")
        self.assertTrue(res["success"])
        self.assertEqual(len(res["sources"]), 1)
        self.assertEqual(res["sources"][0]["id"], "S1")
        self.assertEqual(res["sources"][0]["extractor"], "xkiro")

        stats = res["metadata"]["extraction_stats"]
        self.assertEqual(stats["xkiro_failed"], 1)
        self.assertEqual(stats["jina_fallback_attempted"], 1)
        self.assertEqual(stats["jina_fallback_failed"], 1)

    def test_scenario_5_multiple_failures_route_correctly(self):
        """Only failed URLs are sent to Jina."""
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": False, "error": "Timeout", "content": ""},
                {"url": "https://science.org/article2", "success": False, "error": "Empty", "content": ""}
            ]
        }

        self.mock_jina.read_url.side_effect = lambda url: {
            "success": True,
            "url": url,
            "content": f"Jina content for {url} with full paragraphs and detailed technical evidence.",
            "extractor": "jina"
        }

        res = self.engine.run_research("Solid state batteries", depth="standard")
        self.assertTrue(res["success"])
        self.assertEqual(self.mock_jina.read_url.call_count, 2)
        stats = res["metadata"]["extraction_stats"]
        self.assertEqual(stats["jina_fallback_attempted"], 2)
        self.assertEqual(stats["jina_fallback_success"], 2)

    def test_scenario_6_jina_timeout_resilience(self):
        """Jina exception does not crash the entire research pipeline."""
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state batteries providing comprehensive details on energy density."},
                {"url": "https://science.org/article2", "success": False, "error": "HTTP 500", "content": ""}
            ]
        }

        self.mock_jina.read_url.side_effect = Exception("Jina connection timeout")

        res = self.engine.run_research("Solid state batteries", depth="standard")
        self.assertTrue(res["success"])
        self.assertEqual(len(res["sources"]), 1)

    def test_scenario_7_missing_jina_api_key(self):
        """When Jina is unconfigured, xKiro successes work normally."""
        self.mock_jina.is_configured.return_value = False
        self.mock_xkiro.fetch_pages.return_value = {
            "success": True,
            "results": [
                {"url": "https://nature.com/article1", "success": True, "content": "Nature article text on solid state batteries providing comprehensive details on energy density."}
            ]
        }

        res = self.engine.run_research("Solid state batteries", depth="quick")
        self.assertTrue(res["success"])
        self.mock_jina.read_url.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
