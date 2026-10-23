"""
Live Verification Script for NEXUS Research Final Polish Pass
Runs both required queries against http://localhost:3000/api/research
Captures mode, source count, scores, search/fetch/synthesis/total durations, report length, and citations.
"""

import sys
import os
import json
import time
import requests
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "http://localhost:3000/api/research"

QUERIES = [
    {
        "name": "Neutral-Atom Quantum Computing",
        "question": "Research neutral atom quantum computing in 2026: hardware progress, logical qubits, error correction, scaling challenges, leading companies/labs, and realistic commercialization outlook. Cite reliable sources.",
        "depth": "deep"
    },
    {
        "name": "Small Modular Reactors (SMR) Economic Comparison",
        "question": "Research whether small modular nuclear reactors are economically competitive with conventional nuclear and renewables. Compare evidence from industry, regulators, and independent research, and explain disagreements.",
        "depth": "deep"
    }
]

def run_query(q_item):
    print(f"\n======================================================================")
    print(f"RUNNING LIVE QUERY: {q_item['name']}")
    print(f"Depth: {q_item['depth']}")
    print(f"Question: {q_item['question']}")
    print(f"======================================================================")

    t0 = time.time()
    resp = requests.post(
        BASE_URL,
        json={"question": q_item["question"], "depth": q_item["depth"]},
        timeout=60
    )
    wall_sec = round(time.time() - t0, 2)

    assert resp.status_code == 200, f"Error {resp.status_code}: {resp.text}"
    data = resp.json()
    assert data.get("success") is True, f"Failed: {data.get('error')}"

    timings = data.get("timings_ms", {})
    metadata = data.get("metadata", {})
    sources = data.get("sources", [])
    report = data.get("report", "")

    # Calculate metrics
    search_ms = timings.get("search_ms", timings.get("search_total_ms", 0.0))
    fetch_ms = timings.get("fetch_ms", timings.get("extraction_total_ms", 0.0))
    synthesis_ms = timings.get("synthesis_ms", timings.get("synthesis_total_ms", 0.0))
    total_ms = timings.get("total_ms", timings.get("request_total_ms", 0.0))

    search_sec = round(search_ms / 1000.0, 2)
    fetch_sec = round(fetch_ms / 1000.0, 2)
    synth_sec = round(synthesis_ms / 1000.0, 2)
    total_sec = round(total_ms / 1000.0, 2)

    scores = [s.get("score") for s in sources if s.get("score") is not None]
    max_score = max(scores) if scores else 0.0
    min_score = min(scores) if scores else 0.0
    percentages = [round((s if s > 1.0 else s * 100)) for s in scores]

    words = len(report.split())
    import re
    citations = re.findall(r'\[S\d+\]', report)
    unique_citations = sorted(list(set(citations)))

    print(f"SUCCESS: True")
    print(f"Executed Depth: {data.get('executed_depth')}")
    print(f"Sources Count: {len(sources)}")
    print(f"Sources Scores (canonical): {scores}")
    print(f"Sources Percentages (UI display): {percentages}")
    print(f"Score Range: min={min_score}, max={max_score} (Max %: {max(percentages) if percentages else 0}%)")
    print(f"TIMINGS:")
    print(f"  Search Duration: {search_sec}s ({search_ms}ms)")
    print(f"  Fetch Duration:  {fetch_sec}s ({fetch_ms}ms)")
    print(f"  Synthesis Duration: {synth_sec}s ({synthesis_ms}ms)")
    print(f"  Total Duration:  {total_sec}s ({total_ms}ms)")
    print(f"  Wall Clock:      {wall_sec}s")
    print(f"REPORT STATS:")
    print(f"  Word Count: {words} words")
    print(f"  Character Count: {len(report)} chars")
    print(f"  Citations Count: {len(citations)} total citations, {len(unique_citations)} unique ({unique_citations})")
    print(f"REPORT PREVIEW (first 500 chars):\n{report[:500]}...\n")

    # Assertions
    assert synthesis_ms <= total_ms, f"Synthesis time ({synthesis_ms}) exceeds total time ({total_ms})"
    assert synth_sec <= 6.0, f"Synthesis duration ({synth_sec}s) exceeded hard budget envelope (~5.0s)"
    assert all(0.0 <= s <= 1.0 for s in scores), f"Scores out of bounds [0.0, 1.0]: {scores}"
    assert all(0 <= p <= 100 for p in percentages), f"Percentages out of bounds [0, 100]: {percentages}"
    assert words >= 200, f"Report too short: {words} words"

    return {
        "query": q_item["question"],
        "name": q_item["name"],
        "mode": data.get("executed_depth"),
        "source_count": len(sources),
        "score_range": f"{min_score} - {max_score}",
        "max_percentage": f"{max(percentages)}%",
        "sample_percentages": percentages[:5],
        "search_sec": search_sec,
        "fetch_sec": fetch_sec,
        "synthesis_sec": synth_sec,
        "total_sec": total_sec,
        "wall_sec": wall_sec,
        "word_count": words,
        "citation_count": len(citations),
        "unique_citations": unique_citations,
        "report": report
    }

if __name__ == "__main__":
    results = []
    for q in QUERIES:
        res = run_query(q)
        results.append(res)

    out_file = PROJECT_ROOT / "scripts" / "live_verification_results.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved live verification results to {out_file}")
