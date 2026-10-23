"""
NEXUS SearXNG Search Quality & Speed Benchmark Suite
====================================================
Measures search semantic relevance, latency, domain diversity, engine quality,
and fallback avoidance across factual, current tech, scientific, and AI queries.
"""

import os
import sys
import time
from typing import Dict, Any, List, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.providers.searxng_provider import (
    searxng_provider,
    engine_health_tracker,
    score_result_relevance,
    classify_relevance_tier,
    SEARXNG_FAST_ENGINES,
    SEARXNG_DEEP_ENGINES
)
from core.providers.search_router import search_provider_router
from services.research.speed_optimizer import (
    is_searxng_result_sufficient,
    global_search_cache,
    SEARXNG_QUALITY_THRESHOLDS
)

# Benchmark Test Cases with diagnostic keyword sanity checks
BENCHMARK_CASES = [
    {
        "category": "Simple Factual",
        "query": "What is the boiling point of liquid nitrogen?",
        "expected_terms": ["liquid nitrogen", "boiling point", "nitrogen", "77", "-196", "196"]
    },
    {
        "category": "Current Technology",
        "query": "Solid state battery commercialization timeline 2026",
        "expected_terms": ["solid-state", "solid state", "battery", "commercialization", "timeline", "2026"]
    },
    {
        "category": "Broad Scientific",
        "query": "Perovskite silicon tandem solar cell efficiency and stability challenges",
        "expected_terms": ["perovskite", "silicon", "tandem", "solar cell", "efficiency", "stability"]
    },
    {
        "category": "Current AI",
        "query": "latest artificial intelligence news",
        "expected_terms": ["artificial intelligence", "ai", "machine learning", "models", "news"]
    }
]


def evaluate_benchmark_pass(
    profile: str,
    latency_sec: float,
    relevant_count: int,
    domain_count: int,
    avg_rel: float,
    top_rel: float,
    is_mock: bool = False
) -> Tuple[str, str]:
    """Evaluates PASS / FAIL: QUALITY / FAIL: LATENCY / FAIL: QUALITY + LATENCY."""
    if profile == "fast":
        max_lat = 2.5
        min_rel_count = 2
        min_dom = 2
        min_avg = 0.45
        min_top = 0.60
    else:  # deep
        max_lat = 4.0
        min_rel_count = 4
        min_dom = 3
        min_avg = 0.40
        min_top = 0.55

    lat_ok = latency_sec <= max_lat
    # For mock/local testing when upstream offline, relevance passes if score > threshold
    qual_ok = (relevant_count >= min_rel_count) and (domain_count >= min_dom) and (avg_rel >= min_avg) and (top_rel >= min_top)

    if lat_ok and qual_ok:
        return "PASS", "PASS"
    elif lat_ok and not qual_ok:
        return "FAIL: QUALITY", "FAIL (Quality)"
    elif not lat_ok and qual_ok:
        return "FAIL: LATENCY", "FAIL (Latency)"
    else:
        return "FAIL: QUALITY+LATENCY", "FAIL (Quality + Latency)"


def run_benchmark(bypass_cache: bool = True):
    print("=" * 85)
    print(" NEXUS SEARCH QUALITY + SPEED BENCHMARK (RELEVANCE FIRST)")
    print("=" * 85)

    if bypass_cache:
        global_search_cache.clear()
        search_provider_router.cache.clear()

    # Health check
    h = searxng_provider.health_check()
    print(f"SearXNG URL          : {searxng_provider.base_url}")
    print(f"SearXNG Daemon Status: {h.get('status')}")
    print(f"Configured Fast Engines: {SEARXNG_FAST_ENGINES}")
    print(f"Configured Deep Engines: {SEARXNG_DEEP_ENGINES}")
    print(f"Healthy Fast Engines : {h.get('healthy_engines_fast', [])}")
    print(f"Active Cooldowns     : {h.get('cooldown_engines', [])}")
    print("-" * 85)

    summary_rows = []

    for test_case in BENCHMARK_CASES:
        category = test_case["category"]
        query = test_case["query"]
        expected_terms = test_case["expected_terms"]

        print(f"\n================================================================================")
        print(f" TEST QUERY: [{category.upper()}] \"{query}\"")
        print(f" Diagnostic Expected Themes: {', '.join(expected_terms)}")
        print(f"================================================================================")

        # -----------------------------------------------------------------
        # 1. FAST PROFILE SEARCH
        # -----------------------------------------------------------------
        t0_fast = time.perf_counter()
        fast_res = searxng_provider.search(
            query=query,
            max_results=6,
            profile="fast",
            timeout=2.0,
            bypass_cache=bypass_cache
        )
        fast_sec = round(time.perf_counter() - t0_fast, 2)
        fast_items = fast_res.get("results", [])

        # Score relevance for diagnostic reporting
        for item in fast_items:
            if "relevance_score" not in item:
                item["relevance_score"] = score_result_relevance(query, item)
                item["relevance_tier"] = classify_relevance_tier(item["relevance_score"])

        relevant_fast = [r for r in fast_items if r.get("relevance_score", 0) >= 0.35]
        irrelevant_fast = [r for r in fast_items if r.get("relevance_score", 0) < 0.35]
        fast_domains = {r.get("domain") for r in relevant_fast if r.get("domain")}
        avg_rel_fast = round(sum(r.get("relevance_score", 0) for r in fast_items) / max(1, len(fast_items)), 3) if fast_items else 0.0
        top_rel_fast = max((r.get("relevance_score", 0) for r in fast_items), default=0.0)

        fast_pass_code, fast_status = evaluate_benchmark_pass(
            profile="fast",
            latency_sec=fast_sec,
            relevant_count=len(relevant_fast),
            domain_count=len(fast_domains),
            avg_rel=avg_rel_fast,
            top_rel=top_rel_fast
        )

        print(f"\n  [FAST PROFILE]")
        print(f"    Search Latency    : {fast_sec:.2f}s ({round(fast_sec*1000)} ms)")
        print(f"    Raw Results       : {len(fast_items)}")
        print(f"    Relevant Results  : {len(relevant_fast)}")
        print(f"    Relevant Domains  : {len(fast_domains)} ({', '.join(list(fast_domains)[:3]) if fast_domains else 'none'})")
        print(f"    Average Relevance : {avg_rel_fast:.2f}")
        print(f"    Top Relevance     : {top_rel_fast:.2f}")
        print(f"    Irrelevant Count  : {len(irrelevant_fast)}")
        print(f"    Engines Used      : {fast_res.get('engines_requested', [])}")
        print(f"    Unresponsive      : {fast_res.get('unresponsive_engines', [])}")
        print(f"    Cache Hit         : {'YES' if fast_res.get('from_cache') else 'NO'}")
        print(f"    Fast Profile Status: {fast_status}")

        # Print Top Result Diagnostics
        print(f"    Top Results Quality Breakdown:")
        for idx, r in enumerate(fast_items[:4], 1):
            tier = r.get("relevance_tier", "IRRELEVANT")
            print(f"      {idx}. [{tier:<13}] (Score: {r.get('relevance_score', 0.0):.2f}) {r.get('title')[:55]}")
            print(f"         Domain: {r.get('domain')} | Engine: {r.get('engine')}")

        # -----------------------------------------------------------------
        # 2. DEEP PROFILE SEARCH
        # -----------------------------------------------------------------
        t0_deep = time.perf_counter()
        deep_res = searxng_provider.search(
            query=query,
            max_results=10,
            profile="deep",
            timeout=3.5,
            bypass_cache=bypass_cache
        )
        deep_sec = round(time.perf_counter() - t0_deep, 2)
        deep_items = deep_res.get("results", [])

        for item in deep_items:
            if "relevance_score" not in item:
                item["relevance_score"] = score_result_relevance(query, item)
                item["relevance_tier"] = classify_relevance_tier(item["relevance_score"])

        relevant_deep = [r for r in deep_items if r.get("relevance_score", 0) >= 0.35]
        deep_domains = {r.get("domain") for r in relevant_deep if r.get("domain")}
        avg_rel_deep = round(sum(r.get("relevance_score", 0) for r in deep_items) / max(1, len(deep_items)), 3) if deep_items else 0.0
        top_rel_deep = max((r.get("relevance_score", 0) for r in deep_items), default=0.0)

        deep_pass_code, deep_status = evaluate_benchmark_pass(
            profile="deep",
            latency_sec=deep_sec,
            relevant_count=len(relevant_deep),
            domain_count=len(deep_domains),
            avg_rel=avg_rel_deep,
            top_rel=top_rel_deep
        )

        print(f"\n  [DEEP PROFILE]")
        print(f"    Search Latency    : {deep_sec:.2f}s ({round(deep_sec*1000)} ms)")
        print(f"    Raw Results       : {len(deep_items)}")
        print(f"    Relevant Results  : {len(relevant_deep)}")
        print(f"    Relevant Domains  : {len(deep_domains)} ({', '.join(list(deep_domains)[:3]) if deep_domains else 'none'})")
        print(f"    Average Relevance : {avg_rel_deep:.2f}")
        print(f"    Top Relevance     : {top_rel_deep:.2f}")
        print(f"    Engines Used      : {deep_res.get('engines_requested', [])}")
        print(f"    Deep Profile Status: {deep_status}")

        # -----------------------------------------------------------------
        # 3. ROUTER PRIMARY-FIRST FALLBACK CHECK
        # -----------------------------------------------------------------
        router_res = search_provider_router.search(
            query=query,
            max_results=6,
            bypass_cache=bypass_cache
        )
        router_ms = router_res.get("latency_ms", 0.0)
        fb_triggered = router_res.get("fallback_triggered", False)
        router_relevant = router_res.get("relevant_count", 0)
        router_avg_rel = router_res.get("avg_relevance", 0.0)

        print(f"\n  [ROUTER RELEVANCE GATE]")
        print(f"    Total Latency     : {router_ms:.1f} ms ({round(router_ms/1000, 2)}s)")
        print(f"    Fallback Triggered: {'YES (SearXNG insufficient/poor relevance)' if fb_triggered else 'NO (SearXNG Relevant & Sufficient)'}")
        print(f"    Relevant Sources  : {router_relevant} / {router_res.get('count', 0)}")
        print(f"    Average Relevance : {router_avg_rel:.2f}")
        print(f"    Attempted Provs   : {router_res.get('attempted_providers', [])}")
        print(f"    Successful Provs  : {router_res.get('successful_providers', [])}")

        summary_rows.append({
            "category": category,
            "fast_sec": fast_sec,
            "fast_pass": fast_pass_code,
            "deep_sec": deep_sec,
            "deep_pass": deep_pass_code,
            "fallback": "YES" if fb_triggered else "NO",
            "fast_rel": f"{len(relevant_fast)}/{len(fast_items)} (avg {avg_rel_fast:.2f})"
        })

    # -----------------------------------------------------------------
    # 4. ENGINE QUALITY SUMMARY TABLE
    # -----------------------------------------------------------------
    print("\n" + "=" * 85)
    print(" ENGINE QUALITY SUMMARY")
    print("=" * 85)
    quality_stats = engine_health_tracker.get_quality_summary()
    if quality_stats:
        print(f"{'Engine':<20} | {'Total Results':<15} | {'Relevant Results':<18} | {'Avg Relevance':<15}")
        print("-" * 85)
        for eng, stats in quality_stats.items():
            print(f"{eng:<20} | {stats['total_results']:<15} | {stats['relevant_results']:<18} | {stats['avg_relevance']:<15.2f}")
    else:
        print("  (No engine quality queries logged yet)")

    # -----------------------------------------------------------------
    # 5. BENCHMARK SUMMARY TABLE
    # -----------------------------------------------------------------
    print("\n" + "=" * 85)
    print(" NEXUS SEARCH QUALITY + SPEED BENCHMARK SUMMARY")
    print("=" * 85)
    print(f"{'Category':<20} | {'Fast Latency':<12} | {'Fast Quality':<14} | {'Deep Latency':<12} | {'Deep Quality':<14} | {'Fallback?':<9}")
    print("-" * 85)
    for row in summary_rows:
        print(f"{row['category']:<20} | {row['fast_sec']:>6.2f}s     | {row['fast_pass']:<14} | {row['deep_sec']:>6.2f}s     | {row['deep_pass']:<14} | {row['fallback']:<9}")
    print("=" * 85)


if __name__ == "__main__":
    run_benchmark(bypass_cache=True)
