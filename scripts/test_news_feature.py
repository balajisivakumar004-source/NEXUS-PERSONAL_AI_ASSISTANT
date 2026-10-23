import urllib.request
import urllib.parse
import json
import time

BASE_URL = "http://localhost:3000"


def request_json(url, method="GET", data=None):
    headers = {"User-Agent": "NEXUS-News-Test-Agent/2.0"}
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            return json.loads(body)
        except Exception:
            return {"error": body, "status_code": e.code}
    except Exception as e:
        return {"error": str(e), "success": False}


def run_tests():
    print("==================================================================")
    print("NEXUS REAL-TIME LATEST NEWS FEATURE ACCEPTANCE TEST SUITE")
    print("==================================================================")

    # -------------------------------------------------------------
    # TEST 1: Default / Latest Technology News API
    # -------------------------------------------------------------
    print("\n--- TEST 1: Fetch Default Latest News (/api/news) ---")
    res1 = request_json(f"{BASE_URL}/api/news")
    print("Success:", res1.get("success"))
    print("Category:", res1.get("category"))
    print("Top Headline:", res1.get("top_headline"))
    print("Top Source:", res1.get("top_source"))
    print("Top URL:", res1.get("top_url"))
    print("Article Count:", len(res1.get("articles", [])))

    assert res1.get("success") is True, f"Failed: {res1}"
    assert len(res1.get("articles", [])) > 0
    top_title = res1.get("top_headline", "")
    assert "AI Engine 2.0 Released" not in top_title, "Demo news must NOT be present!"
    assert len(top_title) > 5

    # Check structure of articles
    for art in res1["articles"]:
        assert art.get("title"), "Article must have title"
        assert art.get("url", "").startswith("http"), "Article URL must be valid web URL"
        assert art.get("source"), "Article must have source publisher"
        assert art.get("snippet") is not None, "Article must have snippet"

    print("[PASS] TEST 1 passed: Real current news returned with valid URLs, sources, and snippets.")

    # -------------------------------------------------------------
    # TEST 2: Refresh News API (/api/news/refresh)
    # -------------------------------------------------------------
    print("\n--- TEST 2: Refresh News (/api/news/refresh) ---")
    res2 = request_json(f"{BASE_URL}/api/news/refresh", method="POST")
    print("Refresh Success:", res2.get("success"))
    print("Fresh Top Headline:", res2.get("top_headline"))
    assert res2.get("success") is True
    assert len(res2.get("articles", [])) > 0
    print("[PASS] TEST 2 passed: News refresh executes live search without errors.")

    # -------------------------------------------------------------
    # TEST 3: Category Filtering (AI & Tamil Nadu)
    # -------------------------------------------------------------
    print("\n--- TEST 3A: AI News Category (/api/news?category=ai) ---")
    res_ai = request_json(f"{BASE_URL}/api/news?category=ai")
    print("AI News Top Headline:", res_ai.get("top_headline"))
    assert res_ai.get("success") is True
    assert len(res_ai.get("articles", [])) > 0
    print("[PASS] TEST 3A passed: AI News category successfully fetched.")

    print("\n--- TEST 3B: Tamil Nadu News (/api/news?category=tamil%20nadu) ---")
    res_tn = request_json(f"{BASE_URL}/api/news?category=tamil%20nadu")
    print("Tamil Nadu Top Headline:", res_tn.get("top_headline"))
    assert res_tn.get("success") is True
    assert len(res_tn.get("articles", [])) > 0
    print("[PASS] TEST 3B passed: Tamil Nadu news category successfully fetched.")

    # -------------------------------------------------------------
    # TEST 4: Location-Aware News Resolution
    # -------------------------------------------------------------
    print("\n--- TEST 4A: Location-Aware News with Active GPS Coordinates (Chennai) ---")
    # Set GPS location
    request_json(
        f"{BASE_URL}/api/location/update",
        method="POST",
        data={
            "latitude": 13.0827,
            "longitude": 80.2707,
            "source": "browser-geolocation"
        }
    )

    res_loc = request_json(f"{BASE_URL}/api/news?use_location=true")
    print("Local News Location:", res_loc.get("location"))
    print("Local News Top Headline:", res_loc.get("top_headline"))
    assert res_loc.get("success") is True
    assert "Chennai" in (res_loc.get("location") or "") or "Tamil Nadu" in (res_loc.get("location") or "")
    print("[PASS] TEST 4A passed: Local news resolves using verified device location.")

    print("\n--- TEST 4B: Location-Aware News with Location Unavailable ---")
    request_json(f"{BASE_URL}/api/location/clear", method="POST")
    res_loc_unavail = request_json(f"{BASE_URL}/api/news?use_location=true")
    print("Local News Unavail Status:", res_loc_unavail.get("status"))
    print("Local News Error Message:", res_loc_unavail.get("error"))
    assert res_loc_unavail.get("status") == "LOCATION_UNAVAILABLE" or res_loc_unavail.get("location_required") is True
    assert "Location access is unavailable" in res_loc_unavail.get("error", "")
    print("[PASS] TEST 4B passed: Refuses to guess location when unavailable.")

    # Restore location
    request_json(
        f"{BASE_URL}/api/location/update",
        method="POST",
        data={
            "latitude": 13.0827,
            "longitude": 80.2707,
            "source": "browser-geolocation"
        }
    )

    # -------------------------------------------------------------
    # TEST 5: Chat News Intent & AI Grounding (No Leakage)
    # -------------------------------------------------------------
    print("\n--- TEST 5A: Chat Query 'latest AI news today' ---")
    chat_ai = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={"message": "latest AI news today"}
    )
    reply_ai = chat_ai.get("reply", "")
    print("Reply AI Preview:\n", reply_ai[:400].encode("ascii", errors="replace").decode("ascii"))
    assert "AI" in reply_ai or "Headlines" in reply_ai or "http" in reply_ai
    assert "We need to synthesize" not in reply_ai and "Provide answer" not in reply_ai
    print("[PASS] TEST 5A passed: AI News chat response formatted cleanly without internal thought leaks.")

    print("\n--- TEST 5B: Chat Query 'latest Tamil Nadu news' ---")
    chat_tn = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={"message": "latest Tamil Nadu news"}
    )
    reply_tn = chat_tn.get("reply", "")
    print("Reply TN Preview:\n", reply_tn[:400].encode("ascii", errors="replace").decode("ascii"))
    assert "Tamil Nadu" in reply_tn or "Headlines" in reply_tn
    assert "We need to synthesize" not in reply_tn
    print("[PASS] TEST 5B passed: Tamil Nadu news chat query grounded and clean.")

    # -------------------------------------------------------------
    # TEST 6: Categories API Endpoint
    # -------------------------------------------------------------
    print("\n--- TEST 6: Categories Endpoint (/api/news/categories) ---")
    res_cats = request_json(f"{BASE_URL}/api/news/categories")
    print("Categories Count:", len(res_cats.get("categories", [])))
    assert res_cats.get("success") is True
    assert len(res_cats.get("categories", [])) >= 5
    print("[PASS] TEST 6 passed: Categories endpoint returns supported categories.")

    print("\n==================================================================")
    print("ALL NEXUS LATEST NEWS ACCEPTANCE TESTS PASSED SUCCESSFULLY!")
    print("==================================================================")


if __name__ == "__main__":
    run_tests()
