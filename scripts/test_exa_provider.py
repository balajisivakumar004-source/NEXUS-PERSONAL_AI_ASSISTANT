#!/usr/bin/env python3
"""
Test Suite for NEXUS Exa Provider Module.
Tests initialization, error handling (with mocks), result normalization,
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

from services.research.exa_provider import (
    ExaProvider,
    exa_provider,
    search_web as exa_search_web,
    mask_credential,
    ExaError,
    ExaAuthError,
    ExaForbiddenError,
    ExaRateLimitError,
    ExaAPIError,
    ExaTimeoutError,
    ExaNetworkError,
    ExaResponseError
)


def test_environment_and_credential_masking():
    """Verify EXA_API_KEY loading and security masking."""
    print("\n[TEST 1] Testing Environment Key Loading & Security Masking...")

    # Masking check
    test_key = "d481978f-b31e-46ba-9ff9-b1dba37bdc25"
    masked = mask_credential(test_key)
    assert masked == "d481...dc25", f"Unexpected mask format: {masked}"
    assert test_key not in masked, "Full key leaked in mask!"
    assert mask_credential(None) == "<NOT_SET>"
    assert mask_credential("") == "<NOT_SET>"

    # Provider representation masking
    prov = ExaProvider(api_key=test_key)
    repr_str = repr(prov)
    assert test_key not in repr_str, "Full key leaked in repr!"
    assert "d481...dc25" in repr_str, f"Masked key missing in repr: {repr_str}"

    # Availability check
    assert exa_provider.is_available() is True, "EXA_API_KEY should be available from environment"
    print("  [PASS] Key masking verified; credentials safely protected.")


def test_input_validation():
    """Verify input validation for search queries and parameters."""
    print("\n[TEST 2] Testing Input Validation...")
    prov = ExaProvider(api_key="test-key-1234")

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
    prov_no_key = ExaProvider(api_key="")
    with patch.dict(os.environ, {"EXA_API_KEY": ""}):
        try:
            prov_no_key.search_web("test")
            assert False, "Should raise ExaAuthError on missing key"
        except ExaAuthError as e:
            assert "EXA_API_KEY is not configured" in str(e)
            print("  [PASS] Missing API key raises ExaAuthError.")

    # 2. HTTP 401 Unauthorized
    prov = ExaProvider(api_key="mock-key-1234")
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 401
        mock_resp.json.return_value = {"error": "Invalid API key"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise ExaAuthError on 401"
        except ExaAuthError as e:
            assert e.status_code == 401
            assert "Invalid API key" in str(e)
            print("  [PASS] HTTP 401 raises ExaAuthError.")

    # 3. HTTP 403 Forbidden
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 403
        mock_resp.json.return_value = {"message": "Forbidden access"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise ExaForbiddenError on 403"
        except ExaForbiddenError as e:
            assert e.status_code == 403
            assert "Forbidden access" in str(e)
            print("  [PASS] HTTP 403 raises ExaForbiddenError.")

    # 4. HTTP 429 Rate Limit
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 429
        mock_resp.json.return_value = {"error": "Rate limit exceeded"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise ExaRateLimitError on 429"
        except ExaRateLimitError as e:
            assert e.status_code == 429
            assert "Rate limit" in str(e)
            print("  [PASS] HTTP 429 raises ExaRateLimitError.")

    # 5. HTTP 500 Server Error
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 500
        mock_resp.json.return_value = {"error": "Internal Server Error"}
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise ExaAPIError on 500"
        except ExaAPIError as e:
            assert e.status_code == 500
            print("  [PASS] HTTP 500 raises ExaAPIError.")

    # 6. Request Timeout
    import requests
    with patch("requests.Session.post", side_effect=requests.exceptions.Timeout("Connection timed out")):
        try:
            prov.search_web("test query")
            assert False, "Should raise ExaTimeoutError"
        except ExaTimeoutError:
            print("  [PASS] Request timeout raises ExaTimeoutError.")

    # 7. Network Connection Error
    with patch("requests.Session.post", side_effect=requests.exceptions.ConnectionError("DNS failure")):
        try:
            prov.search_web("test query")
            assert False, "Should raise ExaNetworkError"
        except ExaNetworkError:
            print("  [PASS] Network failure raises ExaNetworkError.")

    # 8. Malformed JSON
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.side_effect = json.JSONDecodeError("Expecting value", "doc", 0)
        mock_post.return_value = mock_resp

        try:
            prov.search_web("test query")
            assert False, "Should raise ExaResponseError"
        except ExaResponseError:
            print("  [PASS] Malformed JSON raises ExaResponseError.")


def test_mock_result_normalization():
    """Verify result normalization schema against mock Exa responses."""
    print("\n[TEST 4] Testing Mock Result Normalization Schema...")
    prov = ExaProvider(api_key="mock-key-1234")

    mock_exa_payload = {
        "requestId": "req-exa-test-123",
        "results": [
            {
                "id": "https://www.nature.com/articles/s41560-026-01824-z",
                "title": "Solid-state battery progress and remaining interfacial challenges",
                "url": "https://www.nature.com/articles/s41560-026-01824-z",
                "publishedDate": "2026-01-14T08:30:00.000Z",
                "author": "Dr. Sarah Jenkins",
                "score": 0.89
            },
            {
                "id": "https://electrek.co/2026/02/toyota-solid-state-production",
                "title": "Toyota announces 2026 pilot line for solid-state EV batteries",
                "url": "https://electrek.co/2026/02/toyota-solid-state-production",
                "publishedDate": "2026-02-02T14:15:00.000Z",
                "author": "Fred Lambert",
                "score": 0.76
            }
        ],
        "costDollars": {
            "total": 0.007,
            "search": {
                "neural": 0.007
            }
        }
    }

    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.return_value = mock_exa_payload
        mock_post.return_value = mock_resp

        res = prov.search_web("solid state batteries", max_results=3)

        assert res["success"] is True
        assert res["provider"] == "exa"
        assert res["count"] == 2
        assert len(res["results"]) == 2
        assert res["cost_dollars"]["total"] == 0.007
        assert res["costDollars"]["total"] == 0.007
        assert res["request_id"] == "req-exa-test-123"

        item0 = res["results"][0]
        assert item0["title"] == "Solid-state battery progress and remaining interfacial challenges"
        assert item0["url"] == "https://www.nature.com/articles/s41560-026-01824-z"
        assert item0["source"] == "nature.com"
        assert item0["published_date"] == "2026-01-14T08:30:00.000Z"
        assert item0["author"] == "Dr. Sarah Jenkins"
        assert item0["provider"] == "exa"
        assert item0["snippet"] is None  # Basic search does not invent snippets

        print("  [PASS] Results normalize cleanly to the unified research schema.")


def test_live_exa_search():
    """Run ONE Live Exa search for 'latest solid state battery developments' (max_results=3)."""
    print("\n[TEST 5] Running ONE LIVE Exa Search Query...")
    query = "latest solid state battery developments"
    max_results = 3

    t0 = time.time()
    res = exa_search_web(query=query, max_results=max_results)
    elapsed = time.time() - t0

    assert res.get("success") is True, f"Expected success: True, got {res}"
    assert res.get("provider") == "exa"
    assert res.get("query") == query

    results = res.get("results", [])
    assert isinstance(results, list)
    assert 0 < len(results) <= max_results, f"Expected 1..{max_results} results, got {len(results)}"

    print(f"  [PASS] Live Exa Search succeeded in {elapsed:.2f}s!")
    print(f"  [PASS] Total Results Retrieved: {len(results)}")

    cost = res.get("cost_dollars") or res.get("costDollars")
    if cost:
        print(f"  [PASS] Cost Metadata Preserved: {json.dumps(cost)}")
    else:
        print("  [INFO] Cost metadata not returned or not populated.")

    for i, item in enumerate(results, 1):
        assert "title" in item and item["title"], f"Result {i} missing title"
        assert "url" in item and item["url"].startswith("http"), f"Result {i} invalid url"
        assert item["provider"] == "exa", f"Result {i} provider mismatch"
        print(f"    {i}. {item['title'][:70]}...")
        print(f"       URL: {item['url']}")
        print(f"       Source: {item.get('source')} | Published: {item.get('published_date')} | Author: {item.get('author')}")


if __name__ == "__main__":
    try:
        test_environment_and_credential_masking()
        test_input_validation()
        test_mock_error_handling()
        test_mock_result_normalization()
        test_live_exa_search()
        print("\n========================================================")
        print("ALL EXA PROVIDER TESTS PASSED (5/5)")
        print("========================================================")
    except Exception as e:
        print(f"\n[FAIL] EXA TEST SUITE FAILED: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
