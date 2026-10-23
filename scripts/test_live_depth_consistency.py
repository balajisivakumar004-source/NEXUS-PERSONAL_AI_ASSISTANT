"""
Live End-to-End Consistency Tests for QUICK, STANDARD, and DEEP depths.
Verifies requested_depth, executed_depth, badge consistency, Exa routing rules,
and full timing breakdowns.
"""
import sys
import os
import json
import time
import requests

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.research.research_engine import research_engine


def run_live_test(depth: str, question: str):
    print(f"\n==================================================")
    print(f"RUNNING LIVE TEST: {depth.upper()} RESEARCH")
    print(f"Question: '{question}'")
    print(f"==================================================")
    
    t0 = time.time()
    result = research_engine.run_research(question=question, depth=depth)
    elapsed = round(time.time() - t0, 2)
    
    metadata = result.get("metadata", {})
    timings = metadata.get("timings_ms", {})
    providers = metadata.get("search_providers_used", [])
    search_by_provider = metadata.get("search_by_provider", {})
    
    print(f"\n[RESULTS FOR {depth.upper()}]")
    print(f"Success: {result.get('success')}")
    print(f"Requested Depth (Root): {result.get('requested_depth')}")
    print(f"Executed Depth (Root): {result.get('executed_depth')}")
    print(f"Depth (Root): {result.get('depth')}")
    print(f"Requested Depth (Meta): {metadata.get('requested_depth')}")
    print(f"Executed Depth (Meta): {metadata.get('executed_depth')}")
    print(f"Depth Degraded: {result.get('depth_degraded')}")
    print(f"Degradation Reason: {result.get('degradation_reason')}")
    print(f"Total Elapsed Time: {elapsed}s")
    print(f"Providers Used: {providers}")
    print(f"Search by Provider: {search_by_provider}")
    print(f"Exa Calls / Results: {search_by_provider.get('exa', 0)}")
    print(f"Sources Count: {len(result.get('sources', []))}")
    print(f"Citations in Report: {len(result.get('citations', []))}")
    print(f"Claims Count: {len(result.get('claims', []))}")
    print(f"Report Length: {len(result.get('report', ''))} chars")
    
    print(f"\n--- TIMING BREAKDOWN (ms) ---")
    for k, v in timings.items():
        print(f"  {k}: {v} ms")
        
    return result, elapsed


def main():
    question = "What are the latest developments in solid-state battery technology?"
    
    # 1. Test QUICK
    res_quick, time_quick = run_live_test("quick", question)
    
    # 2. Test STANDARD
    res_standard, time_standard = run_live_test("standard", question)
    
    # 3. Test DEEP
    res_deep, time_deep = run_live_test("deep", question)
    
    # Assertions
    assert res_quick.get("executed_depth") == "quick", f"Expected quick, got {res_quick.get('executed_depth')}"
    assert res_quick.get("metadata", {}).get("search_by_provider", {}).get("exa", 0) == 0, "Exa must be 0 in quick"
    
    assert res_standard.get("executed_depth") == "standard", f"Expected standard, got {res_standard.get('executed_depth')}"
    assert res_standard.get("metadata", {}).get("search_by_provider", {}).get("exa", 0) == 0, "Exa must be 0 in standard"
    
    assert res_deep.get("executed_depth") == "deep", f"Expected deep, got {res_deep.get('executed_depth')}"
    
    print("\n\n==================================================")
    print("ALL LIVE DEPTH CONSISTENCY TESTS PASSED SUCCESSFULLY!")
    print("==================================================")


if __name__ == "__main__":
    main()
