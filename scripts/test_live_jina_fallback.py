"""
Live Jina Reader Provider & Controlled Fallback Integration Test
================================================================
Performs:
  1. Direct live Jina Reader provider read on https://www.nature.com/articles/s41467-026-78129-0
  2. Controlled fallback integration test (mocking an xKiro fetch failure to avoid wasting xKiro quotas)
     verifying end-to-end integration and citation synthesis with Jina-extracted content.
"""

import sys
import os
import json
import time
from unittest.mock import MagicMock

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.jina_reader_provider import jina_reader_provider, read_url, mask_credential
from services.research.research_engine import ResearchEngine, clean_page_content


def test_live_jina_provider_direct():
    print("=" * 70)
    print("[PART 1] DIRECT LIVE JINA READER PROVIDER TEST")
    print("=" * 70)

    target_url = "https://www.nature.com/articles/s41467-026-78129-0"
    print(f"Target URL: {target_url}")
    print(f"Provider Configured: {jina_reader_provider.is_configured()}")
    print(f"API Key (Masked): {mask_credential(jina_reader_provider.get_api_key())}")

    t0 = time.time()
    res = read_url(target_url, timeout=35)
    elapsed = round(time.time() - t0, 2)

    print(f"\nJina request finished in {elapsed}s")
    print(f"Success: {res.get('success')}")
    print(f"Status Code: {res.get('status_code')}")
    print(f"Title: {res.get('title')}")
    print(f"Extractor: {res.get('extractor')}")
    print(f"Extracted Published Date: {res.get('extracted_published_date')}")
    print(f"Content Length: {len(res.get('content', ''))} characters")
    
    # Assertions
    assert res.get("success") is True, f"Jina read failed: {res.get('error')}"
    assert res.get("extractor") == "jina"
    assert res.get("title") is not None and len(res["title"]) > 10, "Title was not parsed"
    assert len(res.get("content", "")) > 200, "Content returned was too short"
    assert "jina_" not in res.get("content", ""), "SECURITY ALERT: API key leaked in content"

    # Test deterministic cleaner on Jina content
    cleaned = clean_page_content(res["content"])
    print(f"Cleaned Content Length: {len(cleaned)} characters")
    print(f"Cleaned Preview:\n{cleaned[:300]}...\n")
    print("[PASS] Direct Live Jina Reader Provider Test Passed Successfully!")
    return res


def test_controlled_fallback_integration(jina_live_result):
    print("\n" + "=" * 70)
    print("[PART 2] CONTROLLED FALLBACK INTEGRATION TEST (MOCKED XKIRO FAILURE)")
    print("=" * 70)

    target_url = "https://www.nature.com/articles/s41467-026-78129-0"

    # Set up mock xkiro that returns search result for target_url, but FAILS during fetch
    mock_xkiro = MagicMock()
    mock_xkiro.search_web.return_value = {
        "success": True,
        "provider": "xkiro",
        "results": [
            {
                "title": "Stress homogenization enabled by a layered composite electrolyte",
                "url": target_url,
                "snippet": "Nature Communications article on composite electrolyte for all-solid-state lithium metal batteries.",
                "source": "nature.com",
                "published_date": "2026-06-23"
            }
        ],
        "usage": {"remainingToday": 20}
    }
    # Mock xKiro fetch failure (e.g. Cloudflare / 403 / anti-bot block)
    mock_xkiro.fetch_pages.return_value = {
        "success": True,
        "results": [
            {
                "url": target_url,
                "success": False,
                "error": "HTTP 403 Cloudflare Challenge Blocked",
                "content": ""
            }
        ],
        "usage": {"remainingToday": 18}
    }
    # Mock synthesis
    mock_xkiro.chat.return_value = {
        "success": True,
        "content": "# Research Report: Solid-State Electrolyte Stress Homogenization\n\n## Executive Summary\nLayered composite electrolytes effectively relieve mechanical stress in solid-state lithium metal batteries [S1].\n\n## Sources\n[S1] Nature Communications - https://www.nature.com/articles/s41467-026-78129-0"
    }

    # Use the live Jina reader instance
    engine = ResearchEngine(
        xkiro=mock_xkiro,
        jina_reader=jina_reader_provider
    )

    print(f"Running research pipeline with mocked xKiro fetch failure...")
    t0 = time.time()
    res = engine.run_research(
        question="What is stress homogenization in solid-state lithium metal batteries?",
        depth="quick"
    )
    elapsed = round(time.time() - t0, 2)

    print(f"\nResearch pipeline completed in {elapsed}s")
    print(f"Success: {res.get('success')}")

    stats = res.get("metadata", {}).get("extraction_stats", {})
    print(f"Extraction Stats: {json.dumps(stats, indent=2)}")

    assert res.get("success") is True, f"Research failed: {res.get('error')}"
    assert stats.get("xkiro_failed") == 1, "Expected xkiro_failed == 1"
    assert stats.get("jina_fallback_attempted") == 1, "Expected jina_fallback_attempted == 1"
    assert stats.get("jina_fallback_success") == 1, "Expected jina_fallback_success == 1"

    sources = res.get("sources", [])
    assert len(sources) == 1
    src = sources[0]
    print(f"\nExtracted Source Metadata:")
    print(f"  - ID: {src['id']}")
    print(f"  - Title: {src['title']}")
    print(f"  - URL: {src['url']}")
    print(f"  - Extractor: {src['extractor']}")
    print(f"  - Published Date (Original Search): {src['published_date']}")
    print(f"  - Cited in Report: {src['cited']}")

    assert src["extractor"] == "jina", f"Expected extractor == 'jina', got '{src['extractor']}'"
    assert src["id"] == "S1", f"Expected source ID 'S1', got '{src['id']}'"
    assert src["published_date"] == "2026-06-23", "Search published_date was overwritten!"

    print("\n[PASS] Controlled Fallback Integration Test Passed Successfully!")


def main():
    live_res = test_live_jina_provider_direct()
    test_controlled_fallback_integration(live_res)


if __name__ == "__main__":
    main()
