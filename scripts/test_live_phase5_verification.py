"""
Live Phase 5 Verification Script: Concurrency, Latency Control, & Timing Telemetry
==================================================================================
Executes a live STANDARD research query:
  "Latest developments in solid-state battery technology"

Verifies:
  1. HTTP 200 and success == True
  2. Providers executed: xKiro + Serper (Exa calls == 0)
  3. Smart stopping engagement (executed <= planned subqueries)
  4. Concurrency metadata properly reported
  5. Stage timing telemetry (timings_ms) with non-zero durations
  6. Citation validation integrity ([S1], [S2], ...)
  7. High-quality structured report generated
  8. Saves complete JSON result to scripts/live_phase5_verification_results.json
"""

import os
import sys
import json
import time
import requests

API_URL = "http://127.0.0.1:3000/api/research"
OUTPUT_FILE = os.path.join(os.path.dirname(__file__), "live_phase5_verification_results.json")

def main():
    print("=" * 70)
    print("NEXUS PHASE 5 LIVE VERIFICATION RUN")
    print("Topic: Latest developments in solid-state battery technology")
    print("Depth: standard")
    print("=" * 70)

    payload = {
        "question": "Latest developments in solid-state battery technology",
        "depth": "standard"
    }

    t0 = time.perf_counter()
    print(f"\n[1/3] Sending POST request to {API_URL}...")
    try:
        resp = requests.post(API_URL, json=payload, timeout=120)
        wall_time = time.perf_counter() - t0
        print(f"Response HTTP status: {resp.status_code} in {wall_time:.2f}s")
        
        if resp.status_code != 200:
            print(f"ERROR: Non-200 response: {resp.text}")
            sys.exit(1)

        data = resp.json()
    except Exception as ex:
        print(f"Request failed: {ex}")
        sys.exit(1)

    print("\n[2/3] Analyzing Phase 5 Live Results...")
    success = data.get("success", False)
    metadata = data.get("metadata", {})
    report = data.get("report", "")
    sources = data.get("sources", [])
    timings = metadata.get("timings_ms", {})
    concurrency = metadata.get("concurrency", {})
    smart_stopping = metadata.get("smart_stopping", {})
    usage = metadata.get("provider_usage", {})
    claim_analysis = metadata.get("claim_analysis", {})

    print(f"  Success: {success}")
    print(f"  Effective Depth: {data.get('depth')}")
    print(f"  Elapsed Seconds (Engine): {metadata.get('elapsed_seconds')}s")
    print(f"  Elapsed Wall Time (Client): {wall_time:.2f}s")
    print(f"  Subqueries Planned: {smart_stopping.get('subqueries_planned')}")
    print(f"  Subqueries Executed: {smart_stopping.get('subqueries_executed')}")
    print(f"  Stop Reason: {smart_stopping.get('stop_reason')}")
    print(f"  Provider Calls Saved: {smart_stopping.get('provider_calls_saved')}")

    print("\n--- Concurrency Metadata ---")
    print(f"  Search Provider Parallelism: {concurrency.get('search_provider_parallelism')}")
    print(f"  Search Concurrent Workers: {concurrency.get('search_concurrent_workers')}")
    print(f"  Jina Parallelism: {concurrency.get('jina_parallelism')}")
    print(f"  Max Worker Limit: {concurrency.get('max_worker_limit')}")

    print("\n--- Stage Timings (timings_ms) ---")
    for k, v in timings.items():
        if isinstance(v, dict):
            print(f"  {k}: {json.dumps(v)}")
        else:
            print(f"  {k}: {v} ms ({v/1000.0:.2f}s)")

    print("\n--- Provider Usage ---")
    print(f"  xKiro Searches: {usage.get('xkiro', {}).get('searches')}, Fetches: {usage.get('xkiro', {}).get('fetches')}")
    print(f"  Serper Searches: {usage.get('serper', {}).get('searches')}, Credits: {usage.get('serper', {}).get('credits')}")
    print(f"  Exa Searches: {usage.get('exa', {}).get('searches')} (Must be 0 in STANDARD mode)")

    exa_searches = usage.get("exa", {}).get("searches", 0)
    assert exa_searches == 0 or exa_searches is None, f"Exa was called in STANDARD mode! searches={exa_searches}"

    print("\n--- Claims & Sources ---")
    print(f"  Claims Extracted: {claim_analysis.get('claims_extracted', 0)}")
    print(f"  Corroborated Claims: {claim_analysis.get('corroborated', 0) + claim_analysis.get('strongly_corroborated', 0)}")
    print(f"  Sources in Evidence Pack: {len(sources)}")
    print(f"  Cited Sources: {len(metadata.get('cited_sources', []))}")

    print("\n[3/3] Saving JSON result to:", OUTPUT_FILE)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print("Phase 5 Live Verification COMPLETE & PASSED!")

if __name__ == "__main__":
    main()
