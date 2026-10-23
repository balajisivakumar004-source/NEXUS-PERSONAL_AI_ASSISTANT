"""
Mock Test Suite for Source Diversity & Primary-Source Preference Selection
==========================================================================
Validates classification, primary source detection, domain limits,
and multi-category evidence balancing without consuming live API credits.
"""

import sys
import os
import unittest
from unittest.mock import MagicMock

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import (
    ResearchEngine,
    classify_source_type,
    detect_primary_source,
    extract_domain
)


class TestSourceDiversitySelection(unittest.TestCase):

    def setUp(self):
        self.mock_xkiro = MagicMock()
        self.mock_serper = MagicMock()
        self.mock_exa = MagicMock()
        self.mock_jina = MagicMock()

        self.engine = ResearchEngine(
            xkiro=self.mock_xkiro,
            serper=self.mock_serper,
            exa=self.mock_exa,
            jina_reader=self.mock_jina
        )

    def test_classification_and_primary_detection(self):
        """Verifies deterministic classification across different source categories."""
        items = [
            ({"url": "https://www.nature.com/articles/s41467-026-78129-0", "title": "Layered composite electrolyte"}, "academic", True),
            ({"url": "https://www.energy.gov/eere/vehicles/articles/battery500", "title": "DOE Battery500 Report"}, "official", True),
            ({"url": "https://www.w3.org/TR/webgpu/", "title": "WebGPU Specification"}, "standards", True),
            ({"url": "https://ir.quantumscape.com/press-releases/news-details/2026/solid-state", "title": "QuantumScape Announces Solid-State Breakthrough"}, "company_primary", True),
            ({"url": "https://spectrum.ieee.org/solid-state-battery-analysis", "title": "Solid State Battery In-Depth Analysis"}, "technical_publication", False),
            ({"url": "https://www.reuters.com/business/autos-transportation/toyota-solid-state-2026-05-10/", "title": "Toyota plans solid state EV line"}, "news", False),
            ({"url": "https://www.reddit.com/r/electricvehicles/comments/solid_state", "title": "What do you think of solid state batteries?"}, "community", False),
            ({"url": "https://medium.com/@batteryfan/my-thoughts-on-batteries", "title": "My Battery Blog"}, "blog", False)
        ]

        for item, exp_type, exp_prim in items:
            st = classify_source_type(item)
            prim = detect_primary_source(item, st)
            self.assertEqual(st, exp_type, f"Failed type for {item['url']}: expected {exp_type}, got {st}")
            self.assertEqual(prim, exp_prim, f"Failed primary flag for {item['url']}: expected {exp_prim}, got {prim}")

    def test_scenario_1_same_domain_saturation_capped(self):
        """5 high-scoring results from the same domain must not crowd out good alternatives in DEEP mode."""
        candidates = [
            {"title": "Article A1", "url": "https://techblog.com/a1", "score": 90.0, "source_type": "technical_publication", "domain": "techblog.com"},
            {"title": "Article A2", "url": "https://techblog.com/a2", "score": 89.0, "source_type": "technical_publication", "domain": "techblog.com"},
            {"title": "Article A3", "url": "https://techblog.com/a3", "score": 88.0, "source_type": "technical_publication", "domain": "techblog.com"},
            {"title": "Article A4", "url": "https://techblog.com/a4", "score": 87.0, "source_type": "technical_publication", "domain": "techblog.com"},
            {"title": "Article A5", "url": "https://techblog.com/a5", "score": 86.0, "source_type": "technical_publication", "domain": "techblog.com"},
            {"title": "Nature Study", "url": "https://nature.com/article1", "score": 84.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com"},
            {"title": "Reuters News", "url": "https://reuters.com/news1", "score": 82.0, "source_type": "news", "domain": "reuters.com"},
            {"title": "Ars Tech", "url": "https://arstechnica.com/art1", "score": 80.0, "source_type": "technical_publication", "domain": "arstechnica.com"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=5, depth="deep")
        
        # Max 2 from techblog.com
        techblog_count = sum(1 for s in selected if "techblog.com" in s["url"])
        self.assertLessEqual(techblog_count, 2, f"Expected <= 2 techblog sources, got {techblog_count}")
        self.assertEqual(len(selected), 5)
        
        # Nature and Reuters should be selected
        selected_urls = [s["url"] for s in selected]
        self.assertIn("https://nature.com/article1", selected_urls)
        self.assertIn("https://reuters.com/news1", selected_urls)
        self.assertGreaterEqual(telemetry["unique_domains_selected"], 3)

    def test_scenario_2_academic_source_retained_over_blogs(self):
        """A strong academic source is retained over multiple lower-diversity blog posts."""
        candidates = [
            {"title": "Blog Post 1", "url": "https://medium.com/p1", "score": 75.0, "source_type": "blog", "domain": "medium.com"},
            {"title": "Blog Post 2", "url": "https://medium.com/p2", "score": 74.0, "source_type": "blog", "domain": "medium.com"},
            {"title": "Blog Post 3", "url": "https://substack.com/p3", "score": 73.0, "source_type": "blog", "domain": "substack.com"},
            {"title": "Nature Energy Paper", "url": "https://nature.com/energy1", "score": 71.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=3, depth="deep")
        selected_urls = [s["url"] for s in selected]
        self.assertIn("https://nature.com/energy1", selected_urls)
        self.assertEqual(telemetry["primary_sources_selected"], 1)

    def test_scenario_3_official_source_boost_over_pure_news(self):
        """An official DOE/NASA report slightly below a general news score receives primary preference."""
        candidates = [
            {"title": "BBC News", "url": "https://bbc.com/article1", "score": 80.0, "source_type": "news", "domain": "bbc.com"},
            {"title": "Reuters News", "url": "https://reuters.com/article2", "score": 79.0, "source_type": "news", "domain": "reuters.com"},
            {"title": "WSJ News", "url": "https://wsj.com/article3", "score": 78.0, "source_type": "news", "domain": "wsj.com"},
            {"title": "DOE Battery Study", "url": "https://energy.gov/battery500", "score": 76.0, "source_type": "official", "is_primary_source": True, "domain": "energy.gov"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=3, depth="deep")
        selected_urls = [s["url"] for s in selected]
        self.assertIn("https://energy.gov/battery500", selected_urls)
        self.assertGreaterEqual(telemetry["primary_sources_selected"], 1)

    def test_scenario_4_single_domain_fallback(self):
        """When only one domain is available, selection still works cleanly without breaking."""
        candidates = [
            {"title": "Nature 1", "url": "https://nature.com/1", "score": 85.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com"},
            {"title": "Nature 2", "url": "https://nature.com/2", "score": 82.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com"},
            {"title": "Nature 3", "url": "https://nature.com/3", "score": 78.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=3, depth="deep")
        self.assertEqual(len(selected), 3)
        self.assertEqual(telemetry["unique_domains_selected"], 1)

    def test_scenario_5_low_quality_primary_not_forced_over_strong_sources(self):
        """A very low-scoring / irrelevant primary source must NOT override high-quality relevant evidence."""
        candidates = [
            {"title": "Reuters In-Depth", "url": "https://reuters.com/1", "score": 92.0, "source_type": "news", "domain": "reuters.com"},
            {"title": "Ars Technica Analysis", "url": "https://arstechnica.com/2", "score": 90.0, "source_type": "technical_publication", "domain": "arstechnica.com"},
            {"title": "Bloomberg Tech", "url": "https://bloomberg.com/3", "score": 88.0, "source_type": "news", "domain": "bloomberg.com"},
            {"title": "Totally Irrelevant Gov Notice", "url": "https://cityhall.gov/parking-notice", "score": 25.0, "source_type": "official", "is_primary_source": True, "domain": "cityhall.gov"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=3, depth="deep")
        selected_urls = [s["url"] for s in selected]
        self.assertNotIn("https://cityhall.gov/parking-notice", selected_urls)
        self.assertIn("https://reuters.com/1", selected_urls)
        self.assertIn("https://arstechnica.com/2", selected_urls)
        self.assertIn("https://bloomberg.com/3", selected_urls)

    def test_scenario_6_standard_mode_lighter_diversity(self):
        """STANDARD mode enforces domain cap with lighter category penalties."""
        candidates = [
            {"title": "Doc 1", "url": "https://site.com/1", "score": 85.0, "source_type": "news", "domain": "site.com"},
            {"title": "Doc 2", "url": "https://site.com/2", "score": 84.0, "source_type": "news", "domain": "site.com"},
            {"title": "Doc 3", "url": "https://site.com/3", "score": 83.0, "source_type": "news", "domain": "site.com"},
            {"title": "Doc 4", "url": "https://other.com/4", "score": 80.0, "source_type": "technical_publication", "domain": "other.com"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=3, depth="standard")
        self.assertEqual(len(selected), 3)
        site_count = sum(1 for s in selected if "site.com" in s["url"])
        self.assertLessEqual(site_count, 2)
        self.assertIn("https://other.com/4", [s["url"] for s in selected])

    def test_scenario_7_quick_mode_unchanged(self):
        """QUICK mode simply returns top-K candidates directly."""
        candidates = [
            {"title": "Quick 1", "url": "https://site.com/1", "score": 90.0, "source_type": "news", "domain": "site.com"},
            {"title": "Quick 2", "url": "https://site.com/2", "score": 88.0, "source_type": "news", "domain": "site.com"},
            {"title": "Quick 3", "url": "https://other.com/3", "score": 80.0, "source_type": "academic", "domain": "other.com"}
        ]

        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=2, depth="quick")
        self.assertEqual(len(selected), 2)
        self.assertEqual(selected[0]["url"], "https://site.com/1")
        self.assertEqual(selected[1]["url"], "https://site.com/2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
