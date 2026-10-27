# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 9. SEARCH PROVIDER RELIABILITY, FAILOVER & REQUEST CANCELLATION

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Target Component**: `core/providers/search_router.py` & `core/research/fast_research_engine.py`  

---

### 9.1 Multi-Provider Routing Architecture

The NEXUS Search Subsystem coordinates parallel execution across five distinct search providers:

1. **SearXNG** (Self-hosted privacy meta-search, Fast Profile, 2.0s bounded timeout)
2. **Tavily** (Primary commercial AI research API, verified extracts)
3. **Serper** (Google Search API fallback)
4. **Brave Search** (Independent index privacy fallback)
5. **DuckDuckGo** (Zero-configuration fallback)

### 9.2 Request Cancellation Integration

In high-concurrency desktop environments, a user may cancel an in-flight research request or issue a new question before the previous search finishes. Naive research pipelines continue waiting for search network requests and LLM synthesis, wasting API credits, network sockets, and CPU cycles.

Sub-Phase 3.5 integrated `CancellationRegistry` into the research pipeline:

1. **Pre-Execution Check**:
   Before initiating network calls in `SearchProviderRouter.search()` and `FastResearchEngine.search_and_verify()`, the system checks:
   ```python
   if request_id and cancellation_registry.is_canceled(request_id):
       raise RequestCanceledException(f"Search request {request_id} was canceled before execution")
   ```
2. **Inter-Provider Check**:
   Between provider execution attempts in `_execute_provider()`, the cancellation registry is evaluated, immediately halting further provider attempts if canceled.
3. **Pre-Synthesis Check**:
   Before dispatching LLM synthesis to NVIDIA NIM, Ollama, or Gemini in `FastResearchEngine.research_and_synthesize()`, the cancellation registry is inspected, raising `RequestCanceledException` if canceled.

### 9.3 Deadline & Timeout Budgets

To prevent requests from hanging indefinitely:
- Default `SEARCH_PROVIDER_TIMEOUT` is bounded to `5.0s`.
- SearXNG fast profile timeout is bounded to `2.0s`.
- LLM synthesis thread join is bounded to `6.5s`.
- Global total research latency budget is monitored and recorded via `PerformanceTrace`.

### 9.4 Verification Evidence

- **Adversarial Test 30**: Request registered and canceled in `CancellationRegistry` immediately raises `RequestCanceledException` upon invoking `FastResearchEngine.search_and_verify()`.
- **Production Hardening Test 9**: Tavily timeout gracefully triggers bounded retries and clean unavailable messaging.
- **Production Hardening Test 10**: HTTP 503 from primary search provider gracefully cascades to alternate search providers.
