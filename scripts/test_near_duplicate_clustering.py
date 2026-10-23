"""
Comprehensive Mock Test Suite for Phase 2: Near-Duplicate / Same-Story Clustering
==================================================================================
Tests fingerprinting, pairwise similarity guardrails, cluster grouping,
representative source selection, and cluster penalty integration.
"""

import sys
import os
import unittest
from unittest.mock import MagicMock

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import (
    ResearchEngine,
    canonicalize_url,
    compute_story_fingerprint,
    is_near_duplicate_story
)


class TestNearDuplicateClustering(unittest.TestCase):

    def setUp(self):
        self.mock_xkiro = MagicMock()
        self.mock_serper = MagicMock()
        self.mock_exa = MagicMock()
        self.mock_jina = MagicMock()

        self.mock_xkiro.chat.return_value = {
            "success": True,
            "content": "# Research Report\n\n## Key Findings\nSolid state electrolytes show significant promise [S1]. New manufacturing processes reduce dendrite risks [S2].\n\n## Sources\n[S1] Source 1 - https://example.com/1\n[S2] Source 2 - https://example.com/2"
        }

        self.engine = ResearchEngine(
            xkiro=self.mock_xkiro,
            serper=self.mock_serper,
            exa=self.mock_exa,
            jina_reader=self.mock_jina
        )

    def test_test1_exact_url_dedupe_with_tracking_params(self):
        """TEST 1: Exact URL deduplication strips tracking parameters and collapses identical URLs."""
        raw_results = [
            {"title": "Article A", "url": "https://nature.com/article1?utm_source=twitter&utm_medium=social", "snippet": "A", "provider": "xkiro"},
            {"title": "Article A", "url": "https://nature.com/article1?gclid=12345", "snippet": "A", "provider": "serper"}
        ]
        deduped = self.engine.deduplicate_urls(raw_results)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["canonical_url"], "https://nature.com/article1")
        self.assertEqual(set(deduped[0]["providers"]), {"xkiro", "serper"})

    def test_test2_press_release_rewritten_across_4_blogs(self):
        """TEST 2: Same press release rewritten across 4 blogs is grouped into one cluster."""
        candidates = [
            {"title": "QuantumScape achieves 500 Wh/kg in new solid state battery test", "url": "https://ir.quantumscape.com/press-releases/500wh", "snippet": "QuantumScape today announced its solid state lithium metal cells achieved 500 Wh/kg energy density.", "score": 90.0, "source_type": "company_primary", "is_primary_source": True},
            {"title": "QuantumScape hits 500 Wh/kg milestone with solid state battery", "url": "https://evblog.com/qs-500wh", "snippet": "QuantumScape announced its solid state lithium metal battery achieved 500 Wh/kg energy density in tests.", "score": 75.0, "source_type": "blog", "is_primary_source": False},
            {"title": "Solid state breakthrough: QuantumScape battery reaches 500 Wh/kg", "url": "https://techdigest.net/qs-breakthrough", "snippet": "QuantumScape announced solid state lithium metal cells achieved 500 Wh/kg energy density.", "score": 72.0, "source_type": "news", "is_primary_source": False},
            {"title": "QuantumScape reports 500 Wh/kg solid state battery results", "url": "https://batteryinsider.io/qs-500", "snippet": "QuantumScape solid state lithium metal battery achieved 500 Wh/kg energy density.", "score": 70.0, "source_type": "technical_publication", "is_primary_source": False}
        ]

        clustered, telemetry = self.engine.cluster_near_duplicates(candidates)
        self.assertEqual(telemetry["clusters_created"], 1)
        self.assertEqual(telemetry["multi_source_clusters"], 1)
        self.assertEqual(telemetry["largest_cluster_size"], 4)
        
        # Primary source should be representative
        rep = [c for c in clustered if c["is_cluster_representative"]][0]
        self.assertEqual(rep["url"], "https://ir.quantumscape.com/press-releases/500wh")
        self.assertEqual(rep["is_primary_source"], True)

    def test_test3_independent_reuters_and_ap_reporting(self):
        """TEST 3: Distinct reports with different focus MUST NOT over-cluster."""
        c1 = {"title": "Global battery supply chains face lithium refinery bottlenecks in 2026", "url": "https://reuters.com/supply-chain", "snippet": "Refinery capacities in South America and Australia struggle to meet rising demand from electric vehicle automakers.", "source_type": "news"}
        c2 = {"title": "US Energy Department awards $2 billion for domestic battery component manufacturing", "url": "https://apnews.com/doe-grants", "snippet": "The White House unveiled grants to build cathode and electrolyte facilities across five midwestern states.", "source_type": "news"}

        fp1 = compute_story_fingerprint(c1)
        fp2 = compute_story_fingerprint(c2)
        self.assertFalse(is_near_duplicate_story(fp1, fp2))

    def test_test4_official_release_and_news_rewrite(self):
        """TEST 4: Official company release and news rewrite are grouped, official is representative, news member preserved."""
        candidates = [
            {"title": "Toyota Announces Next-Gen Solid-State Battery Commercialization Roadmap for 2027", "url": "https://global.toyota/newsroom/roadmap", "snippet": "Toyota Motor Corporation today announced plans to mass produce all-solid-state batteries for electric vehicles starting in 2027.", "score": 92.0, "source_type": "company_primary", "is_primary_source": True},
            {"title": "Toyota plans to roll out solid-state EV batteries by 2027", "url": "https://reuters.com/business/toyota-solid-state-2027", "snippet": "Toyota Motor Corporation announced plans to mass produce all-solid-state batteries for electric vehicles by 2027.", "score": 88.0, "source_type": "news", "is_primary_source": False}
        ]

        clustered, telemetry = self.engine.cluster_near_duplicates(candidates)
        self.assertEqual(telemetry["clusters_created"], 1)
        self.assertEqual(clustered[0]["cluster_id"], clustered[1]["cluster_id"])
        self.assertTrue(clustered[0]["is_cluster_representative"])
        self.assertFalse(clustered[1]["is_cluster_representative"])
        self.assertEqual(clustered[1]["cluster_representative_url"], "https://global.toyota/newsroom/roadmap")

    def test_test5_independent_academic_papers_not_clustered(self):
        """TEST 5: Two academic papers on the same broad topic with different studies MUST NOT cluster."""
        p1 = {
            "title": "Stress homogenization enabled by a layered composite electrolyte for all-solid-state lithium metal batteries",
            "url": "https://nature.com/articles/s41467-026-78129-0",
            "snippet": "We report a layered composite electrolyte architecture that relieves mechanical interfacial stress during high-rate cycling.",
            "source_type": "academic"
        }
        p2 = {
            "title": "Halide-based solid electrolytes with high ionic conductivity for fast-charging solid-state batteries",
            "url": "https://science.org/doi/10.1126/science.abg1234",
            "snippet": "Here we demonstrate a series of halide solid electrolytes achieving 12 mS/cm ionic conductivity at room temperature.",
            "source_type": "academic"
        }

        fp1 = compute_story_fingerprint(p1)
        fp2 = compute_story_fingerprint(p2)
        self.assertFalse(is_near_duplicate_story(fp1, fp2))

    def test_test6_different_manufacturers_with_same_number_not_clustered(self):
        """TEST 6: Two battery stories sharing '500 Wh/kg' but different manufacturers MUST NOT cluster."""
        s1 = {
            "title": "QuantumScape validates 500 Wh/kg solid state battery prototype",
            "url": "https://tech.com/qs-500",
            "snippet": "QuantumScape announced solid state cells reached 500 Wh/kg in testing.",
            "source_type": "technical_publication"
        }
        s2 = {
            "title": "CATL unveils condensed battery delivering 500 Wh/kg for aviation and EVs",
            "url": "https://tech.com/catl-500",
            "snippet": "CATL revealed its condensed matter battery reaching 500 Wh/kg energy density.",
            "source_type": "technical_publication"
        }

        fp1 = compute_story_fingerprint(s1)
        fp2 = compute_story_fingerprint(s2)
        self.assertFalse(is_near_duplicate_story(fp1, fp2))

    def test_test7_portfolio_selection_avoids_duplicate_cluster_members(self):
        """TEST 7: Portfolio selection avoids selecting all 5 sources from one cluster when alternatives exist."""
        # 5 rewrites of Cluster 1 (QuantumScape 500Wh)
        clustered_pool = [
            {"title": "QS 1", "url": "https://ir.quantumscape.com/1", "score": 95.0, "source_type": "company_primary", "is_primary_source": True, "domain": "quantumscape.com", "cluster_id": "C1", "is_cluster_representative": True},
            {"title": "QS 2", "url": "https://blog1.com/2", "score": 94.0, "source_type": "blog", "domain": "blog1.com", "cluster_id": "C1", "is_cluster_representative": False},
            {"title": "QS 3", "url": "https://blog2.com/3", "score": 93.0, "source_type": "blog", "domain": "blog2.com", "cluster_id": "C1", "is_cluster_representative": False},
            {"title": "QS 4", "url": "https://blog3.com/4", "score": 92.0, "source_type": "blog", "domain": "blog3.com", "cluster_id": "C1", "is_cluster_representative": False},
            {"title": "QS 5", "url": "https://blog4.com/5", "score": 91.0, "source_type": "blog", "domain": "blog4.com", "cluster_id": "C1", "is_cluster_representative": False},
            # 3 Distinct independent topics (Cluster C2, C3, C4)
            {"title": "Toyota 2027 Roadmap", "url": "https://toyota.com/roadmap", "score": 88.0, "source_type": "company_primary", "is_primary_source": True, "domain": "toyota.com", "cluster_id": "C2", "is_cluster_representative": True},
            {"title": "Argonne Lab Study", "url": "https://anl.gov/study", "score": 87.0, "source_type": "official", "is_primary_source": True, "domain": "anl.gov", "cluster_id": "C3", "is_cluster_representative": True},
            {"title": "Nature Electrolyte Paper", "url": "https://nature.com/paper", "score": 86.0, "source_type": "academic", "is_primary_source": True, "domain": "nature.com", "cluster_id": "C4", "is_cluster_representative": True}
        ]

        selected, telemetry = self.engine.select_diverse_sources(clustered_pool, max_fetch=4, depth="deep")
        
        # In a 4-source selection, C1 should only be chosen once (the representative), leaving room for C2, C3, C4
        c1_count = sum(1 for s in selected if s.get("cluster_id") == "C1")
        self.assertEqual(c1_count, 1, f"Expected exactly 1 C1 member, got {c1_count}")
        self.assertEqual(len(selected), 4)
        selected_clusters = {s.get("cluster_id") for s in selected}
        self.assertEqual(selected_clusters, {"C1", "C2", "C3", "C4"})

    def test_test8_quick_mode_stable(self):
        """TEST 8: Quick mode selection functions cleanly with clustered candidates."""
        candidates = [
            {"title": "A", "url": "https://a.com", "score": 90.0, "cluster_id": "C1", "domain": "a.com"},
            {"title": "B", "url": "https://b.com", "score": 85.0, "cluster_id": "C2", "domain": "b.com"}
        ]
        selected, telemetry = self.engine.select_diverse_sources(candidates, max_fetch=2, depth="quick")
        self.assertEqual(len(selected), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
