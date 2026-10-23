"""
Unit Tests for score_quick_source in Quick Research Engine
Covers:
1. Complete source
2. Missing snippet
3. Missing title
4. Empty item
5. Highly relevant short source
6. Irrelevant long source
7. Dated source (2026/2025/2024/2023)
8. Source with None fields
"""

import os
import sys

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.quick_research_engine import score_quick_source


def run_tests():
    print("=" * 60)
    print("RUNNING QUICK SOURCE SCORING TESTS")
    print("=" * 60)

    passed = 0
    total = 8

    # 1. Complete source
    item1 = {
        "title": "Solid-State Battery Progress",
        "url": "https://nature.com/articles/s41586",
        "snippet": "Recent advancements in sulfide solid-state electrolytes show 500 Wh/kg energy density.",
        "source_type": "academic",
        "published_date": "2026-01-15",
        "relevance_score": 0.90
    }
    score1 = score_quick_source(item1)
    assert isinstance(score1, float) and score1 > 100.0, f"Expected high score for academic source, got {score1}"
    print(f"Test 1 [Complete Source]: PASS (Score: {score1})")
    passed += 1

    # 2. Missing snippet
    item2 = {
        "title": "Battery News Update",
        "url": "https://battery-news.com/update",
        "source_type": "technical_publication",
        "published_date": "2025-05-10",
        "relevance_score": 0.80
    }
    score2 = score_quick_source(item2)
    assert isinstance(score2, float) and score2 > 0, f"Expected valid float, got {score2}"
    print(f"Test 2 [Missing Snippet]: PASS (Score: {score2})")
    passed += 1

    # 3. Missing title
    item3 = {
        "url": "https://reuters.com/business",
        "snippet": "Global energy transition milestones.",
        "source_type": "news",
        "published_date": "2024-11-20",
        "relevance_score": 0.70
    }
    score3 = score_quick_source(item3)
    assert isinstance(score3, float) and score3 > 0, f"Expected valid float, got {score3}"
    print(f"Test 3 [Missing Title]: PASS (Score: {score3})")
    passed += 1

    # 4. Empty item
    score4 = score_quick_source({})
    assert isinstance(score4, float) and score4 == 0.0, f"Expected 0.0 for empty item, got {score4}"
    print(f"Test 4 [Empty Item]: PASS (Score: {score4})")
    passed += 1

    # 5. Highly relevant short source vs 6. Irrelevant long source
    item_relevant_short = {
        "title": "Liquid Nitrogen Boiling Point - Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Liquid_nitrogen",
        "snippet": "77 K (-196 °C; -320 °F)",
        "source_type": "general",
        "relevance_score": 0.95
    }
    item_irrelevant_long = {
        "title": "Scholarship Form UP Portal Application Status",
        "url": "https://scholarship.up.gov.in/portal",
        "snippet": "A" * 1500,  # Very long snippet
        "source_type": "official",
        "relevance_score": 0.10  # Low relevance / spam
    }
    score_rel = score_quick_source(item_relevant_short)
    score_irrel = score_quick_source(item_irrelevant_long)
    assert score_rel > score_irrel, f"Relevant short ({score_rel}) MUST outrank irrelevant long ({score_irrel})"
    print(f"Test 5 & 6 [Relevance Priority]: PASS (Rel Short: {score_rel} vs Irrel Long: {score_irrel})")
    passed += 2

    # 7. Dated source
    item_2026 = {"source_type": "news", "published_date": "2026-02-01"}
    item_2023 = {"source_type": "news", "published_date": "2023-01-01"}
    score_2026 = score_quick_source(item_2026)
    score_2023 = score_quick_source(item_2023)
    assert score_2026 > score_2023, f"2026 source ({score_2026}) should score higher than 2023 ({score_2023})"
    print(f"Test 7 [Dated Source Recency]: PASS (2026: {score_2026} > 2023: {score_2023})")
    passed += 1

    # 8. Source with None fields
    item_none = {
        "title": None,
        "url": None,
        "snippet": None,
        "content": None,
        "source_type": None,
        "published_date": None,
        "relevance_score": None
    }
    score_none = score_quick_source(item_none)
    assert isinstance(score_none, float) and score_none > 0, f"Expected safe float, got {score_none}"
    print(f"Test 8 [All None Fields]: PASS (Score: {score_none})")
    passed += 1

    print("=" * 60)
    print(f"RESULTS: {passed}/{total} PASSED (100%)")
    print("=" * 60)
    return passed == total


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
