import json
import time
import requests
import sys

def run_live_phase9_deep_verification():
    url = "http://localhost:3000/api/research"
    payload = {
        "query": "Latest developments in solid-state battery technology",
        "depth": "deep"
    }

    print(f"Sending live DEEP research request to {url}...")
    start_time = time.time()
    try:
        resp = requests.post(url, json=payload, timeout=240)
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
    with open("scripts/live_phase9_deep_verification_results.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print("Saved response to scripts/live_phase9_deep_verification_results.json")

    print("\n" + "="*70)
    print("LIVE DEEP RESEARCH VERIFICATION (PHASE 9)")
    print("="*70)
    meta = data.get("metadata", {})
    timings = meta.get("timings_ms", {})
    provider_usage = meta.get("provider_usage", {})
    search_metrics = meta.get("search_metrics", {})
    reasoning_metrics = meta.get("reasoning_metrics", {})
    claim_analysis_meta = meta.get("claim_analysis", {})
    cluster_meta = meta.get("near_duplicate_clustering", {})
    selection_meta = meta.get("source_selection_telemetry", {})
    stopping_meta = meta.get("smart_stopping", {})
    extraction_meta = meta.get("extraction_stats", {})
    validation = meta.get("citation_validation", {})
    sources = data.get("sources", [])
    report = data.get("report", "")

    print(f"Total Server Elapsed: {meta.get('elapsed_seconds', 0):.2f}s")
    print(f"Total Client Wall Time: {elapsed:.2f}s")
    print(f"Providers Requested: {meta.get('providers_requested')}")
    print(f"Providers Succeeded: {meta.get('providers_succeeded')}")
    print(f"Providers Failed: {meta.get('providers_failed')}")
    print(f"Total Sources Selected: {len(sources)}")
    print(f"Clusters Formed: {cluster_meta.get('clusters_formed')}")
    print(f"Multi-item Clusters: {cluster_meta.get('multi_item_clusters')}")
    print(f"Primary Sources Selected: {selection_meta.get('primary_sources_selected')}")
    print(f"Unique Domains Selected: {selection_meta.get('unique_domains_selected')}")
    print(f"Source Type Breakdown: {selection_meta.get('source_type_counts')}")
    print(f"Claims Extracted: {claim_analysis_meta.get('claims_extracted')}")
    print(f"Claim Status Counts: single_source={claim_analysis_meta.get('single_source')}, corroborated={claim_analysis_meta.get('corroborated')}, mixed={claim_analysis_meta.get('mixed')}")
    print(f"Report Length: {len(report)} chars")
    print(f"Citations Valid: {validation.get('valid')}, Count: {validation.get('citation_count')}")

    print("\n--- TIMINGS BREAKDOWN (ms) ---")
    for k, v in timings.items():
        if isinstance(v, (int, float)):
            print(f"  {k}: {v:.1f} ms ({v/1000.0:.2f}s)")
        else:
            print(f"  {k}: {v}")

    print("\n--- PROVIDER USAGE ---")
    for p, u in provider_usage.items():
        print(f"  {p}: {u}")

    print("\n--- EXTRACTION STATS ---")
    for k, v in extraction_meta.items():
        print(f"  {k}: {v}")

    print("\n--- SMART STOPPING ---")
    for k, v in stopping_meta.items():
        print(f"  {k}: {v}")

    print("\n--- REASONING METRICS ---")
    for stage, r_meta in reasoning_metrics.items():
        print(f"  Stage: {stage}")
        for rk, rv in r_meta.items():
            print(f"    {rk}: {rv}")

    # Assertions
    assert meta.get("depth") == "deep", "Depth mode mismatch"
    assert "xkiro" in meta.get("providers_requested", []), "xKiro must be requested in DEEP"
    assert "serper" in meta.get("providers_requested", []), "Serper must be requested in DEEP"
    assert "exa" in meta.get("providers_requested", []), "Exa must be requested in DEEP"
    assert len(sources) > 0, "No sources selected"
    assert len(report) > 500, "Report too short"
    print("\nALL PHASE 9 LIVE DEEP VERIFICATION ASSERTIONS PASSED!")
    return True

if __name__ == "__main__":
    success = run_live_phase9_deep_verification()
    sys.exit(0 if success else 1)
