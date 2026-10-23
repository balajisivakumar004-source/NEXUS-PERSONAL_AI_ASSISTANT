"""
Live Verification Script for FREE_ONLY_MODE in QUICK Research
============================================================
Executes:
1. Live QUICK query: 'What are the latest developments in solid-state battery technology?'
   - Checks: free_only_mode=true, search=serper, synthesis=gemini-3.5-flash-lite, paid_routes_blocked=0, success=true
2. Simulated Gemini quota exhaustion
   - Checks: no paid Gemini, no paid Ministral, clean FREE_QUOTA_EXHAUSTED error
"""

import os
import sys
import json
import time
from unittest.mock import patch, MagicMock

# Ensure project root in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from services.research.quick_research_engine import run_quick_research, QuickResearchEngine
from services.research.free_tier_policy import is_free_mode_enabled, policy_manager


def main():
    print("============================================================")
    print("RUNNING LIVE FREE-TIER POLICY VERIFICATION")
    print(f"FREE_ONLY_MODE active: {is_free_mode_enabled()}")
    print("============================================================")

    # 1. Live Primary QUICK run
    question = "What are the latest developments in solid-state battery technology?"
    print(f"\n[Test 1] Executing live query: '{question}'...")
    policy_manager.reset_telemetry()
    t0 = time.perf_counter()
    res1 = run_quick_research(question)
    dur1 = round(time.perf_counter() - t0, 2)

    print(f"\n[Test 1 Results] Success: {res1.get('success')}, Total Time: {dur1}s")
    print(f"Executed Depth: {res1.get('executed_depth')}")
    print(f"Quick Engine: {res1.get('metadata', {}).get('quick_engine')}")
    print(f"Search Provider: {res1.get('metadata', {}).get('search_provider')}")
    print(f"Synthesis Provider: {res1.get('metadata', {}).get('synthesis_provider')}")
    print(f"Free Only Mode: {res1.get('metadata', {}).get('free_only_mode')}")
    print(f"Paid Routes Blocked: {res1.get('metadata', {}).get('paid_routes_blocked')}")
    print(f"Providers Allowed: {res1.get('metadata', {}).get('providers_allowed')}")
    print(f"Providers Skipped: {res1.get('metadata', {}).get('providers_skipped')}")
    print(f"Sources Count: {len(res1.get('sources', []))}")
    print(f"Report Length: {len(res1.get('report', '') or '')} chars (~{len((res1.get('report', '') or '').split())} words)")
    print(f"\nReport Preview:\n{res1.get('report', '')[:400]}...\n")

    # 2. Simulated Gemini Quota Exhaustion under FREE_ONLY_MODE
    print("\n[Test 2] Simulating Gemini quota exhaustion under FREE_ONLY_MODE...")
    engine2 = QuickResearchEngine()
    policy_manager.reset_telemetry()

    mock_gemini_client = MagicMock()
    mock_gemini_client.models.generate_content.side_effect = Exception("429 Resource has been exhausted (quota limit reached)")
    engine2._get_gemini_client = MagicMock(return_value=mock_gemini_client)

    # Mock xkiro chat to fail with 402 or no free keys
    engine2.xkiro.chat = MagicMock(side_effect=Exception("402 payment_required: insufficient wallet balance"))

    t0_sim = time.perf_counter()
    res2 = engine2.run_quick_research(question)
    dur2 = round(time.perf_counter() - t0_sim, 2)

    print(f"\n[Test 2 Results] Success: {res2.get('success')}, Error Code: {res2.get('error_code')}")
    print(f"Error Message: {res2.get('error')}")
    print(f"Free Only Mode: {res2.get('free_only_mode')}")
    print(f"Paid Routes Blocked: {res2.get('metadata', {}).get('paid_routes_blocked')}")
    print(f"Providers Skipped: {res2.get('metadata', {}).get('providers_skipped')}")

    out_file = os.path.join(PROJECT_ROOT, "scripts", "live_free_tier_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump({
            "test_1_live_success": {
                "success": res1.get("success"),
                "duration_sec": dur1,
                "quick_engine": res1.get("metadata", {}).get("quick_engine"),
                "search_provider": res1.get("metadata", {}).get("search_provider"),
                "synthesis_provider": res1.get("metadata", {}).get("synthesis_provider"),
                "free_only_mode": res1.get("metadata", {}).get("free_only_mode"),
                "paid_routes_blocked": res1.get("metadata", {}).get("paid_routes_blocked"),
                "providers_allowed": res1.get("metadata", {}).get("providers_allowed"),
                "sources_count": len(res1.get("sources", [])),
                "words_count": len((res1.get("report") or "").split())
            },
            "test_2_simulated_exhaustion": {
                "success": res2.get("success"),
                "error_code": res2.get("error_code"),
                "error": res2.get("error"),
                "free_only_mode": res2.get("free_only_mode"),
                "paid_routes_blocked": res2.get("metadata", {}).get("paid_routes_blocked"),
                "providers_skipped": res2.get("metadata", {}).get("providers_skipped")
            }
        }, f, indent=2)

    print(f"\nSaved live free tier results to {out_file}")


if __name__ == "__main__":
    main()
