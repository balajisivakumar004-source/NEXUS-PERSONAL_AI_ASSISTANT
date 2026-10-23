"""
NEXUS Deep Research Tail-Latency Benchmark Suite
=================================================
Runs 20 cold queries across 5 representative technical topics with bypass_cache=True.
Collects and analyzes:
  - Total end-to-end latency (min, median, p75, p90, p95, max)
  - Detailed stage breakdowns (planning, subquery gen, search dispatch/wait, fetch, synthesis, citation validation)
  - Unaccounted wall-clock time (strictly <= 200ms target)
  - Number of sources retrieved and cited
"""

import os
import sys
import time
import math
import statistics
from typing import List, Dict, Any

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import research_engine


REPRESENTATIVE_TOPICS = [
    "Perovskite-silicon tandem solar cells efficiency records and commercialization barriers",
    "Quantum computing fault-tolerant logical qubits topological versus transmon",
    "Solid state batteries lithium metal anode dendrite suppression and ceramic electrolytes",
    "Nuclear fusion magnetic confinement stellarator Wendelstein 7-X recent plasma results",
    "Neuromorphic computing memristor crossbar arrays edge AI inference efficiency",
]


def percentile(data: List[float], p: float) -> float:
    """Calculates the p-th percentile of sorted data (0 <= p <= 100)."""
    if not data:
        return 0.0
    k = (len(data) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return data[int(k)]
    d0 = data[int(f)] * (c - k)
    d1 = data[int(c)] * (k - f)
    return d0 + d1


def run_benchmark():
    print("=" * 90)
    print("NEXUS DEEP RESEARCH 20-RUN TAIL-LATENCY BENCHMARK (bypass_cache=True)")
    print("=" * 90)

    runs_per_topic = 4
    total_runs = len(REPRESENTATIVE_TOPICS) * runs_per_topic
    run_records: List[Dict[str, Any]] = []

    run_idx = 0
    for topic_idx, topic in enumerate(REPRESENTATIVE_TOPICS, 1):
        print(f"\n[TOPIC {topic_idx}/5] '{topic[:60]}...'")
        for iteration in range(1, runs_per_topic + 1):
            run_idx += 1
            print(f"  -> Run {run_idx:02d}/{total_runs} (Iteration {iteration}/{runs_per_topic})...", end=" ", flush=True)

            t0 = time.perf_counter()
            res = research_engine.run_research(topic, depth="deep", bypass_cache=True)
            wall_sec = round(time.perf_counter() - t0, 3)

            timings = res.get("timings_ms", {})
            sources = res.get("sources", [])
            metadata = res.get("metadata", {})
            cited_sources = metadata.get("cited_sources", [])

            request_total_ms = timings.get("request_total_ms", wall_sec * 1000.0)
            planning_ms = timings.get("planning_ms", 0.0)
            subquery_generation_ms = timings.get("subquery_generation_ms", 0.0)
            search_wait_ms = timings.get("search_wait_ms", 0.0)
            fetch_ms = timings.get("fetch_ms", 0.0)
            synthesis_total_ms = timings.get("synthesis_total_ms", 0.0)
            unaccounted_ms = timings.get("unaccounted_ms", 0.0)

            rec = {
                "run_id": run_idx,
                "topic": topic,
                "wall_sec": wall_sec,
                "total_ms": request_total_ms,
                "planning_ms": planning_ms,
                "subquery_generation_ms": subquery_generation_ms,
                "search_wait_ms": search_wait_ms,
                "fetch_ms": fetch_ms,
                "synthesis_total_ms": synthesis_total_ms,
                "unaccounted_ms": unaccounted_ms,
                "source_count": len(sources),
                "cited_count": len(cited_sources),
                "success": res.get("success", False),
            }
            run_records.append(rec)
            print(f"Done in {wall_sec:.2f}s | Sources: {len(sources)} | Unaccounted: {unaccounted_ms:.1f}ms")

    # Aggregate Statistics
    latencies = sorted([r["wall_sec"] for r in run_records])
    unaccounted_values = [r["unaccounted_ms"] for r in run_records]
    source_counts = [r["source_count"] for r in run_records]
    cited_counts = [r["cited_count"] for r in run_records]

    min_lat = min(latencies)
    median_lat = statistics.median(latencies)
    p75_lat = percentile(latencies, 75)
    p90_lat = percentile(latencies, 90)
    p95_lat = percentile(latencies, 95)
    max_lat = max(latencies)
    avg_unaccounted = statistics.mean(unaccounted_values)
    max_unaccounted = max(unaccounted_values)

    print("\n" + "=" * 90)
    print("BENCHMARK RESULTS SUMMARY (20 Cold Runs)")
    print("=" * 90)
    print(f"Total Runs:       {len(run_records)} (Success: {sum(1 for r in run_records if r['success'])})")
    print(f"Min Latency:      {min_lat:.2f}s")
    print(f"Median Latency:   {median_lat:.2f}s   (Target: <= 12.00s) -> {'PASS' if median_lat <= 12.0 else 'FAIL'}")
    print(f"p75 Latency:      {p75_lat:.2f}s")
    print(f"p90 Latency:      {p90_lat:.2f}s")
    print(f"p95 Latency:      {p95_lat:.2f}s   (Target: <= 15.00s) -> {'PASS' if p95_lat <= 15.0 else 'FAIL'}")
    print(f"Max Latency:      {max_lat:.2f}s")
    print("-" * 90)
    print(f"Avg Unaccounted:  {avg_unaccounted:.2f}ms (Target: <= 200ms)  -> {'PASS' if avg_unaccounted <= 200 else 'FAIL'}")
    print(f"Max Unaccounted:  {max_unaccounted:.2f}ms (Target: <= 200ms)  -> {'PASS' if max_unaccounted <= 200 else 'FAIL'}")
    print(f"Median Sources:   {statistics.median(source_counts)} (min {min(source_counts)}, max {max(source_counts)})")
    print(f"Median Cited:     {statistics.median(cited_counts)} (min {min(cited_counts)}, max {max(cited_counts)})")
    print("=" * 90)

    # Detailed Table
    print("\n| Run | Topic | Wall (s) | Subquery Gen | Search Wait | Fetch | Synthesis | Unaccounted | Sources | Cited |")
    print("|:---:|:------|:--------:|:------------:|:-----------:|:-----:|:---------:|:-----------:|:-------:|:-----:|")
    for r in run_records:
        t_short = r["topic"][:28] + "..." if len(r["topic"]) > 31 else r["topic"]
        print(f"| {r['run_id']:02d}  | {t_short:31s} | {r['wall_sec']:7.2f}s | {r['subquery_generation_ms']:10.1f}ms | {r['search_wait_ms']:9.1f}ms | {r['fetch_ms']:4.0f}ms | {r['synthesis_total_ms']:7.0f}ms | {r['unaccounted_ms']:9.1f}ms | {r['source_count']:7d} | {r['cited_count']:5d} |")

    return {
        "min": min_lat,
        "median": median_lat,
        "p75": p75_lat,
        "p90": p90_lat,
        "p95": p95_lat,
        "max": max_lat,
        "avg_unaccounted": avg_unaccounted,
        "max_unaccounted": max_unaccounted,
        "runs": run_records
    }


if __name__ == "__main__":
    run_benchmark()
