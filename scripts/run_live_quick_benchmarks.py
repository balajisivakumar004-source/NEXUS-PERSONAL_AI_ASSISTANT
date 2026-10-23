import os
import sys
import time
import json
import requests

# Ensure project root in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from services.research.research_engine import ResearchEngine

def run_live_quick_tests():
    print("=" * 60)
    print("LIVE NEXUS QUICK FAST PATH BENCHMARK EXECUTION")
    print("=" * 60)

    engine = ResearchEngine()

    queries = [
        "What are the latest developments in solid-state battery technology?",
        "What is the current roadmap for commercial nuclear fusion reactors?"
    ]

    results = []

    for idx, q in enumerate(queries, 1):
        print(f"\n[TEST {idx}/2] Query: '{q}'")
        t0 = time.perf_counter()
        
        # Test directly through engine
        res = engine.run_research(question=q, depth="quick")
        elapsed = round(time.perf_counter() - t0, 2)
        
        print(f"Status: Success={res.get('success')}, Elapsed={elapsed}s")
        timings = res.get("timings_ms", {})
        print(f"Timings (ms):")
        print(f"  Query Gen:       {timings.get('query_generation_ms')} ms")
        print(f"  Search:          {timings.get('search_total_ms')} ms")
        print(f"  Clustering/Sel:  {timings.get('clustering_ms')} / {timings.get('selection_ms')} ms")
        print(f"  Extraction:      {timings.get('extraction_total_ms')} ms (Fetches: {res.get('metadata', {}).get('full_page_fetches', 0)})")
        print(f"  Claim Analysis:  {timings.get('claim_analysis_ms')} ms (LLM Skipped: {res.get('metadata', {}).get('claim_llm_skipped')})")
        print(f"  Synthesis:       {timings.get('synthesis_ms')} ms")
        print(f"  Citation Valid:  {timings.get('citation_validation_ms')} ms")
        print(f"  Total ms:        {timings.get('total_ms')} ms ({round(timings.get('total_ms', 0)/1000.0, 2)}s)")
        print(f"Sources used:      {len(res.get('sources', []))}")
        print(f"Report Length:     {len(res.get('report', '').split())} words, {len(res.get('report', ''))} chars")
        print(f"Report Preview:\n{res.get('report', '')[:350]}...\n")
        
        results.append({
            "query": q,
            "elapsed_seconds": elapsed,
            "timings_ms": timings,
            "metadata": res.get("metadata", {}),
            "sources_count": len(res.get("sources", [])),
            "report_word_count": len(res.get("report", "").split()),
            "report": res.get("report", "")
        })

    # Also test live via HTTP endpoint
    print("\n" + "=" * 60)
    print("LIVE HTTP ENDPOINT VALIDATION (/api/research)")
    print("=" * 60)
    http_payload = {
        "question": "What are the latest developments in solid-state battery technology?",
        "depth": "quick",
        "requestId": "test-quick-http-1"
    }
    t_http_0 = time.perf_counter()
    http_resp = requests.post("http://127.0.0.1:3000/api/research", json=http_payload, timeout=60)
    http_elapsed = round(time.perf_counter() - t_http_0, 2)
    print(f"HTTP Status: {http_resp.status_code}, Elapsed: {http_elapsed}s")
    if http_resp.status_code == 200:
        http_data = http_resp.json()
        print(f"HTTP Response Success: {http_data.get('success')}")
        print(f"HTTP Executed Depth: {http_data.get('executed_depth')}")
        print(f"HTTP Sources: {len(http_data.get('sources', []))}")
        print(f"HTTP Metadata Fast Path: {http_data.get('metadata', {}).get('quick_fast_path')}")
        print(f"HTTP Report Preview:\n{http_data.get('report', '')[:250]}...\n")

    # Save benchmark artifact
    with open("scripts/live_quick_benchmark_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("Results saved to scripts/live_quick_benchmark_results.json")

if __name__ == "__main__":
    run_live_quick_tests()
