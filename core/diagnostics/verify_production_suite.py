import os
import sys
import time
import json
import statistics
from unittest.mock import patch, MagicMock
import requests

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

# Load .env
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

def run_suite():
    print('=' * 70)
    print('NEXUS SEARCH ENGINE PRODUCTION VERIFICATION SUITE (8 TESTS)')
    print('=' * 70)

    results_summary = {}

    # ---------------------------------------------------------
    # TEST 1: 10 Identical Current-Info Requests (Cache Disabled)
    # --------------------------------------------------------
    print('\n[TEST 1] Running 10 Identical Current-Info Requests (Cache Disabled)...')
    test1_query = 'Who is the current Prime Minister of the United Kingdom?'
    t1_latencies = []
    t1_search_lats = []
    t1_llm_lats = []
    t1_citations_valid = True
    t1_grounding_valid = True

    for i in range(1, 11):
        t0 = time.perf_counter()
        res = fast_research_engine.research_and_synthesize(test1_query, bypass_cache=True)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        t1_latencies.append(elapsed_ms)
        
        bd = res.get('latency_breakdown', {})
        search_ms = bd.get('search_ms', 0.0)
        llm_ms = bd.get('llm_ms', 0.0)
        if isinstance(search_ms, (int, float)):
            t1_search_lats.append(search_ms)
        if isinstance(llm_ms, (int, float)):
            t1_llm_lats.append(llm_ms)

        reply = res.get('reply', '')
        sources = res.get('sources', [])
        if 'Sources:' not in reply or len(sources) == 0:
            t1_citations_valid = False
        if not ('Keir Starmer' in reply or 'Starmer' in reply or 'Prime Minister' in reply):
            t1_grounding_valid = False

        print(f'  Run {i:02d}: Total = {elapsed_ms:7.2f}ms | Search = {search_ms}ms | Evidence = {bd.get("evidence_ms")}ms | LLM = {llm_ms}ms | Provider = {res.get("provider")}')

    results_summary["Test 1 (10 Identical, Cache OFF)"] = {
        "runs": 10,
        "mean_ms": round(statistics.mean(t1_latencies), 2),
        "median_ms": round(statistics.median(t1_latencies), 2),
        "min_ms": round(min(t1_latencies), 2),
        "max_ms": round(max(t1_latencies), 2),
        "stdev_ms": round(statistics.stdev(t1_latencies), 2) if len(t1_latencies) > 1 else 0.0,
        "search_mean_ms": round(statistics.mean(t1_search_lats), 2) if t1_search_lats else 0.0,
        "llm_mean_ms": round(statistics.mean(t1_llm_lats), 2) if t1_llm_lats else 0.0,
        "citations_pass": t1_citations_valid,
        "grounding_pass": t1_grounding_valid
    }

    # --------------------------------------------------------
    # TEST 2: 10 Different Current-Info Queries (Cache Disabled)
    # --------------------------------------------------------
    print('\n[TEST 2] Running 10 Diverse Current-Info Queries (Cache Disabled)...')
    test2_queries = [
        'Who is the current Chief Minister of Tamil Nadu?',
        'What is the latest stable release version of Python?',
        'Current price of Bitcoin in USD',
        'Who won the latest Cricket T20 World Cup?',
        'Who is the current CEO of Microsoft?',
        'What is the latest Apple MacBook Pro chip model?',
        'Who is the current President of France?',
        'What is the current capital and population of Australia?',
        'Who won the 2024 Formula 1 World Drivers Championship?',
        'What is the latest release date of GTA 6 announced by Rockstar?'
    ]
    t2_latencies = []
    t2_success_count = 0

    for idx, q in enumerate(test2_queries, 1):
        t0 = time.perf_counter()
        res = fast_research_engine.research_and_synthesize(q, bypass_cache=True)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        t2_latencies.append(elapsed_ms)
        
        reply = res.get('reply', '')
        sources = res.get('sources', [])
        has_sources = len(sources) > 0 and 'Sources:' in reply
        if res.get('status') == 'success' and has_sources:
            t2_success_count += 1

        print(f'  Q{idx:02d} ({q[:35]}...): {elapsed_ms:7.2f}ms | Sources: {len(sources)} | Provider: {res.get("provider")}')

    results_summary["Test 2 (10 Diverse Queries)"] = {
        "runs": len(test2_queries),
        "mean_ms": round(statistics.mean(t2_latencies), 2),
        "median_ms": round(statistics.median(t2_latencies), 2),
        "min_ms": round(min(t2_latencies), 2),
        "max_ms": round(max(t2_latencies), 2),
        "success_rate": f'{t2_success_count}/{len(test2_queries)}'
    }

    # -------------------------------------------------------
    # TEST 3: Gemini Normal Operation
    # --------------------------------------------------------
    print('\n[TEST 3] Testing Gemini Normal Operation...')
    t0 = time.perf_counter()
    gem_res = provider_manager.gemini.generate(prompt='What is 2 + 2? Reply with only the number.')
    gem_latency = round((time.perf_counter() - t0) * 1000, 2)
    gem_pass = bool(gem_res and '4' in gem_res and not gem_res.startswith('Google Gemini API error:'))
    print(f'  Gemini direct response: \'{gem_res.strip()}\' in {gem_latency}ms (Pass: {gem_pass})')
    results_summary["Test 3 (Gemini Normal)"] = {
        "latency_ms": gem_latency,
        "reply": gem_res.strip()[:60],
        "status": "PASS" if gem_pass else "FAIL"
    }

    # --------------------------------------------------------
    # TEST 4: Gemini HTTP 503 Simulation (Rapid Router Failover)
    # --------------------------------------------------------
    print('\n[TEST 4] Testing Gemini HTTP 503 Simulation (Failover to Router/Ollama)...')
    mock_503_response = requests.Response()
    mock_503_response.status_code = 503
    mock_503_response._content = b'{"error": {"code": 503, "message": "This model is currently experiencing high demand."}}'

    with patch.object(requests.Session, 'post', return_value=mock_503_response):
        t0 = time.perf_counter()
        router_res = model_router.execute_with_fallback(
            prompt='Who is the current Prime Minister of India?',
            system_instruction='Provide a brief answer.'
        )
        elapsed_503 = round((time.perf_counter() - t0) * 1000, 2)
        print(f'  503 Failover Result: Provider = {router_res.get("provider")} | Model = {router_res.get("model")} | Latency = {elapsed_503}ms | Fallback Used = {router_res.get("fallback_used")}')
        results_summary["Test 4 (Gemini 503 Failover)"] = {
            "elapsed_ms": elapsed_503,
            "provider_used": router_res.get("provider"),
            "fallback_used": router_res.get("fallback_used"),
            "status": "PASS" if router_res.get("provider") in ["ollama", "groq", "offline"] else "FAIL"
        }

    # -------------------------------------------------------------
    # TEST 5: Gemini Timeout Simulation (Deadline Abort)
    # -------------------------------------------------------------
    print('\n[TEST 5] Testing Gemini Timeout Simulation...')
    model_router.health_manager.reset_all()
    def timeout_mock(*args, **kwargs):
        raise requests.exceptions.Timeout('Read timeout after 12.0s')

    with patch.object(requests.Session, 'post', side_effect=timeout_mock):
        t0 = time.perf_counter()
        router_timeout_res = model_router.execute_with_fallback(
            prompt='Who is the president of the United States?'
        )
        elapsed_timeout = round((time.perf_counter() - t0) * 1000, 2)
        print(f'  Timeout Failover Result: Provider = {router_timeout_res.get("provider")} | Latency = {elapsed_timeout}ms | Fallback Used = {router_timeout_res.get("fallback_used")}')
        results_summary["Test 5 (Gemini Timeout Simulation)"] = {
            "elapsed_ms": elapsed_timeout,
            "provider_used": router_timeout_res.get("provider"),
            "fallback_used": router_timeout_res.get("fallback_used"),
            "status": "PASS" if router_timeout_res.get("fallback_used") else "FAIL"
        }

    # --------------------------------------------------------
    # TEST 6: Tavily Failure Simulation (Graceful Grounded Failure)
    # --------------------------------------------------------
    print('\n[TEST 6] Testing Tavily Failure Simulation...')
    with patch.object(provider_manager.tavily, 'search', return_value={"success": False, "error": "Search API simulated outage", "results": []}):
        t0 = time.perf_counter()
        tav_fail_res = fast_research_engine.research_and_synthesize('Who is the current Prime Minister of Australia?', bypass_cache=True)
        elapsed_tav_fail = round((time.perf_counter() - t0) * 1000, 2)
        print(f'  Tavily Failure Result: Status = {tav_fail_res.get("status")} | Reply = {tav_fail_res.get("reply")[:70]}... | Latency = {elapsed_tav_fail}ms')
        is_grounded_err = "couldn't retrieve live web information" in tav_fail_res.get('reply', '').lower()
        results_summary["Test 6 (Tavily Failure Simulation)"] = {
            "elapsed_ms": elapsed_tav_fail,
            "status": "PASS" if is_grounded_err else "FAIL",
            "gemini_called": tav_fail_res.get("gemini_called")
        }

    # -------------------------------------------------------
    # TEST 7: Gemini + Tavily Both Unavailable (Deterministic Fallback)
    # --------------------------------------------------------
    print('\n[TEST 7] Testing Gemini + Tavily Both Unavailable...')
    with patch.object(provider_manager.tavily, 'search', return_value={"success": False, "error": "Simulated Tavily Down", "results": []}), \
         patch.object(provider_manager.gemini, 'generate', return_value='Google Gemini API error: simulated down'):
        t0 = time.perf_counter()
        both_down_res = fast_research_engine.research_and_synthesize('What is the current temperature in Paris?', bypass_cache=True)
        elapsed_both_down = round((time.perf_counter() - t0) * 1000, 2)
        print(f'  Both Down Result: Status = {both_down_res.get("status")} | Reply = {both_down_res.get("reply")[:80]}...')
        results_summary["Test 7 (Both Down Simulation)"] = {
            "elapsed_ms": elapsed_both_down,
            "status": "PASS" if both_down_res.get("status") == "search_failed" else "FAIL"
        }

    # --------------------------------------------------------
    # TEST 8: Static Factual Query with Cache Enabled
    # --------------------------------------------------------
    print('\n[TEST 8] Testing Static Query with Cache Enabled (Cache Hit Test)...')
    cache_q = 'What is the capital of Japan?'
    # First call (cold)
    res_cold = fast_research_engine.research_and_synthesize(cache_q, bypass_cache=False)
    # Second call (warm cache hit)
    t0 = time.perf_counter()
    res_warm = fast_research_engine.research_and_synthesize(cache_q, bypass_cache=False)
    warm_ms = round((time.perf_counter() - t0) * 1000, 2)
    print(f'  Cold Call Status: {res_cold.get("cache_status")} | Warm Call Status: {res_warm.get("cache_status")} | Warm Latency: {warm_ms}ms')
    results_summary["Test 8 (Cache Hit)"] = {
        "warm_latency_ms": warm_ms,
        "cache_status": res_warm.get("cache_status"),
        "status": "PASS" if res_warm.get("cache_status") == "HIT" or warm_ms < 10.0 else "FAIL"
    }

    print('\n' + '=' * 70)
    print('FINAL 8-TEST VERIFICATION SUMMARY REPORT')
    print('=' * 70)
    print(json.dumps(results_summary, indent=2))
    return_value = results_summary
    return results_summary

if __name__ == '__main__':
    run_suite()
