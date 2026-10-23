import json
import time
import requests
import sys

def run_live_verification():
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
    with open("scripts/live_phase6_verification_results.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print("Saved response to scripts/live_phase6_verification_results.json")

    # Output detailed analysis
    print("\n" + "="*60)
    print("LIVE STANDARD RESEARCH VERIFICATION REPORT")
    print("="*60)
    meta = data.get("metadata", {})
    timings = meta.get("timings_ms", {})
    provider_usage = meta.get("provider_usage", {})
    search_metrics = meta.get("search_metrics", {})
    reasoning_metrics = meta.get("reasoning_metrics", {})
    clusters = meta.get("near_duplicate_clusters", [])
    claims = meta.get("claims", [])
    validation = meta.get("citation_validation", {})
    sources = data.get("sources", [])

    print(f"Total Server Elapsed: {meta.get('elapsed_seconds', 0):.2f}s")
    print(f"Total Client Wall Time: {elapsed:.2f}s")
    print(f"Sources Selected: {len(sources)}")
    print(f"Clusters Formed: {len(clusters)}")
    print(f"Claims Extracted & Cross-Checked: {len(claims)}")
    print(f"Citation Validation Valid: {validation.get('valid')}, Count: {validation.get('citation_count')}")

    print("\n--- TIMINGS BREAKDOWN (ms) ---")
    for k, v in timings.items():
        if isinstance(v, (int, float)):
            print(f"  {k}: {v:.1f} ms ({v/1000.0:.2f}s)")
        else:
            print(f"  {k}: {v}")

    print("\n--- PROVIDER USAGE ---")
    for p, u in provider_usage.items():
        print(f"  {p}: {u}")

    print("\n--- SEARCH METRICS ---")
    for k, v in search_metrics.items():
        print(f"  {k}: {v}")

    print("\n--- REASONING METRICS ---")
    for stage, r_meta in reasoning_metrics.items():
        print(f"  Stage: {stage}")
        for rk, rv in r_meta.items():
            print(f"    {rk}: {rv}")

    print("\n--- SYNTHESIS REPORT SNIPPET ---")
    report = data.get("report", "")
    print(report[:400] + "...\n[TRUNCATED]\n" if len(report) > 400 else report)

    # Assertions
    assert provider_usage.get("exa", {}).get("search_calls", 0) == 0, "Exa MUST be 0 in STANDARD mode"
    assert "claim_analysis" in reasoning_metrics, "claim_analysis reasoning metrics missing"
    assert "synthesis" in reasoning_metrics, "synthesis reasoning metrics missing"
    print("\nALL LIVE VERIFICATION ASSERTIONS PASSED!")
    return True

if __name__ == "__main__":
    success = run_live_verification()
    sys.exit(0 if success else 1)
