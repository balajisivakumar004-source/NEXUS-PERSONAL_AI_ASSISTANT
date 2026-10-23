import os
import sys
import time
import json
from unittest.mock import patch

# Ensure project root in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.research.quick_research_engine import quick_research_engine


def run_live_quick_benchmarks():
    print("=" * 70)
    print("LIVE NEXUS QUICK FAST HYBRID ARCHITECTURE BENCHMARKS")
    print("=" * 70)

    # -------------------------------------------------------------
    # TEST 1: Live Primary QUICK Test (Serper + Gemini 3.5 Flash-Lite)
    # -------------------------------------------------------------
    q1 = "What are the latest developments in solid-state battery technology?"
    print(f"\n[LIVE TEST 1] Query: '{q1}'")
    t0 = time.perf_counter()
    res1 = quick_research_engine.run_quick_research(q1)
    dur1 = round(time.perf_counter() - t0, 2)

    meta1 = res1.get("metadata", {})
    timings1 = res1.get("timings_ms", {})
    words1 = len((res1.get("report") or "").split())
    chars1 = len(res1.get("report") or "")

    print(f"Status: Success={res1.get('success')}, Total Elapsed={dur1}s")
    print(f"Engine: {meta1.get('quick_engine')}")
    print(f"Search Provider: {meta1.get('search_provider')}")
    print(f"Synthesis Provider: {meta1.get('synthesis_provider')}")
    print(f"Fallback Triggered: {meta1.get('fallback_triggered')} (Reason: {meta1.get('fallback_reason')})")
    print(f"Timings (ms):")
    print(f"  Search:             {timings1.get('search_ms')} ms (Serper: {timings1.get('serper_ms')} ms, xKiro: {timings1.get('xkiro_ms')} ms)")
    print(f"  Source Selection:   {timings1.get('source_selection_ms')} ms")
    print(f"  Optional Fetch:     {timings1.get('optional_fetch_ms')} ms (Fetches: {meta1.get('full_page_fetches')})")
    print(f"  Gemini Synthesis:   {timings1.get('gemini_ms')} ms")
    print(f"  Citation Valid:     {timings1.get('citation_validation_ms')} ms")
    print(f"  Total ms:           {timings1.get('total_ms')} ms")
    print(f"Sources Used:         {meta1.get('search_results_used')}")
    print(f"Word Count:           {words1} words ({chars1} chars)")
    print(f"\nReport Preview:\n{(res1.get('report') or '')[:350]}...\n")

    # -------------------------------------------------------------
    # TEST 2: Second Live QUICK Test (Serper + Gemini 3.5 Flash-Lite)
    # -------------------------------------------------------------
    q2 = "What is the current roadmap for commercial nuclear fusion reactors?"
    print(f"\n[LIVE TEST 2] Query: '{q2}'")
    t0 = time.perf_counter()
    res2 = quick_research_engine.run_quick_research(q2)
    dur2 = round(time.perf_counter() - t0, 2)

    meta2 = res2.get("metadata", {})
    timings2 = res2.get("timings_ms", {})
    words2 = len((res2.get("report") or "").split())
    chars2 = len(res2.get("report") or "")

    print(f"Status: Success={res2.get('success')}, Total Elapsed={dur2}s")
    print(f"Engine: {meta2.get('quick_engine')}")
    print(f"Search Provider: {meta2.get('search_provider')}")
    print(f"Synthesis Provider: {meta2.get('synthesis_provider')}")
    print(f"Fallback Triggered: {meta2.get('fallback_triggered')}")
    print(f"Timings (ms):")
    print(f"  Search:             {timings2.get('search_ms')} ms")
    print(f"  Gemini Synthesis:   {timings2.get('gemini_ms')} ms")
    print(f"  Total ms:           {timings2.get('total_ms')} ms")
    print(f"Sources Used:         {meta2.get('search_results_used')}")
    print(f"Word Count:           {words2} words ({chars2} chars)")
    print(f"\nReport Preview:\n{(res2.get('report') or '')[:350]}...\n")

    # -------------------------------------------------------------
    # TEST 3: Live Fallback Simulation (Gemini Failure -> Ministral Fallback)
    # -------------------------------------------------------------
    q3 = "What are the latest developments in solid-state battery technology?"
    print(f"\n[LIVE FALLBACK TEST] Query: '{q3}' (Simulating Gemini 429 Quota)")
    
    # We mock only Gemini to simulate 429 quota failure, keeping real live Serper and real live Ministral
    with patch.object(quick_research_engine, '_synthesize_with_gemini', return_value=("", 15.0, "gemini_quota")):
        t0 = time.perf_counter()
        res3 = quick_research_engine.run_quick_research(q3)
        dur3 = round(time.perf_counter() - t0, 2)

    meta3 = res3.get("metadata", {})
    timings3 = res3.get("timings_ms", {})
    words3 = len((res3.get("report") or "").split())

    print(f"Status: Success={res3.get('success')}, Total Elapsed={dur3}s")
    print(f"Engine: {meta3.get('quick_engine')}")
    print(f"Search Provider: {meta3.get('search_provider')}")
    print(f"Synthesis Provider: {meta3.get('synthesis_provider')}")
    print(f"Fallback Triggered: {meta3.get('fallback_triggered')}")
    print(f"Fallback Reason: {meta3.get('fallback_reason')}")
    print(f"Search Queries Count: {meta3.get('search_queries')}")
    print(f"Timings (ms):")
    print(f"  Search:             {timings3.get('search_ms')} ms")
    print(f"  Ministral Synth:    {timings3.get('ministral_ms')} ms")
    print(f"  Total ms:           {timings3.get('total_ms')} ms")
    print(f"Sources Used:         {meta3.get('search_results_used')}")
    print(f"Word Count:           {words3} words")
    print(f"\nReport Preview:\n{(res3.get('report') or '')[:350]}...\n")

    # Save artifact
    benchmark_payload = {
        "test_1_battery": {
            "query": q1,
            "success": res1.get("success"),
            "engine": meta1.get("quick_engine"),
            "total_ms": timings1.get("total_ms"),
            "search_ms": timings1.get("search_ms"),
            "gemini_ms": timings1.get("gemini_ms"),
            "sources_used": meta1.get("search_results_used"),
            "word_count": words1,
            "report": res1.get("report")
        },
        "test_2_fusion": {
            "query": q2,
            "success": res2.get("success"),
            "engine": meta2.get("quick_engine"),
            "total_ms": timings2.get("total_ms"),
            "search_ms": timings2.get("search_ms"),
            "gemini_ms": timings2.get("gemini_ms"),
            "sources_used": meta2.get("search_results_used"),
            "word_count": words2,
            "report": res2.get("report")
        },
        "test_3_gemini_fallback": {
            "query": q3,
            "success": res3.get("success"),
            "engine": meta3.get("quick_engine"),
            "fallback_triggered": meta3.get("fallback_triggered"),
            "fallback_reason": meta3.get("fallback_reason"),
            "search_queries": meta3.get("search_queries"),
            "total_ms": timings3.get("total_ms"),
            "search_ms": timings3.get("search_ms"),
            "ministral_ms": timings3.get("ministral_ms"),
            "sources_used": meta3.get("search_results_used"),
            "word_count": words3,
            "report": res3.get("report")
        }
    }

    with open("scripts/live_quick_hybrid_results.json", "w", encoding="utf-8") as f:
        json.dump(benchmark_payload, f, indent=2)
    print("Benchmark results saved to scripts/live_quick_hybrid_results.json")


if __name__ == "__main__":
    run_live_quick_benchmarks()
