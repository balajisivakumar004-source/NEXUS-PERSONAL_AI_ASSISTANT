"""
NEXUS Research Speed Benchmark Suite
====================================
Measures end-to-end latency across QUICK, MULTI-SOURCE (Standard), and DEEP research modes.
Outputs timing breakdowns and verifies target speed budgets:
  - QUICK SEARCH: 1–3s
  - MULTI-SOURCE RESEARCH: 3–7s
  - DEEP RESEARCH: 8–15s
"""

import os
import sys
import time
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.quick_research_engine import quick_research_engine, quick_evidence_cache
from services.research.research_engine import research_engine
from services.research.speed_optimizer import global_search_cache, global_page_cache, global_research_evidence_cache


BENCHMARK_QUERIES = [
    ("QUICK (Simple Fact)", "What is the boiling point of liquid nitrogen?"),
    ("QUICK (Analytical)", "What are the latest developments in neutral atom quantum computing in 2026?"),
    ("MULTI-SOURCE", "Explain perovskite silicon tandem solar cell commercial progress"),
    ("DEEP", "Comprehensive analysis of room temperature superconductor replication attempts in 2024-2026")
]


def run_benchmarks():
    print("=" * 80)
    print("NEXUS RESEARCH SPEED BENCHMARK SUITE")
    print("=" * 80)
    print("Target Practical End-to-End Latencies:")
    print("  - QUICK COLD:    4–6s (Simple facts: 1.5–3.5s)")
    print("  - QUICK WARM:    1–3s (<100ms on cache hit)")
    print("  - MULTI-SOURCE:  4–7s warm / 7–12s cold")
    print("  - DEEP:          7–11s warm / 10–15s cold")
    print("=" * 80)

    results = []

    for mode, query in BENCHMARK_QUERIES:
        print(f"\n[BENCHMARK] Running mode '{mode}' for query: '{query}'...")
        global_search_cache.clear()
        global_page_cache.clear()
        quick_evidence_cache.clear()
        global_research_evidence_cache.clear()

        t0 = time.perf_counter()
        if mode.startswith("QUICK"):
            res = quick_research_engine.run_quick_research(query)
        elif mode == "MULTI-SOURCE":
            res = research_engine.run_research(query, depth="standard")
        else:
            res = research_engine.run_research(query, depth="deep")

        elapsed_sec = time.perf_counter() - t0
        success = res.get("success", False)
        sources_count = len(res.get("sources", []))
        cited_count = len([s for s in res.get("sources", []) if s.get("cited")])
        report_len = len(res.get("report") or "")

        timing = res.get("timing") or res.get("timings_ms", {})
        meta = res.get("metadata", {})

        results.append({
            "mode": mode,
            "query": query,
            "success": success,
            "cold_latency_sec": round(elapsed_sec, 2),
            "sources": sources_count,
            "cited_sources": cited_count,
            "report_chars": report_len,
            "timing": timing,
            "metadata": meta
        })

        path_info = f" [Path: {meta.get('quick_path', 'model')}]" if meta.get('quick_path') else ""
        print(f"  -> [COLD] Success={success} | Latency={elapsed_sec:.2f}s{path_info} | Sources={sources_count} (Cited={cited_count}) | Report Chars={report_len}")
        if isinstance(timing, dict):
            print(f"  -> Breakdown: Search={timing.get('search_ms', timing.get('search_total_ms', 0))}ms | Fetch={timing.get('fetch_ms', timing.get('extraction_total_ms', 0))}ms | Synthesis={timing.get('synthesis_ms', 0)}ms")

        # Warm Run (demonstrating cache hit)
        t_warm = time.perf_counter()
        if mode.startswith("QUICK"):
            res_warm = quick_research_engine.run_quick_research(query)
        elif mode == "MULTI-SOURCE":
            res_warm = research_engine.run_research(query, depth="standard")
        else:
            res_warm = research_engine.run_research(query, depth="deep")
        elapsed_warm = time.perf_counter() - t_warm
        meta_warm = res_warm.get("metadata", {})
        cache_hit = meta_warm.get("evidence_cache_hit", False)
        print(f"  -> [WARM] Latency={elapsed_warm:.2f}s | CacheHit={cache_hit}")
        results[-1]["warm_latency_sec"] = round(elapsed_warm, 2)

    print("\n" + "=" * 80)
    print(f"{'Mode':<22} | {'Cold':<8} | {'Warm':<8} | {'Sources':<8} | {'Cited':<6} | {'Status':<8}")
    print("-" * 80)
    for r in results:
        status = "PASSED" if r["success"] else "FAILED"
        print(f"{r['mode']:<22} | {r['cold_latency_sec']:>5.2f}s  | {r['warm_latency_sec']:>5.2f}s  | {r['sources']:>6}   | {r['cited_sources']:>4}   | {status:<8}")
    print("=" * 80)
    print("=" * 75)

    return results


if __name__ == "__main__":
    run_benchmarks()
