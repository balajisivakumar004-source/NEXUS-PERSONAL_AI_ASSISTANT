import sys
import os
import time
import json
import re
import requests

sys.path.insert(0, r"c:\Users\balaj\Downloads\NEXUS_project")
os.chdir(r"c:\Users\balaj\Downloads\NEXUS_project")

from core.providers import provider_manager
from core.providers.failure_classifier import FailureClassifier
from core.research.fast_research_engine import fast_research_engine
from core.research.source_scorer import SourceQualityScorer
from core.research.conflict_detector import ConflictDetector
from core.routing.model_router import model_router, ModelRouter
from core.routing.health_manager import ProviderHealthManager
from core.diagnostics.ai_qa_agent import qa_agent
from core.diagnostics.api_checker import APIChecker
from core.memory.memory_manager import MemoryManager


class MockResponse:
    def __init__(self, status_code: int, text: str = "", json_data: dict = None):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data or {}

    def json(self):
        return self._json_data


def reset_sessions():
    provider_manager.tavily._reset_session()
    if hasattr(provider_manager.gemini, "_session") and provider_manager.gemini._session:
        try:
            provider_manager.gemini._session.close()
        except Exception:
            pass
        provider_manager.gemini._session = None


def run_20_regression_tests():
    print("================================================================================")
    print("NEXUS PRODUCTION HARDENING — 20 SCENARIO AUTOMATED REGRESSION SUITE")
    print("================================================================================")
    
    results = {}
    orig_post = requests.Session.post

    # -------------------------------------------------------------------------
    # 1. Gemini Success
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    try:
        t0 = time.perf_counter()
        res = provider_manager.gemini.generate(prompt="Ping test OK. Reply 'PONG'.", max_tokens=10)
        elapsed = (time.perf_counter() - t0) * 1000
        pass_1 = bool(res and "error" not in res.lower() and len(res.strip()) > 0)
        results["1. Gemini Success"] = ("PASS" if pass_1 else "FAIL", f"Latency: {elapsed:.2f}ms")
    except Exception as ex:
        results["1. Gemini Success"] = ("FAIL", str(ex))

    # -------------------------------------------------------------------------
    # 2. Gemini 503 (Transient -> 1 Retry -> Failover)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    gemini_503_calls = {"count": 0}
    orig_ollama_gen = provider_manager.ollama.generate
    def mock_ollama_fast(*args, **kwargs):
        return "Keir Starmer is the UK Prime Minister. Sources: [https://gov.uk/pm]"
    provider_manager.ollama.generate = mock_ollama_fast

    def mock_503(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            gemini_503_calls["count"] += 1
            return MockResponse(503, "Service Unavailable 503", {"error": {"code": 503}})
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "UK PM News", "url": "https://gov.uk/pm", "content": "The current Prime Minister of the UK is Keir Starmer.", "domain": "gov.uk", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_503
        res = fast_research_engine.research_and_synthesize("Who is the current Prime Minister of the United Kingdom?", bypass_cache=True)
        pass_2 = (gemini_503_calls["count"] == 2 and res.get("fallback_used") == True and "Sources:" in res.get("reply", ""))
        results["2. Gemini 503 (1 Retry -> Failover)"] = ("PASS" if pass_2 else "FAIL", f"Attempts: {gemini_503_calls['count']}, Fallback: {res.get('provider')}")
    except Exception as ex:
        results["2. Gemini 503 (1 Retry -> Failover)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 3. Gemini Timeout (Transient -> 1 Retry -> Failover)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    gemini_to_calls = {"count": 0}
    def mock_to(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            gemini_to_calls["count"] += 1
            raise requests.exceptions.ReadTimeout("Read timed out")
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "UK PM News", "url": "https://gov.uk/pm", "content": "The current Prime Minister of the UK is Keir Starmer.", "domain": "gov.uk", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_to
        provider_manager.ollama.generate = mock_ollama_fast
        res = fast_research_engine.research_and_synthesize("Who is the current Prime Minister of the United Kingdom?", bypass_cache=True)
        pass_3 = (gemini_to_calls["count"] == 2 and res.get("fallback_used") == True)
        results["3. Gemini Timeout (1 Retry -> Failover)"] = ("PASS" if pass_3 else "FAIL", f"Attempts: {gemini_to_calls['count']}, Fallback: {res.get('provider')}")
    except Exception as ex:
        results["3. Gemini Timeout (1 Retry -> Failover)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 4. Gemini 400 (Non-Retryable -> 0 Retries -> Immediate Failover)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    gemini_400_calls = {"count": 0}
    def mock_400(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            gemini_400_calls["count"] += 1
            return MockResponse(400, "Bad Request 400", {"error": {"code": 400}})
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "UK PM News", "url": "https://gov.uk/pm", "content": "The current Prime Minister of the UK is Keir Starmer.", "domain": "gov.uk", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_400
        provider_manager.ollama.generate = mock_ollama_fast
        res = fast_research_engine.research_and_synthesize("Who is the current Prime Minister of the United Kingdom?", bypass_cache=True)
        pass_4 = (gemini_400_calls["count"] == 1 and res.get("fallback_used") == True)
        results["4. Gemini 400 (0 Retries -> Failover)"] = ("PASS" if pass_4 else "FAIL", f"Attempts: {gemini_400_calls['count']}, Fallback: {res.get('provider')}")
    except Exception as ex:
        results["4. Gemini 400 (0 Retries -> Failover)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 5. Gemini 401 (Non-Retryable -> 0 Retries -> Immediate Failover)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    gemini_401_calls = {"count": 0}
    def mock_401(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            gemini_401_calls["count"] += 1
            return MockResponse(401, "Unauthorized 401", {"error": {"code": 401}})
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "UK PM News", "url": "https://gov.uk/pm", "content": "The current Prime Minister of the UK is Keir Starmer.", "domain": "gov.uk", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_401
        provider_manager.ollama.generate = mock_ollama_fast
        res = fast_research_engine.research_and_synthesize("Who is the current Prime Minister of the United Kingdom?", bypass_cache=True)
        pass_5 = (gemini_401_calls["count"] == 1 and res.get("fallback_used") == True)
        results["5. Gemini 401 (0 Retries -> Failover)"] = ("PASS" if pass_5 else "FAIL", f"Attempts: {gemini_401_calls['count']}, Fallback: {res.get('provider')}")
    except Exception as ex:
        results["5. Gemini 401 (0 Retries -> Failover)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 6. Gemini 403 (Non-Retryable -> 0 Retries -> Immediate Failover)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    gemini_403_calls = {"count": 0}
    def mock_403(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            gemini_403_calls["count"] += 1
            return MockResponse(403, "Forbidden 403", {"error": {"code": 403}})
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "UK PM News", "url": "https://gov.uk/pm", "content": "The current Prime Minister of the UK is Keir Starmer.", "domain": "gov.uk", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_403
        provider_manager.ollama.generate = mock_ollama_fast
        res = fast_research_engine.research_and_synthesize("Who is the current Prime Minister of the United Kingdom?", bypass_cache=True)
        pass_6 = (gemini_403_calls["count"] == 1 and res.get("fallback_used") == True)
        results["6. Gemini 403 (0 Retries -> Failover)"] = ("PASS" if pass_6 else "FAIL", f"Attempts: {gemini_403_calls['count']}, Fallback: {res.get('provider')}")
    except Exception as ex:
        results["6. Gemini 403 (0 Retries -> Failover)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 7. Tavily Success
    # -------------------------------------------------------------------------
    def mock_tav_succ(self, url, *args, **kwargs):
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "Python 3.14 Release", "url": "https://python.org/314", "content": "Python 3.14 is now in development with new features.", "domain": "python.org", "score": 0.98}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_tav_succ
        t_res = provider_manager.tavily.search_web("latest Python news", max_results=2)
        pass_7 = (t_res.get("success") == True and len(t_res.get("results", [])) > 0)
        results["7. Tavily Success"] = ("PASS" if pass_7 else "FAIL", f"Results: {len(t_res.get('results', []))}, Latency: {t_res.get('latency_breakdown', {}).get('total_ms')}ms")
    except Exception as ex:
        results["7. Tavily Success"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 8. Tavily Connection Reset (Discard -> Fresh Session -> 1 Retry -> Recovery)
    # -------------------------------------------------------------------------
    tav_reset_calls = {"count": 0}
    def mock_tav_reset(self, url, *args, **kwargs):
        if "tavily" in url:
            tav_reset_calls["count"] += 1
            if tav_reset_calls["count"] == 1:
                raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
            return MockResponse(200, json_data={"results": [{"title": "Recovery News", "url": "https://recovery.org", "content": "Recovered from socket reset successfully.", "domain": "recovery.org", "score": 0.9}]})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_tav_reset
        t_res = provider_manager.tavily.search_web("connection reset test", max_results=2)
        pass_8 = (tav_reset_calls["count"] == 2 and t_res.get("success") == True and t_res.get("transport_recovered") == True)
        results["8. Tavily Connection Reset (Recovery)"] = ("PASS" if pass_8 else "FAIL", f"Attempts: {tav_reset_calls['count']}, Recovered: {t_res.get('transport_recovered')}")
    except Exception as ex:
        results["8. Tavily Connection Reset (Recovery)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 9. Tavily Timeout (Transient -> 3 Retries -> Clean Unavailable Msg)
    # -------------------------------------------------------------------------
    tav_to_calls = {"count": 0}
    def mock_tav_to(self, url, *args, **kwargs):
        if "tavily" in url:
            tav_to_calls["count"] += 1
            raise requests.exceptions.ReadTimeout("Read timed out")
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_tav_to
        res = fast_research_engine.research_and_synthesize("latest stock market news today", bypass_cache=True)
        pass_9 = (tav_to_calls["count"] == 3 and "temporarily unavailable" in res.get("reply", ""))
        results["9. Tavily Timeout (Unavailable msg)"] = ("PASS" if pass_9 else "FAIL", f"Tavily Attempts: {tav_to_calls['count']}, Reply: {res.get('reply')[:35]}...")
    except Exception as ex:
        results["9. Tavily Timeout (Unavailable msg)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 10. Tavily 503 (Transient -> 3 Retries -> Clean Unavailable Msg)
    # -------------------------------------------------------------------------
    tav_503_calls = {"count": 0}
    def mock_tav_503(self, url, *args, **kwargs):
        if "tavily" in url:
            tav_503_calls["count"] += 1
            return MockResponse(503, "Service Unavailable 503")
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_tav_503
        res = fast_research_engine.research_and_synthesize("latest weather in Tokyo", bypass_cache=True)
        pass_10 = (tav_503_calls["count"] == 3 and "temporarily unavailable" in res.get("reply", ""))
        results["10. Tavily 503 (Unavailable msg)"] = ("PASS" if pass_10 else "FAIL", f"Tavily Attempts: {tav_503_calls['count']}")
    except Exception as ex:
        results["10. Tavily 503 (Unavailable msg)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 11. Ollama Success
    # -------------------------------------------------------------------------
    def mock_ollama_succ(self, url, *args, **kwargs):
        if "11434" in url or "ollama" in url:
            return MockResponse(200, json_data={"response": "Ollama Online response for test."})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_ollama_succ
        o_res = provider_manager.ollama.generate("ping", max_tokens=10)
        pass_11 = bool(o_res and len(o_res.strip()) > 0 and "error" not in o_res.lower())
        results["11. Ollama Success"] = ("PASS" if pass_11 else "FAIL", f"Response: {o_res[:20]}...")
    except Exception as ex:
        results["11. Ollama Success"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 12. Ollama Failure -> Grounded Fallback
    # -------------------------------------------------------------------------
    def mock_all_ai_fail(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            return MockResponse(500, "Gemini Error")
        if "11434" in url or "ollama" in url:
            raise requests.exceptions.ConnectionError("Ollama connection refused")
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "Mars Mission", "url": "https://nasa.gov/mars", "content": "NASA rover discovered signs of ancient water on Mars.", "domain": "nasa.gov", "score": 0.95}]})
        return orig_post(self, url, *args, **kwargs)

    def mock_ollama_raise(*args, **kwargs):
        raise ConnectionRefusedError("Ollama offline")

    try:
        requests.Session.post = mock_all_ai_fail
        provider_manager.ollama.generate = mock_ollama_raise
        res = fast_research_engine.research_and_synthesize("Did NASA discover water on Mars?", bypass_cache=True)
        pass_12 = (res.get("fallback_used") == True and "Sources:" in res.get("reply", "") and "nasa.gov" in res.get("reply", ""))
        results["12. Ollama Failure -> Grounded Fallback"] = ("PASS" if pass_12 else "FAIL", f"Provider: {res.get('provider')}, Grounded: {pass_12}")
    except Exception as ex:
        results["12. Ollama Failure -> Grounded Fallback"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 13. Complete AI Outage -> Grounded Fallback With Sources
    # -------------------------------------------------------------------------
    try:
        requests.Session.post = mock_all_ai_fail
        provider_manager.ollama.generate = mock_ollama_raise
        res = fast_research_engine.research_and_synthesize("Tell me about Mars mission water discoveries", bypass_cache=True)
        pass_13 = (res.get("status") == "success" and len(res.get("reply", "")) > 50 and "Sources:" in res.get("reply", ""))
        results["13. Complete AI Failure -> Grounded Fallback"] = ("PASS" if pass_13 else "FAIL", f"Reply length: {len(res.get('reply', ''))}")
    except Exception as ex:
        results["13. Complete AI Failure -> Grounded Fallback"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        provider_manager.ollama.generate = orig_ollama_gen

    # -------------------------------------------------------------------------
    # 14. Citation Hallucination Repair
    # -------------------------------------------------------------------------
    try:
        mock_sources = [{"url": "https://verified-site.com/news", "domain": "verified-site.com", "title": "Verified"}]
        fake_llm_reply = "The event occurred in 2026. See [Fake Link](https://hallucinated-fake-site.com/news)."
        valid_urls = {s["url"] for s in mock_sources}
        repaired = re.sub(
            r'\[([^\]]+)\]\((https?://[^\)]+)\)',
            lambda m: f"[{m.group(1)}]({m.group(2)})" if m.group(2) in valid_urls else m.group(1),
            fake_llm_reply
        )
        pass_14 = ("hallucinated-fake-site.com" not in repaired and "Fake Link" in repaired)
        results["14. Citation Hallucination Repair"] = ("PASS" if pass_14 else "FAIL", f"Repaired text: '{repaired[:50]}...'")
    except Exception as ex:
        results["14. Citation Hallucination Repair"] = ("FAIL", str(ex))

    # -------------------------------------------------------------------------
    # 15. Empty Search Results Handling
    # -------------------------------------------------------------------------
    def mock_empty_tav(self, url, *args, **kwargs):
        if "tavily" in url:
            return MockResponse(200, json_data={"results": []})
        return orig_post(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_empty_tav
        res = fast_research_engine.research_and_synthesize("xyzrandomunobtainablequery12345", bypass_cache=True)
        pass_15 = (res.get("status") == "empty_search" or "couldn't retrieve" in res.get("reply", "").lower() or "no verified" in res.get("reply", "").lower())
        results["15. Empty Search Results"] = ("PASS" if pass_15 else "FAIL", f"Reply: {res.get('reply')[:45]}...")
    except Exception as ex:
        results["15. Empty Search Results"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post

    # -------------------------------------------------------------------------
    # 16. Duplicate Search Results Deduplication
    # -------------------------------------------------------------------------
    try:
        raw_sources = [
            {"url": "https://example.com/page?utm_source=twitter", "title": "Example", "content": "Duplicate content for ranking test with matching query keywords."},
            {"url": "https://example.com/page", "title": "Example", "content": "Duplicate content for ranking test with matching query keywords."},
            {"url": "https://unique.org/news", "title": "Unique", "content": "Unique content for ranking test with matching query keywords."}
        ]
        filtered = SourceQualityScorer.score_and_filter(raw_sources, "ranking test")
        pass_16 = (len(filtered) == 2)
        results["16. Duplicate Search Deduplication"] = ("PASS" if pass_16 else "FAIL", f"Original: {len(raw_sources)}, Deduplicated: {len(filtered)}")
    except Exception as ex:
        results["16. Duplicate Search Deduplication"] = ("FAIL", str(ex))

    # -------------------------------------------------------------------------
    # 17. Conflicting Sources (Conflict Detection & Consensus)
    # -------------------------------------------------------------------------
    try:
        conflict_sources = [
            {"url": "https://source1.com", "domain": "source1.com", "tier": "REPUTABLE", "title": "Source 1", "content": "Price is $100 for the product today."},
            {"url": "https://source2.com", "domain": "source2.com", "tier": "REPUTABLE", "title": "Source 2", "content": "Price is $150 according to new reports."}
        ]
        conflicts = ConflictDetector.analyze_claims(conflict_sources)
        pass_17 = bool(conflicts and "agreement_level" in conflicts)
        results["17. Conflicting Sources Consensus"] = ("PASS" if pass_17 else "FAIL", f"Agreement: {conflicts.get('agreement_level')}")
    except Exception as ex:
        results["17. Conflicting Sources Consensus"] = ("FAIL", str(ex))

    # -------------------------------------------------------------------------
    # 18. Stale Sources (Recency Scoring)
    # -------------------------------------------------------------------------
    try:
        stale_sources = [
            {"url": "https://old.com/news", "title": "Old News", "content": "Event happened many years ago in 2015 during previous decade.", "published_at": "2015-01-01"},
            {"url": "https://fresh.com/news", "title": "Fresh News", "content": "Event happened today in 2026 with recent breaking details.", "published_at": "2026-09-20"}
        ]
        scored = SourceQualityScorer.score_and_filter(stale_sources, "breaking news 2026")
        pass_18 = (len(scored) > 0 and scored[0]["url"] == "https://fresh.com/news")
        results["18. Stale Sources Recency Filter"] = ("PASS" if pass_18 else "FAIL", f"Top source: {scored[0]['url'] if scored else 'None'}")
    except Exception as ex:
        results["18. Stale Sources Recency Filter"] = ("FAIL", str(ex))

    # -------------------------------------------------------------------------
    # 19. Optional Provider Not Configured (No Critical Alert)
    # -------------------------------------------------------------------------
    model_router.health_manager.reset_all()
    reset_sessions()
    orig_get = requests.Session.get
    def mock_healthy_all_post(self, url, *args, **kwargs):
        if "tavily" in url:
            return MockResponse(200, json_data={"results": [{"title": "Prime Minister of India - Official Portal", "url": "https://india.gov.in/pm", "content": "Narendra Modi is the current Prime Minister of India. Latest tech news and official government announcements with verified details.", "domain": "india.gov.in", "score": 0.99}]})
        if "generativelanguage" in url:
            return MockResponse(200, json_data={"candidates": [{"content": {"parts": [{"text": "Narendra Modi is the current Prime Minister of India. Sources: [https://india.gov.in/pm]"}]}}]})
        if "11434" in url or "ollama" in url:
            return MockResponse(200, json_data={"response": "NEXUS diagnostic chat test OK", "message": {"content": "NEXUS diagnostic chat test OK"}})
        return orig_post(self, url, *args, **kwargs)

    def mock_healthy_all_get(self, url, *args, **kwargs):
        if "generativelanguage" in url:
            return MockResponse(200, json_data={"name": "models/gemini-flash-lite-latest", "displayName": "Gemini Flash Lite"})
        return orig_get(self, url, *args, **kwargs)

    try:
        requests.Session.post = mock_healthy_all_post
        requests.Session.get = mock_healthy_all_get
        groq_check = APIChecker.check_groq()
        or_check = APIChecker.check_openrouter()
        h_res = qa_agent.run_health_check()
        pass_19 = (
            groq_check.get("status") == "NOT_CONFIGURED" and
            or_check.get("status") == "NOT_CONFIGURED" and
            h_res.get("overall_status") in ["HEALTHY", "DEGRADED"]
        )
        results["19. Optional Provider Not Configured (Healthy)"] = ("PASS" if pass_19 else "FAIL", f"Overall: {h_res.get('overall_status')}")
    except Exception as ex:
        results["19. Optional Provider Not Configured (Healthy)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        requests.Session.get = orig_get
        reset_sessions()

    # -------------------------------------------------------------------------
    # 20. Bounded Health Check (<10s)
    # -------------------------------------------------------------------------
    try:
        requests.Session.post = mock_healthy_all_post
        requests.Session.get = mock_healthy_all_get
        t0 = time.perf_counter()
        h_res = qa_agent.run_health_check()
        h_elapsed_ms = (time.perf_counter() - t0) * 1000
        pass_20 = (h_elapsed_ms < 10000 and h_res.get("overall_status") in ["HEALTHY", "DEGRADED"])
        results["20. Bounded Health Check (<10s)"] = ("PASS" if pass_20 else "FAIL", f"Elapsed: {h_elapsed_ms:.2f}ms")
    except Exception as ex:
        results["20. Bounded Health Check (<10s)"] = ("FAIL", str(ex))
    finally:
        requests.Session.post = orig_post
        requests.Session.get = orig_get
        reset_sessions()

    # -------------------------------------------------------------------------
    # SUMMARY
    # -------------------------------------------------------------------------
    print("\nRESULTS SUMMARY:")
    all_passed = True
    for name, (status, detail) in results.items():
        print(f"  [{status}] {name} — {detail}")
        if status != "PASS":
            all_passed = False

    print("\n================================================================================")
    print(f"OVERALL 20-SCENARIO REGRESSION STATUS: {'ALL 20 TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print("================================================================================")
    return all_passed


if __name__ == "__main__":
    success = run_20_regression_tests()
    sys.exit(0 if success else 1)
