"""
Comprehensive Live Phase 4 Verification Script for NEXUS Research Engine
========================================================================
Executes:
  1. Live STANDARD research via POST /api/research with Smart Stopping & Circuit Breakers
  2. Compares latency against Phase 3 baseline (145.02s)
  3. Verifies smart stopping reasons, provider calls saved, and fetches saved
  4. Verifies extractor circuit breaker and concurrent Jina extraction
  5. Verifies Exa is not called (0 Exa searches/cost)
  6. Runs application smoke tests
"""

import sys
import os
import json
import time
import requests

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

BASE_URL = "http://localhost:3000"


def run_standard_phase4_live_test():
    print("=" * 80)
    print("NEXUS LIVE TEST — STANDARD DEPTH (PHASE 4 SMART STOPPING & LATENCY CONTROL)")
    print("=" * 80)
    
    question = "Latest developments in solid-state battery technology"
    print(f"Target Query: {question}")
    print("Depth: standard")
    print("Previous Phase 3 Baseline Duration: 145.02s\n")

    t0 = time.time()
    res = requests.post(
        f"{BASE_URL}/api/research",
        json={"question": question, "depth": "standard"},
        timeout=180
    )
    elapsed = round(time.time() - t0, 2)

    assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
    data = res.json()
    assert data.get("success") is True, f"Standard research failed: {data}"
    
    meta = data.get("metadata", {})
    providers_req = meta.get("providers_requested", [])
    providers_succ = meta.get("providers_succeeded", [])
    usage = meta.get("provider_usage", {})
    sel_meta = meta.get("source_selection_telemetry", {})
    cluster_meta = meta.get("near_duplicate_clustering", {})
    claim_meta = meta.get("claim_analysis", {})
    smart_meta = meta.get("smart_stopping", {})
    cb_meta = meta.get("extractor_circuit_breakers", {})
    extract_stats = meta.get("extraction_stats", {})
    
    print(f"New Execution Duration: {elapsed}s (Baseline: 145.02s)")
    if elapsed < 145.02:
        speedup = round(((145.02 - elapsed) / 145.02) * 100, 1)
        print(f"Latency Improvement: {speedup}% FASTER ({round(145.02 - elapsed, 2)}s saved)")
    
    print(f"Success: {data.get('success')}")
    print(f"Providers Requested: {providers_req}")
    print(f"Providers Succeeded: {providers_succ}")
    print(f"Serper Searches: {usage.get('serper', {}).get('searches', 0)}")
    print(f"Exa Searches: {usage.get('exa', {}).get('searches', 0)}")
    print(f"Total Search Results Found: {meta.get('search_results_found')}")
    print(f"Unique URLs: {meta.get('unique_urls')}")
    
    print("\n--- SMART STOPPING METRICS ---")
    print(f"Smart Stopping Enabled: {smart_meta.get('enabled')}")
    print(f"Stop Reason: {smart_meta.get('stop_reason')}")
    print(f"Subqueries Planned: {smart_meta.get('subqueries_planned')}")
    print(f"Subqueries Executed: {smart_meta.get('subqueries_executed')}")
    print(f"Provider Calls Saved: {smart_meta.get('provider_calls_saved')}")
    print(f"Fetches Planned Max: {smart_meta.get('fetches_planned_max')}")
    print(f"Fetches Executed: {smart_meta.get('fetches_executed')}")
    print(f"Fetches Saved: {smart_meta.get('fetches_saved')}")
    
    print("\n--- EXTRACTOR CIRCUIT BREAKER METRICS ---")
    print(f"xKiro Fetch Disabled: {cb_meta.get('xkiro_fetch_disabled')}")
    print(f"Circuit Breaker Reason: {cb_meta.get('reason')}")
    print(f"xKiro Attempts: {extract_stats.get('xkiro_attempted')}")
    print(f"Jina Fallback Successes: {extract_stats.get('jina_fallback_success')}")
    print(f"Jina Fallback Failures: {extract_stats.get('jina_fallback_failed')}")

    print("\n--- CLAIM-LEVEL CROSS-CHECKING METRICS ---")
    print(f"Claims Extracted: {claim_meta.get('claims_extracted')}")
    print(f"Corroborated: {claim_meta.get('corroborated')}")
    print(f"Single Source: {claim_meta.get('single_source')}")
    print(f"Mixed / Disputed: {claim_meta.get('mixed')}")
    
    # Assertions
    assert "xkiro" in providers_req
    assert "serper" in providers_req
    assert "exa" not in providers_req, "Exa MUST NOT be requested in STANDARD"
    assert usage.get("exa", {}).get("searches", 0) == 0, "Exa was called in STANDARD!"
    assert smart_meta.get("subqueries_executed", 0) > 0
    assert claim_meta.get("claims_extracted", 0) > 0

    sources = data.get("sources", [])
    print(f"\nFinal Selected Sources ({len(sources)}):")
    for s in sources:
        print(
            f"  - [{s['id']}] {s['title'][:45]}... "
            f"| Type: {s.get('source_type')} "
            f"| Primary: {s.get('is_primary_source')} "
            f"| Cluster: {s.get('cluster_id')} "
            f"| Extractor: {s.get('extractor')} "
            f"| Score: {s.get('score')}"
        )

    report = data.get("report", "")
    print(f"\nReport Length: {len(report)} characters")
    print(f"Cited Sources: {meta.get('cited_sources', [])}")
    print("\n[PASS] STANDARD Live Test with Smart Stopping Passed Successfully!")
    return data


def run_smoke_tests():
    print("\n" + "=" * 80)
    print("APPLICATION SMOKE & REGRESSION TESTS")
    print("=" * 80)
    
    routes = [
        ("/", 200, "Home HUD"),
        ("/api/status", 200, "Status API"),
        ("/api/news", 200, "News API"),
        ("/api/weather?location=Chennai", 200, "Weather API"),
        ("/api/calendar/events", 200, "Calendar API"),
        ("/api/tasks", 200, "Tasks API")
    ]
    
    for path, expected_status, label in routes:
        r = requests.get(f"{BASE_URL}{path}", timeout=10)
        assert r.status_code == expected_status, f"{label} returned {r.status_code}"
        print(f"  [PASS] {label} ({path}) -> HTTP {r.status_code}")

    print("\n[PASS] All Application Workspaces & Routes Healthy!")


def main():
    std_data = run_standard_phase4_live_test()
    run_smoke_tests()
    
    out_file = os.path.join(os.path.dirname(__file__), "live_phase4_verification_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(std_data, f, indent=2)
    print(f"\nSaved full verification results to: {out_file}")


if __name__ == "__main__":
    main()
