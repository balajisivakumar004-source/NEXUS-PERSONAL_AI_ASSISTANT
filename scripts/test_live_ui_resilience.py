import json
import time
import requests
import sys

def test_live_ui_resilience():
    url = "http://localhost:3000/api/research"

    print("=" * 70)
    print("TEST 1: LIVE QUICK RESEARCH WITH EMERGENCY SERPER FALLBACK")
    print("=" * 70)
    quick_payload = {
        "question": "Current roadmap of commercial nuclear fusion reactors",
        "depth": "quick"
    }

    t0 = time.time()
    try:
        q_res = requests.post(url, json=quick_payload, timeout=140)
        q_elapsed = time.time() - t0
    except Exception as e:
        print(f"QUICK request failed with exception: {e}")
        return False

    print(f"QUICK Status: {q_res.status_code}, Wall time: {q_elapsed:.2f}s")
    if q_res.status_code != 200:
        print(f"Error body: {q_res.text}")
        return False

    q_data = q_res.json()
    print(f"QUICK Success: {q_data.get('success')}")
    q_meta = q_data.get("metadata", {})
    q_fallback = q_meta.get("quick_provider_fallback", {})
    print(f"Quick Provider Fallback: {q_fallback}")
    print(f"Providers Requested: {q_meta.get('providers_requested')}")
    print(f"Providers Succeeded: {q_meta.get('providers_succeeded')}")
    print(f"Sources count: {len(q_data.get('sources', []))}")
    print(f"Report length: {len(q_data.get('report') or '')} chars")
    
    assert q_data.get("success") is True, f"QUICK research failed: {q_data.get('error')}"
    assert len(q_data.get("sources", [])) > 0, "No sources in QUICK response"
    assert len(q_data.get("report") or "") > 200, "Report too short in QUICK response"

    print("\n" + "=" * 70)
    print("TEST 2: LIVE STANDARD RESEARCH WITH LONG RUN (>60s) RESILIENCE")
    print("=" * 70)
    std_payload = {
        "question": "What are the latest developments in solid-state battery technology, and what are the biggest remaining challenges to commercialization?",
        "depth": "standard"
    }

    t0 = time.time()
    try:
        s_res = requests.post(url, json=std_payload, timeout=260)
        s_elapsed = time.time() - t0
    except Exception as e:
        print(f"STANDARD request failed with exception: {e}")
        return False

    print(f"STANDARD Status: {s_res.status_code}, Wall time: {s_elapsed:.2f}s")
    if s_res.status_code != 200:
        print(f"Error body: {s_res.text}")
        return False

    s_data = s_res.json()
    print(f"STANDARD Success: {s_data.get('success')}")
    s_meta = s_data.get("metadata", {})
    print(f"Elapsed Server Time: {s_meta.get('elapsed_seconds')}s")
    print(f"Providers Requested: {s_meta.get('providers_requested')}")
    print(f"Providers Succeeded: {s_meta.get('providers_succeeded')}")
    print(f"Sources count: {len(s_data.get('sources', []))}")
    print(f"Claims count: {s_meta.get('claim_analysis', {}).get('claims_extracted')}")
    print(f"Report length: {len(s_data.get('report') or '')} chars")

    assert s_data.get("success") is True, f"STANDARD research failed: {s_data.get('error')}"
    assert len(s_data.get("sources", [])) > 0, "No sources in STANDARD response"
    assert len(s_data.get("report") or "") > 500, "Report too short in STANDARD response"

    # Save output to JSON
    with open("scripts/live_resilience_test_results.json", "w", encoding="utf-8") as f:
        json.dump({"quick": q_data, "standard": s_data}, f, indent=2)

    print("\n" + "=" * 70)
    print("ALL REAL RUNTIME RESILIENCE & LIVE TESTS COMPLETED SUCCESSFULLY!")
    print("=" * 70)
    return True

if __name__ == "__main__":
    ok = test_live_ui_resilience()
    if not ok:
        sys.exit(1)
