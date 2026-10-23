"""
NEXUS xKiro Research Provider Test Suite
========================================
Validates the reusable xKiro research provider module end-to-end:
  1. Verifies XKIRO_API_KEY is loaded from the environment.
  2. Tests models listing endpoint.
  3. Tests web search endpoint ("latest solid state battery developments", max 3).
  4. Tests web page fetching (first 2 URLs, truncated output, individual error handling).
  5. Tests chat completions with verified free model (mistralai/ministral-14b).
  6. Verifies missing-key error handling and credential safety.
"""

import sys
import os
import json

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from dotenv import load_dotenv
load_dotenv()

from services.research.xkiro_provider import (
    XKiroProvider,
    xkiro_provider,
    get_models,
    search_web,
    fetch_pages,
    chat,
    mask_credential,
    XKiroAuthError,
    XKiroError
)


def run_test():
    print("=" * 65)
    print("       NEXUS RESEARCH SYSTEM - XKIRO PROVIDER TEST SUITE         ")
    print("=" * 65)

    # -------------------------------------------------------------
    # 1. Environment & API Key Verification
    # -------------------------------------------------------------
    print("\n[STEP 1] Checking XKIRO_API_KEY environment configuration...")
    raw_key = os.environ.get("XKIRO_API_KEY", "")
    assert bool(raw_key and raw_key.strip()), "XKIRO_API_KEY is missing or empty in environment!"
    masked = mask_credential(raw_key)
    print(f"  -> PASS: Key detected successfully: {masked} (length: {len(raw_key.strip())})")

    # -------------------------------------------------------------
    # 2. Get Models Test
    # -------------------------------------------------------------
    print("\n[STEP 2] Testing xKiro Models Endpoint (GET /models)...")
    provider = XKiroProvider()
    models_res = provider.get_models()
    assert isinstance(models_res, dict), "Expected dictionary response from get_models"
    data_list = models_res.get("data", [])
    print(f"  -> PASS: Models endpoint returned {len(data_list)} available models.")
    sample_ids = [m.get("id") for m in data_list[:5] if isinstance(m, dict)]
    print(f"  -> Sample Models: {sample_ids}")

    # -------------------------------------------------------------
    # 3. Web Search Test
    # -------------------------------------------------------------
    search_query = "latest solid state battery developments"
    print(f"\n[STEP 3] Testing xKiro Web Search (POST /search)...")
    print(f"  -> Query: '{search_query}' (max_results: 3)")
    
    search_res = provider.search_web(query=search_query, max_results=3)
    assert search_res.get("success") is True, f"Search failed: {search_res}"
    results = search_res.get("results", [])
    print(f"  -> Received {len(results)} search results:")

    for idx, r in enumerate(results, 1):
        print(f"\n     [{idx}] Title:  {r.get('title')}")
        print(f"         URL:    {r.get('url')}")
        print(f"         Source: {r.get('source')}")
        if r.get("publishedDate"):
            print(f"         Date:   {r.get('publishedDate')}")

    search_usage = search_res.get("usage", {})
    if search_usage:
        print(f"\n  -> Search API Usage: {search_usage}")
        if "remainingToday" in search_usage:
            print(f"  -> Search Quota Remaining Today: {search_usage.get('remainingToday')}")

    assert len(results) > 0, "Expected at least 1 search result"

    # -------------------------------------------------------------
    # 4. Web Fetch Test
    # -------------------------------------------------------------
    # Take no more than first 2 valid URLs
    urls_to_fetch = [r.get("url") for r in results[:2] if r.get("url")]
    print(f"\n[STEP 4] Testing xKiro Web Fetch (POST /fetch)...")
    print(f"  -> URLs to fetch ({len(urls_to_fetch)}): {urls_to_fetch}")

    fetch_res = provider.fetch_pages(urls=urls_to_fetch, max_content_tokens=1500)
    assert fetch_res.get("success") is True, f"Fetch failed: {fetch_res}"
    fetched_items = fetch_res.get("results", [])
    print(f"  -> Fetched {len(fetched_items)} pages:")

    for idx, item in enumerate(fetched_items, 1):
        print(f"\n     [{idx}] URL:   {item.get('url')}")
        print(f"         Title: {item.get('title')}")
        print(f"         Error: {item.get('error') or 'None (Success)'}")
        
        content = item.get("content", "")
        preview_len = min(1200, len(content))
        content_preview = content[:preview_len].replace("\n", " ")
        print(f"         Content Preview ({preview_len}/{len(content)} chars):")
        print(f"         \"{content_preview}...\"")

    fetch_usage = fetch_res.get("usage", {})
    if fetch_usage:
        print(f"\n  -> Fetch API Usage: {fetch_usage}")
        if "remainingToday" in fetch_usage:
            print(f"  -> Fetch Quota Remaining Today: {fetch_usage.get('remainingToday')}")

    # -------------------------------------------------------------
    # 5. Free Chat Model Test
    # -------------------------------------------------------------
    print("\n[STEP 5] Testing Free Chat Model (POST /chat/completions)...")
    print("  -> Model: mistralai/ministral-14b")
    print("  -> Message: 'Reply with: NEXUS xKiro provider working'")
    
    chat_res = provider.chat(
        messages="Reply with: NEXUS xKiro provider working",
        model="mistralai/ministral-14b",
        temperature=0.2
    )
    assert chat_res.get("success") is True, f"Chat failed: {chat_res}"
    assistant_reply = chat_res.get("content", "").strip()
    print(f"  -> Assistant Reply: \"{assistant_reply}\"")
    print(f"  -> Finish Reason:   {chat_res.get('finish_reason')}")
    print(f"  -> Token Usage:     {chat_res.get('usage')}")
    assert len(assistant_reply) > 0, "Chat assistant reply was empty"

    # -------------------------------------------------------------
    # 6. Mixed / Invalid URL Fetch Resilience Test
    # -------------------------------------------------------------
    print("\n[STEP 6] Testing Individual Fetch Error Resilience...")
    resilience_res = provider.fetch_pages(
        urls=["https://httpbin.org/status/404", "https://www.example.com"],
        max_content_tokens=500
    )
    assert resilience_res.get("success") is True
    print(f"  -> Total pages requested: {len(resilience_res.get('results', []))}")
    print(f"  -> Successful fetches: {resilience_res.get('successful_fetches')}")
    print(f"  -> Failed fetches:     {resilience_res.get('failed_fetches')}")
    for item in resilience_res.get("results", []):
        print(f"     - URL: {item.get('url')} | Success: {item.get('success')} | Error: {item.get('error')}")
    print("  -> PASS: Batch fetch completed without crashing on individual page failure.")

    # -------------------------------------------------------------
    # 7. Error Handling & Security Test
    # -------------------------------------------------------------
    print("\n[STEP 7] Testing Missing Key Error Handling & Credential Safety...")
    dummy_provider = XKiroProvider(api_key="")
    try:
        dummy_provider.search_web("test")
        raise AssertionError("Expected XKiroAuthError on missing key!")
    except XKiroAuthError as auth_err:
        print(f"  -> PASS: Missing key raised expected XKiroAuthError: {auth_err}")
        assert raw_key not in str(auth_err), "CRITICAL: Secret key was leaked in error message!"

    print("\n" + "=" * 65)
    print("       ALL XKIRO PROVIDER TESTS PASSED SUCCESSFULLY!             ")
    print("=" * 65)


if __name__ == "__main__":
    try:
        run_test()
    except Exception as e:
        print(f"\n[FAIL] Test suite failed with error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
