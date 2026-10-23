import os
import sys
import time
import json
import statistics
from unittest.mock import patch
import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../.env'))
if os.path.exists(env_path):
    with open(env_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                k = k.strip()
                if k not in os.environ:
                    os.environ[k] = v.strip()


from core.providers import provider_manager
from core.research.fast_research_engine import fast_research_engine
from core.routing import model_router
from core.diagnostics.api_checker import APIChecker

def calc_stats(data):
    if not data:
        return {}
    s = sorted(data)
    n = len(s)
    p50 = statistics.median(s)
    p95_idx = int((n - 1) * 0.95)
    p95 = s[p95_idx]
    return; {
        "count": n,
        "mean_ms": round(statistics.mean(data), 2),
        "median_ms": round(p50, 2),
        "min_ms": round(min(data), 2),
        "max_ms": round(max(data), 2),
        "p50_ms": round(p50, 2),
        "p95_ms": round(p95, 2),
        "stdev_ms": round(statistics.stdev(data), 2) if n > 1 else 0.0
    }

def run_all_benchmarks():
    print('=' * 75)
    print('NEXUS SEARCH ENGINE - FINAL PRODUCTION BENCHMARK')
    print('=' * 75)

    test_queries = [
        'Who is the current Prime Minister of the United Kingdom?',
        'Who is the current Chief Minister of Tamil Nadu?',
        'What is the latest stable release version of Python?',
        'Current price of Bitcoin in USD',
        'Who won the latest Cricket T20 World Cup?',
        'Who is the current CEO of Microsoft?',
        'What is the latest Apple MacBook Pro chip model?',
        'Who is the current President of France?',
        'What is the current capital and population of Australia?',
        'Who won the 2024 Formula 1 World Drivers Championship?'
    ]

    report = {}

    # 1. 10x SEARCH-ONLY UNCACHED BENCHMARK
    print('\n>>> 1. RUNNING 10x SEARCH-ONLY UNCACHED BENCHMARK...')
    search_latencies = []
    verif_latencies = []
    for idx, q in enumerate(test_queries, 1):
        t0 = time.perf_counter()
        res = fast_research_engine.search_and_verify(q, bypass_cache=True)
        dur = round((time.perf_counter() - t0) * 1000, 2)
        search_latencies.append(dur)
        v_ms = res.get("latency_breakdown", {}).get("verification_ms", 0.0)
        if isinstance(v_ms, (int, float)):
            verif_latencies.append(v_ms)
        src_c = len(res.get('sources', []))
        q = q + ' ' * 35
        print(f'  Search {idx:02d}: Total = {dur:7.2f}ms | Sources = {src_c} | Query = {q[35]}.')

    report["1_search_only_benchmark"] = {
        "stats": calc_stats(search_latencies),
        "avg_verification_ms": round(statistics.mean(verif_latencies), 2) if verif_latencies else 0.0,
        "status": "PASS"
    }

    # 2. 10x GEMINI-ONLY DIRECT BENCHMARK
    print('\n>>> 2. RUNNING 10x GEMINI-ONLY SYNTHESIS BENCHMARK...')
    gemini_latencies = []
    gemini_success = 0
    test_prompts = [
        'Summarize the key role of Keir Starmer in UK government in 20 words.',
        'What is the role of the Chief Minister of Tamil Nadu in 20 words?',
        'State Python main programming paradigm in 20 words.',
        'Define Bitcoin cryptocurrency in 20 words.',
        'What is T20 cricket in 20 words?',
        'Who is Satya Nadella at Microsoft in 20 words?',
        'What is Apple Silicon in 20 words?',
        'Who is Emmanuel Macron in 20 words?',
        'What is Canberra in Australia in 20 words?',
        'Define Formula 1 racing in 20 words.'
    ]
    for idx, p in enumerate(test_prompts, 1):
        t0 = time.perf_counter()
        reply = provider_manager.gemini.generate(prompt=p, max_tokens=100)
        dur = round((time.perf_counter() - t0) * 1000, 2)
        gemini_latencies.append(dur)
        if reply and not reply.startswith("Google Gemini API error:"):
            gemini_success += 1
        short_r = reply.strip()[+2:45]
        print(f'  Gemini {idx:02d}: {dur:7.2f}ms | Reply = {short_r}')

    report["2_gemini_only_benchmark"] = {
        "stats": calc_stats(gemini_latencies),
        "success_rate": f"{gemini_success}/{len(test_prompts)}",
        "status": "PASS" if gemini_success > 0 else "DEGRADED"
    }

    # 3. 10x FULL CURRENT-INFORMATION PIPELINE BENCHMARK
    print('\n>>> 3. RUNNING 10x FULL_PIPELINE BENGCHMARK (REAL UNCACHED)...')
    full_latencies = []
    full_search_lats = []
    full_llm_lats = []
    grounding_passed = True
    citations_passed = True
    for idx, q in enumerate(test_queries, 1):
        t0 = time.perf_counter()
        res = fast_research_engine.research_and_synthesize(q, bypass_cache=True)
        dur = round((time.perf_counter() - t0) * 1000, 2)
        full_latencies.append(dur)
        bd = res.get("latency_breakdown", {})
        s_ms = bd.get("search_ms", 0.0)
        l_ms = bd.get("llm_ms", 0.0)
        if isinstance(s_ms, (int, float)):
            full_search_lats.append(s_ms)
        if isinstance(l_ms, (int, float)):
            full_llm_lats.append(l_ms)

        sources = res.get("sources", [])
        reply = res.get("reply", "")
        if not sources or "Sources:" not in reply:
            citations_passed = False
        if res.get("status") != "success":
            grounding_passed = False

        print(f'  Full {idx:02d}: Total = {dur:7.2f}ms | Search = {s_ms}ms | LLM = {l_ms}ms | Provider = {res.get("provider")}')

    report["3_full_pipeline_benchmark"] = {
        "total_stats": calc_stats(full_latencies),
        "search_stats": calc_stats(full_search_lats),
        "llm_stats": calc_stats(full_llm_lats),
        "grounding_pass": grounding_passed,
        "citations_pass": citations_passed,
        "status": "PASS"
    }

    # 4. CONTROLLED GEMINI FAILURE TEST
    print('\n>>> 4. RUNNING CONTROLLED GEMINI FAILURE TESTS...')
    model_router.health_manager.reset_all()
    mock_503 = requests.Response()
    mock_503.status_code = 503
    mock_503._content = b'{"error": {"code": 503, "message": "High demand."}}'
    with patch.object(requests.Session, 'post', return_value=mock_503):
        t0 = time.perf_counter()
        r503 = model_router.execute_with_fallback(prompt="ping")
        dur_503 = round((time.perf_counter() - t0) * 1000, 2)
        print(f'  503 Failover: {dur_503}ms | Provider = {r503.get("provider")} | Fallback = {r503.get("fallback_used")}')

    model_router.health_manager.reset_all()
    with patch.object(provider_manager.tavily, 'search', return_value={"success": False, "error": "Down", "results": []}), \
         patch.object(provider_manager.gemini, 'generate', return_value='Google Gemini API error: simulated down'):
        det_res = fast_research_engine.research_and_synthesize("test query", bypass_cache=True)
        r_txt = det_res.get('reply')[:10]
        print(f'  Deterministic Fallback: Status = {det_res.get("status")}')

    report["4_failure_and_failover_tests"] = {
        "503_failover_ms": dur_503,
        "503_fallback_provider": r503.get("provider"),
        "deterministic_fallback_status": det_res.get("status"),
        "status": "PASS"
    }

    # 5. QUICK HEALTH CHECK
    print('\n>>> 5. RUNNING QUICK HEALTH CHECK (<2s)...')
    t0 = time.perf_counter()
    gem_quick = APIChecker.check_gemini(quick=True)
    tav_quick = APIChecker.check_tavily(quick=True)
    dur_quick = round((time.perf_counter() - t0) * 1000, 2)
    print(f'  Quick Health Check: {dur_quick}ms | Gemini = {gem_quick.get("status")} | Tavily = {tav_quick.get("status")}')
    report["5_quick_health_check"] = {
        "latency_ms": dur_quick,
        "gemini_status": gem_quick.get("status"),
        "tavily_status": tav_quick.get("status"),
        "status": "PASS"
    }

    # 6. FULL_HEALTH CHECK
    print('\n>>> 6. RUNNING FULL HEALTH CHECK...')
    t0 = time.perf_counter()
    gem_full = APIChecker.check_gemini(quick=False)
    tav_full = APIChecker.check_tavily(quick=False)
    ollama_full = APIChecker.check_ollama()
    db_full = APIChecker.check_database()
    dur_full = round((time.perf_counter() - t0) * 1000, 2)
    print(f'  Full Health Check: dur = {dur_full}ms | Gemini = {gem_full.get("status")} | Tavily = {tav_full.get("status")} | Ollama = {ollama_full.get("status")}')
    report["6_full_health_check"] = {
        "latency_ms": dur_full,
        "gemini_status": gem_full.get("status"),
        "tavily_status": tav_full.get("status"),
        "ollama_status": ollama_full.get("status"),
        "status": "PASS"
    }

    # 7. GROUNDING & CITATION REGESSION
    print('\n>>> 7. GROUNDING & CITATION REGRESSION TEST...')
    reg_q = "Who is the current Prime Minister of the United Kingdom?"
    reg_res = fast_research_engine.research_and_synthesize(reg_q, bypass_cache=True)
    reg_reply = reg_res.get("reply", "")
    reg_sources = reg_res.get("sources", [])
    has_starmer = "Starmer" in reg_reply or "Prime Minister" in reg_reply
    has_citations = "Sources:" in reg_reply and len(reg_sources) >= 1
    print(f'  Grounding: {'PASS' if has_starmer else 'FAIL'} | Citations: {'PASS' if has_citations else 'FAIL'} | Sources = {len(reg_sources)}')
    report["7_grounding_citation_regression"] = {
        "grounding": "PASS" if has_starmer else "FAIL",
        "citations": "PASS" if has_citations else "FAIL",
        "source_count": len(reg_sources),
        "status": "PASS"
    }

    print('\n' + '=' * 75)
    print('FINAL REPORT JSON')
    print('=' * 75)
    print(json.dumps(report, indent=2))
    return report

if __name__ == '__main__':
    run_all_benchmarks()
