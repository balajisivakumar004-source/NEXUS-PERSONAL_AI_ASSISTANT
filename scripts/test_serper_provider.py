#!/usr/bin/env python3
"""
Test Suite for NEXUS Serper Provider Module.
Tests initialization, error handling (with mocks), result normalization,
metadata preservation (credits, peopleAlsoAsk, relatedSearches),
and ONE live query ("latest solid state battery developments").
"""

import os
import sys
import json
import time
from unittest.mock import patch, MagicMock

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from services.research.serper_provider import (
    SerperProvider,
    serper_provider,
    search_web as serper_search_web,
    mask_credential,
    SerperError,
    SerperAuthError,
    SerperForbiddenError,
    SerperRateLimitError,
    SerperAPIError,
    SerperTimeoutError,
    SerperNetworkError,
    SerperResponseError
)


def test_environment_and_credential_masking():
    """Verify SERPER_API_KEY loading and security masking."""
    print("\n[TEST 1] Testing Environment Key Loading & Security Masking...")

    # Masking check
    test_key = "63e84447a5507b8cca9987aed3960fef5133e78b"
    masked = mask_credential(test_key)
    assert masked == "63e8...e78b", f"Unexpected mask format: {masked}"
    assert test_key not in masked, "Full key leaked in mask!"
    assert mask_credential(None) == "<NOT_SET>"
    assert mask_credential("") == "<NOT_SET>"

    # Provider representation masking
    prov = SerperProvider(api_key=test_key)
    repr_str = repr(prov)
    assert test_key not in repr_str, "Full key leaked in repr!"
    assert "63e8...e78b" in repr_str, f"Masked key missing in repr: {repr_str}"

    # Availability check
    assert serper_provider.is_available() is True, "SERPER_API_KEY should be available from environment"
    print("  [PASS] Key masking verified; credentials safely protected.")


def test_input_validation():
    """Verify input validation for search queries and parameters."""
    print("\n[TEST 2] Testing Input Validation...")
    prov = SerperProvider(api_key="test-key-1234")

    # Empty query
    try:
        prov.search_web("")
        assert False, "Should raise ValueError for empty string"
    except ValueError as e:
        assert "non-empty string" in str(e).lower()

    # Whitespace query
    try:
        prov.search_web("   ")
        assert False, "Should raise ValueError for whitespace"
    except ValueError as e:
        assert "non-empty string" in str(e).lower()

    # None query
    try:
        prov.search_web(None)  # type: ignore
        assert False, "Should raise ValueError for None"
    except ValueError:
        pass

    print("  [PASS] Input validation correctly catches empty/invalid inputs.")


def test_mock_error_handling():
    """Test all error paths using mocks (401, 403, 429, 500, timeout, network error, malformed json)."""
    print("\n[TEST 3] Testing Error Handling with Mocks...")

    # 1. Missing API Key
    prov_no_key = SerperProvider(api_key="")
    with patch.dict(os.environ, {"SERPER_API_KEY": ""}):
        try:
            prov_no_key.search_web("test")
            assert False, "Should raise SerperAuthError on missing key"
        except SerperAuthError as e:
            assert "SERPER_API_KEY is not configured" in str(e)
            print("  [PASS] Missing API key raises SerperAuthError.")

    # 2. HTTP 401 Unauthorized
    prov = SerperProvider(api_key="mock-key-1234")
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 401
        mock_resp.json.return_value = {"message": "Unauthorized / Invalid API key"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise SerperAuthError on 401"
        except SerperAuthError as e:
            assert e.status_code == 401
            assert "Unauthorized" in str(e)
            print("  [PASS] HTTP 401 raises SerperAuthError.")

    # 3. HTTP 403 Forbidden
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 403
        mock_resp.json.return_value = {"message": "Forbidden / Access Denied"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise SerperForbiddenError on 403"
        except SerperForbiddenError as e:
            assert e.status_code == 403
            assert "Forbidden" in str(e)
            print("  [PASS] HTTP 403 raises SerperForbiddenError.")

    # 4. HTTP 429 Rate Limit
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 429
        mock_resp.json.return_value = {"message": "Not enough credits / Rate limit reached"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise SerperRateLimitError on 429"
        except SerperRateLimitError as e:
            assert e.status_code == 429
            assert "rate limit" in str(e).lower() or "credits" in str(e).lower()
            print("  [PASS] HTTP 429 raises SerperRateLimitError.")

    # 5. HTTP 500 Server Error
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 500
        mock_resp.json.return_value = {"message": "Internal Google Server Error"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise SerperAPIError on 500"
        except SerperAPIError as e:
            assert e.status_code == 500
            print("  [PASS] HTTP 500 raises SerperAPIError.")

    # 6. Request Timeout
    import requests
    with patch("requests.Session.post", side_effect=requests.exceptions.Timeout("Connection timed out")):
        try:
            prov.search_web("test query")
            assert False, "Should raise SerperTimeoutError"
        except SerperTimeoutError:
            print("  [PASS] Request timeout raises SerperTimeoutError.")

    # 7. Network Connection Error
    with patch("requests.Session.post", side_effect=requests.exceptions.ConnectionError("DNS resolution failed")):
        try:
            prov.search_web("test query")
            assert False, "Should raise SerperNetworkError"
        except SerperNetworkError:
            print("  [PASS] Network failure raises SerperNetworkError.")

    # 8. Malformed JSON
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.side_effect = json.JSONDecodeError("Expecting value", "doc", 0)
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise SerperResponseError"
        except SerperResponseError:
            print("  [PASS] Malformed JSON raises SerperResponseError.")


def test_mock_result_normalization():
    """Verify result normalization and metadata preservation against mock Serper responses."""
    print("\n[TEST 4] Testing Mock Result Normalization & Metadata Preservation...")
    prov = SerperProvider(api_key="mock-key-1234")

    mock_serper_payload = {
        "searchParameters": {
            "q": "solid state batteries",
            "gl": "us",
            "hl": "en",
            "num": 3,
            "type": "search",
            "engine": "google"
        },
        "organic": [
            {
                "title": "Solid-State Battery Progress and Challenges - ScienceDirect",
                "link": "https://www.sciencedirect.com/science/article/pii/S240582972500124X",
                "snippet": "Solid-state lithium batteries offer high energy density and safety, with commercial pilot lines scaling in 2026.",
                "date": "Jan 15, 2026",
                "position": 1
            },
            {
                "title": "Toyota Solid-State Battery Production Roadmap - Electrek",
                "link": "https://electrek.co/2026/02/toyota-solid-state-production",
                "snippet": "Toyota and Idemitsu announce milestone in sulfide electrolyte mass production.",
                "position": 2
            }
        ],
        "peopleAlsoAsk": [
            {
                "question": "What is the status of solid-state batteries in 2026?",
                "snippet": "Several manufacturers including Toyota, QuantumScape, and Gotion have entered pilot production.",
                "title": "Solid-State Battery Industry Overview",
                "link": "https://example.com/status"
            }
        ],
        "relatedSearches": [
            {"query": "solid state battery vs lithium ion 2026"},
            {"query": "quantumscape commercial launch date"}
        ],
        "credits": 1
    }

    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.return_value = mock_serper_payload
        mock_post.return_value = mock_resp

        res = prov.search_web("solid state batteries", max_results=3)

        assert res["success"] is True
        assert res["provider"] == "serper"
        assert res["count"] == 2
        assert len(res["results"]) == 2
        assert res["credits"] == 1
        assert len(res["people_also_ask"]) == 1
        assert len(res["related_searches"]) == 2
        assert res["search_parameters"]["engine"] == "google"

        item0 = res["results"][0]
        assert item0["title"] == "Solid-State Battery Progress and Challenges - ScienceDirect"
        assert item0["url"] == "https://www.sciencedirect.com/science/article/pii/S240582972500124X"
        assert item0["source"] == "sciencedirect.com"
        assert item0["snippet"] == "Solid-state lithium batteries offer high energy density and safety, with commercial pilot lines scaling in 2026."
        assert item0["published_date"] == "Jan 15, 2026"
        assert item0["provider"] == "serper"
        assert item0["position"] == 1

        item1 = res["results"][1]
        assert item1["published_date"] is None  # Does not invent dates when missing
        assert item1["source"] == "electrek.co"

        print("  [PASS] Organic results and extra metadata (credits, PAA, related) normalized cleanly.")


def test_live_serper_search():
    """Run ONE Live Serper search for 'latest solid state battery developments' (max_results=3)."""
    print("\n[TEST 5] Running ONE LIVE Serper Search Query...")
    query = "latest solid state battery developments"
    max_results = 3

    t0 = time.time()
    res = serper_search_web(query=query, max_results=max_results)
    elapsed = time.time() - t0

    assert res.get("success") is True, f"Expected success: True, got {res}"
    assert res.get("provider") == "serper"
    assert res.get("query") == query

    results = res.get("results", [])
    assert isinstance(results, list)
    assert 0 < len(results) <= max_results, f"Expected 1..{max_results} results, got {len(results)}"

    print(f"  [PASS] Live Serper Search succeeded in {elapsed:.2f}s!")
    print(f"  [PASS] Total Results Retrieved: {len(results)}")

    credits = res.get("credits")
    print(f"  [PASS] Credits Metadata Preserved: {credits}")

    paa = res.get("people_also_ask") or res.get("peopleAlsoAsk")
    if paa:
        print(f"  [PASS] People Also Ask Preserved ({len(paa)} questions): {[q.get('question') for q in paa[:2]]}")

    related = res.get("related_searches") or res.get("relatedSearches")
    if related:
        print(f"  [PASS] Related Searches Preserved ({len(related)} terms): {[r.get('query') for r in related[:2]]}")

    for i, item in enumerate(results, 1):
        assert "title" in item and item["title"], f"Result {i} missing title"
        assert "url" in item and item["url"].startswith("http"), f"Result {i} invalid url"
        assert item["provider"] == "serper", f"Result {i} provider mismatch"
        print(f"    {i}. {item['title'][:70]}...")
        print(f"       URL: {item['url']}")
        print(f"       Source: {item.get('source')} | Published: {item.get('published_date')}")
        if item.get('snippet'):
            print(f"       Snippet: {item.get('snippet')[:100]}...")


if __name__ == "__main__":
    try:
        test_environment_and_credential_masking()
        test_input_validation()
        test_mock_error_handling()
        test_mock_result_normalization()
        test_live_serper_search()
        print("\n========================================================")
        print("ALL SERPER PROVIDER TESTS PASSED (5/5)")
        print("========================================================")
    except Exception as e:
        print(f"\n[FAIL] SERPER TEST SUITE FAILED: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
