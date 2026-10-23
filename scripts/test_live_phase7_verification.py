import json
import time
import requests
import sys

def run_live_phase7_verification():
    url = "http://localhost:3000/api/research"
    payload = {
        "query": "Latest developments in solid-state battery technology",
        "depth": "standard"
    }

    print(f"Sending live STANDARD research request to {url}...")
    start_time = time.time()
    try:
        resp = requests.post(url, json=payload, timeout=180)
        elapsed = time.time() - start_time
    except Exception as e:
        print(f"Request failed: {e}")
        return False

    print(f"Response status: {resp.status_code}, Wall time: {elapsed:.2f}s")
    if resp.status_code != 200:
        print(f"Error body: {resp.text}")
        return False

    data = resp.json()
    
    # Save full results to JSON
    with open("scripts/live_phase7_verification_results.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print("Saved response to scripts/live_phase7_verification_results.json")

    print("\n" + "="*65)
    print("LIVE STANDARD RESEARCH VERIFICATION (PHASE 7)")
    print("="*65)
    meta = data.get("metadata", {})
    timings = meta.get("timings_ms", {})
    provider_usage = meta.get("provider_usage", {})
    search_metrics = meta.get("search_metrics", {})
    reasoning_metrics = meta.get("reasoning_metrics", {})
    claim_analysis_meta = meta.get("claim_analysis", {})
    clusters = meta.get("near_duplicate_clusters", [])
    validation = meta.get("citation_validation", {})
    sources = data.get("sources", [])
    report = data.get("report", "")

    print(f"Total Server Elapsed: {meta.get('elapsed_seconds', 0):.2f}s")
    print(f"Total Client Wall Time: {elapsed:.2f}s")
    print(f"Sources Selected: {len(sources)}")
    print(f"Claims Extracted & Cross-Checked: {claim_analysis_meta.get('claims_extracted')}")
    print(f"Claim Statuses: {claim_analysis_meta}")
    print(f"Citation Count: {validation.get('citation_count')}, Valid: {validation.get('valid')}")
    print(f"Report Length: {len(report)} chars")

    print("\n--- TIMINGS BREAKDOWN (ms) ---")
    for k, v in timings.items():
        if isinstance(v, (int, float)):
            print(f"  {k}: {v:.1f} ms ({v/1000.0:.2f}s)")
        else:
            print(f"  {k}: {v}")

    print("\n--- PROVIDER USAGE ---")
    for p, u in provider_usage.items():
        print(f"  {p}: {u}")

    print("\n--- REASONING METRICS ---")
    for stage, r_meta in reasoning_metrics.items():
        print(f"  Stage: {stage}")
        for rk, rv in r_meta.items():
            print(f"    {rk}: {rv}")

    print("\n--- COMPARISON WITH PHASE 6 BASELINE ---")
    phase6_claim_ms = 56010.85
    phase6_total_s = 105.98
    curr_claim_ms = timings.get("claim_analysis_ms", 0.0)
    curr_total_s = meta.get("elapsed_seconds", elapsed)

    print(f"Phase 6 Claim Analysis: {phase6_claim_ms/1000.0:.2f}s -> Phase 7: {curr_claim_ms/1000.0:.2f}s")
    print(f"Phase 6 Total Duration: {phase6_total_s:.2f}s -> Phase 7: {curr_total_s:.2f}s")

    # Assertions
    assert provider_usage.get("exa", {}).get("searches", 0) == 0, "Exa MUST be 0 in STANDARD mode"
    assert "claim_analysis" in reasoning_metrics, "claim_analysis reasoning metrics missing"
    assert "synthesis" in reasoning_metrics, "synthesis reasoning metrics missing"
    assert len(sources) > 0, "No sources selected"
    assert len(report) > 500, "Synthesized report too short"
    print("\nALL PHASE 7 LIVE VERIFICATION ASSERTIONS PASSED!")
    return True

if __name__ == "__main__":
    success = run_live_phase7_verification()
    sys.exit(0 if success else 1)
