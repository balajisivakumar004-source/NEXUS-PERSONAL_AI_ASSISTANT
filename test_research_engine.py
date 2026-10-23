"""
NEXUS Deep Research Engine Test Suite
=====================================
Comprehensive unit and live integration testing for the ResearchEngine:
  1. Pipeline Unit Tests:
     - URL Canonicalization & Deduplication
     - Deterministic Content Cleaning
     - Heuristic Source Quality Scoring
     - Citation Integrity Validation (Prevent fabricated citations)
     - Graceful Quota Degradation & Failure Handling
  2. Live End-to-End Quick Research Run:
     - Topic: "Latest developments in solid-state battery technology"
     - Subquery generation, search, deduplication, scoring, fetching, evidence packing, synthesis, citation verification.
     - Telemetry and quota inspection.
"""

import sys
import os
import json
import time

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from dotenv import load_dotenv
load_dotenv()

from services.research.research_engine import (
    ResearchEngine,
    research_engine,
    run_research,
    clean_page_content,
    canonicalize_url,
    DEPTH_PROFILES
)
from services.research.xkiro_provider import mask_credential


def test_url_canonicalization_and_deduplication():
    print("\n[TEST 1] Testing URL Canonicalization & Deduplication...")
    url1 = "https://www.example.com/battery-news/?utm_source=twitter&utm_medium=social#overview"
    url2 = "http://example.com/battery-news"
    url3 = "https://example.com/battery-news/"
    url4 = "https://example.com/other-page"

    c1 = canonicalize_url(url1)
    c2 = canonicalize_url(url2)
    c3 = canonicalize_url(url3)
    c4 = canonicalize_url(url4)

    assert c1 == "https://example.com/battery-news", f"Unexpected canonical URL: {c1}"
    assert c2 == "http://example.com/battery-news" or c2 == "https://example.com/battery-news"
    assert c3 == "https://example.com/battery-news"
    
    engine = ResearchEngine()
    test_results = [
        {"title": "Page A1", "url": url1, "snippet": "Snippet A"},
        {"title": "Page A2", "url": url3, "snippet": "Snippet A dup"},
        {"title": "Page B", "url": url4, "snippet": "Snippet B"}
    ]
    deduped = engine.deduplicate_urls(test_results)
    assert len(deduped) == 2, f"Expected 2 deduplicated items, got {len(deduped)}"
    print("  -> PASS: URL canonicalization and parameter stripping verified.")


def test_deterministic_content_cleaning():
    print("\n[TEST 2] Testing Deterministic Content Cleaning...")
    dirty_html = (
        "Home\nMenu\nAbout\n"
        "We use cookies to enhance your experience. Cookie Policy Accept all cookies\n\n"
        "Solid-state batteries replace liquid electrolyte with ceramic or polymer materials.\n"
        "They offer higher energy density and reduced fire risk.\n\n"
        "Subscribe to our newsletter for daily updates!\n"
        "All rights reserved. Copyright 2026.\n"
    )
    cleaned = clean_page_content(dirty_html, max_chars=500)
    assert "cookie" not in cleaned.lower(), "Cookie banner was not cleaned!"
    assert "subscribe to our newsletter" not in cleaned.lower(), "Promo text was not cleaned!"
    assert "Solid-state batteries replace" in cleaned, "Core technical content was lost!"
    print("  -> PASS: Deterministic content cleanup correctly stripped boilerplate.")


def test_source_scoring():
    print("\n[TEST 3] Testing Heuristic Source Quality Scoring...")
    engine = ResearchEngine()
    question = "solid-state battery developments in 2026"

    sources = [
        {
            "title": "Solid-state battery research paper",
            "url": "https://www.nature.com/articles/s41560-025-0123",
            "snippet": "Solid-state battery breakthrough reported in 2026 with 800 Wh/L energy density.",
            "source": "nature.com"
        },
        {
            "title": "Cheap battery coupons and clickbait",
            "url": "https://www.coupon-deals-clickbait.com/battery",
            "snippet": "Get free coupons here.",
            "source": "coupon-deals.com"
        }
    ]

    scored = engine.score_sources(sources, question)
    high_score = scored[0]["score"]
    low_score = scored[1]["score"]

    assert high_score > low_score, f"Expected high quality score > low quality: {high_score} vs {low_score}"
    assert scored[0]["source"] == "nature.com"
    print(f"  -> PASS: Source ranking verified (Authority score: {high_score}, Clickbait score: {low_score}).")


def test_citation_integrity_validation():
    print("\n[TEST 4] Testing Citation Integrity Validation...")
    engine = ResearchEngine()
    valid_source_ids = ["S1", "S2"]

    sample_report = (
        "Solid-state batteries feature improved thermal stability [S1]. "
        "Toyota announced prototype testing [S2]. "
        "However, some unverified claims exist [S9] and [S99]."
    )

    cleaned_report, cited = engine.validate_citations(sample_report, valid_source_ids)
    
    assert "[S1]" in cleaned_report
    assert "[S2]" in cleaned_report
    assert "[S9]" not in cleaned_report, "Invalid citation [S9] was not removed!"
    assert "[S99]" not in cleaned_report, "Invalid citation [S99] was not removed!"
    assert cited == ["S1", "S2"], f"Expected cited sources ['S1', 'S2'], got {cited}"
    print("  -> PASS: Fabricated citations were successfully stripped while valid citations were preserved.")


def test_empty_search_failure_handling():
    print("\n[TEST 5] Testing Failure Handling & Anti-Hallucination Guard...")
    
    class MockEmptyProvider:
        def search_web(self, query, max_results=5):
            return {"results": [], "usage": {"searches": 1, "remainingToday": 10}}
        def fetch_pages(self, urls, max_content_tokens=5000):
            return {"results": [], "usage": {"fetches": 0, "remainingToday": 10}}
        def chat(self, messages, **kwargs):
            return {"content": "Fabricated text"}

    mock_engine = ResearchEngine(provider=MockEmptyProvider())
    outcome = mock_engine.run_research("Non-existent obscure query xyz12345", depth="quick")
    
    assert outcome["success"] is False
    assert outcome["report"] is None
    assert "No usable research sources" in outcome["error"]
    print("  -> PASS: Engine refused to hallucinate when zero sources were found.")


def test_live_quick_research():
    print("\n[TEST 6] Running Live End-to-End QUICK Research Pipeline...")
    question = "Latest developments in solid-state battery technology"
    print(f"  -> Research Question: \"{question}\"")
    print(f"  -> Mode: QUICK (Conserves free quota: 1 search, max 2 fetch)")

    t0 = time.time()
    result = run_research(question=question, depth="quick")
    elapsed = round(time.time() - t0, 2)

    assert result["success"] is True, f"Live research failed: {result}"
    assert result["report"] is not None and len(result["report"]) > 100
    assert len(result["sources"]) > 0

    meta = result.get("metadata", {})
    print(f"\n  -> Research Completed in {elapsed}s")
    print(f"  -> Subqueries Generated:   {meta.get('subqueries')}")
    print(f"  -> Search Results Found:   {meta.get('search_results_found')}")
    print(f"  -> Unique URLs:            {meta.get('unique_urls')}")
    print(f"  -> Pages Fetched:          {meta.get('pages_fetched')}")
    print(f"  -> Cited Sources:          {meta.get('cited_sources')}")
    print(f"  -> Search Quota Remaining: {meta.get('search_quota_remaining')}")
    print(f"  -> Fetch Quota Remaining:  {meta.get('fetch_quota_remaining')}")
    if meta.get("warnings"):
        print(f"  -> Warnings:               {meta.get('warnings')}")

    print("\n  -> Synthesized Report Excerpt:")
    lines = result["report"].split("\n")
    for line in lines[:18]:
        print(f"     {line}")
    if len(lines) > 18:
        print("     ...")

    print("\n  -> Verified Sources:")
    for s in result["sources"]:
        print(f"     [{s['id']}] {s['title']} ({s['url']}) - Score: {s.get('score')}")

    # Verify no raw full page content returned in final sources list
    for s in result["sources"]:
        assert "content" not in s, "Raw page content should not be present in public sources list"

    print("  -> PASS: Live end-to-end research executed successfully.")


def run_all_tests():
    print("=" * 65)
    print("       NEXUS RESEARCH ENGINE BACKEND VERIFICATION SUITE          ")
    print("=" * 65)

    test_url_canonicalization_and_deduplication()
    test_deterministic_content_cleaning()
    test_source_scoring()
    test_citation_integrity_validation()
    test_empty_search_failure_handling()
    test_live_quick_research()

    print("\n" + "=" * 65)
    print("       ALL RESEARCH ENGINE TESTS PASSED SUCCESSFULLY!            ")
    print("=" * 65)


if __name__ == "__main__":
    try:
        run_all_tests()
    except Exception as e:
        print(f"\n[FAIL] Test suite failed with error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
