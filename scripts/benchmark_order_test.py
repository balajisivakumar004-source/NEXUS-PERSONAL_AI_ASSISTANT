"""
Benchmark Order Test for Regression Audit
=========================================
Executes research queries in the exact required sequence:
  1. DEEP alone (baseline)
  2. QUICK simple
  3. DEEP after QUICK
  4. QUICK timeout/fallback
  5. DEEP after timeout
  6. MULTI
  7. DEEP again
"""

import os
import sys
import time
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.quick_research_engine import quick_research_engine, quick_evidence_cache
from services.research.research_engine import research_engine
from services.research.speed_optimizer import (
    global_search_cache,
    global_page_cache,
    global_research_evidence_cache,
    get_executor_telemetry,
    get_research_synthesis_executor,
    get_quick_synthesis_executor
)


def run_ordered_test():
    print("=" * 90)
    print("NEXUS ORDERED REGRESSION BENCHMARK TEST")
    print("=" * 90)

    # Clear all caches initially
    global_search_cache.clear()
    global_page_cache.clear()
    quick_evidence_cache.clear()
    global_research_evidence_cache.clear()

    sequence = [
        ("Step 1: DEEP alone", "deep", "Comprehensive analysis of solid state battery electrolytes in 2025-2026"),
        ("Step 2: QUICK simple", "quick", "What is the speed of light in vacuum?"),
        ("Step 3: DEEP after Quick", "deep", "Comprehensive analysis of solid state battery electrolytes in 2025-2026"),
        ("Step 4: QUICK forced fallback", "quick_fallback", "Why do topological insulators demonstrate quantum hall conductance in 2026?"),
        ("Step 5: DEEP after timeout", "deep_new", "Latest developments in superconducting qubit coherence times in 2026"),
        ("Step 6: MULTI", "standard", "Explain perovskite silicon tandem solar cell commercial progress"),
        ("Step 7: DEEP again", "deep_again", "Comprehensive analysis of room temperature superconductor replication attempts in 2024-2026")
    ]

    results = []

    for label, mode_type, query in sequence:
        print(f"\n--- Running [{label}] | Query: '{query}' ---")
        t0 = time.perf_counter()

        if mode_type == "quick":
            res = quick_research_engine.run_quick_research(query)
        elif mode_type == "quick_fallback":
            res = quick_research_engine.run_quick_research(query)
        elif mode_type == "standard":
            res = research_engine.run_research(query, depth="standard")
        elif mode_type in ("deep", "deep_new", "deep_again"):
            res = research_engine.run_research(query, depth="deep")

        dur = time.perf_counter() - t0
        meta = res.get("metadata", {})
        timing = res.get("timing") or res.get("timings_ms", {})
        sources = res.get("sources", [])
        cited = [s for s in sources if s.get("cited")]

        row = {
            "step": label,
            "mode": mode_type,
            "duration_sec": round(dur, 2),
            "sources": len(sources),
            "cited": len(cited),
            "queue_wait_ms": meta.get("executor_queue_wait_ms", 0.0),
            "active_workers": meta.get("executor_active_workers", 0),
            "pending_jobs": meta.get("executor_pending_jobs", 0),
            "cache_hit": meta.get("evidence_cache_hit", False),
            "success": res.get("success", False)
        }
        results.append(row)

        print(f"  -> Dur={dur:.2f}s | Sources={len(sources)} (Cited={len(cited)}) | QueueWait={row['queue_wait_ms']}ms | CacheHit={row['cache_hit']}")

    print("\n" + "=" * 90)
    print(f"{'Step':<32} | {'Duration':<8} | {'Sources':<8} | {'Cited':<6} | {'Q Wait':<8} | {'CacheHit':<8}")
    print("-" * 90)
    for r in results:
        print(f"{r['step']:<32} | {r['duration_sec']:>6.2f}s | {r['sources']:>6}   | {r['cited']:>4}   | {r['queue_wait_ms']:>6.2f}ms | {str(r['cache_hit']):<8}")
    print("=" * 90)


if __name__ == "__main__":
    run_ordered_test()
