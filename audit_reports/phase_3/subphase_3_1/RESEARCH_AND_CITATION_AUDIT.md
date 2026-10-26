# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.1
## AI RESEARCH & CITATION RELIABILITY AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_1/RESEARCH_AND_CITATION_AUDIT.md`  
**Audit Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.1: Architecture Audit & Gap Analysis  
**Engineering Team:** AI Research & Grounding Specialist, LLM Orchestration Engineer, QA Automation Architect  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

Grounding an AI assistant with real-time web research is vital to overcome model knowledge cutoff dates, eliminate hallucinations on current events, and provide verifiable citations.

During previous engineering cycles, the NEXUS research infrastructure underwent major modernization, introducing `FastResearchEngine`, multi-provider parallel search failover (Tavily, SearXNG, Serper, Brave), and automated citation formatting.

This audit reviews the current research pipeline, verifies previously completed modernization milestones, and identifies residual gaps.

---

## 2. Research Pipeline Architecture

```mermaid
flowchart TD
    UserQuery["User Query"] --> Optimizer["query_optimizer.py<br>Generate Search Query & Temporal Filters"]
    Optimizer --> CacheCheck{"Cache Hit?<br>data/research_cache.json (TTL: 1h)"}
    CacheCheck -->|Yes| CachedPayload["Return Cached Synthesis & Sources"]
    CacheCheck -->|No| ParallelDispatch["Multi-Provider Parallel Dispatch<br>(ThreadPoolExecutor)"]
    
    ParallelDispatch --> Tavily["Tavily Provider (Primary)"]
    ParallelDispatch --> SearxNG["SearXNG Provider (Self-Hosted)"]
    ParallelDispatch --> Serper["Serper / Google API"]
    ParallelDispatch --> Brave["Brave Search Provider"]
    
    Tavily & SearxNG & Serper & Brave --> Aggregate["Result Aggregator & Deduplicator"]
    Aggregate --> Rank["Quality Scoring & Domain Authority Filter"]
    Rank --> Synthesis["Synthesize Answer with Citation Footnotes"]
    Synthesis --> CacheStore["Store in research_cache.json"]
    CacheStore --> FinalOutput["Grounded Response + Sources"]
```

---

## 3. Verification of Previously Completed Modernization

The audit confirmed that previous modernization work on the research subsystem remains intact and passing:

1. **Multi-Provider Failover:**
   - Validated via `test_search_provider_failover.py` and `test_final_search_acceptance.py`.
   - If Tavily hits quota exhaustion (HTTP 429 / HTTP 402), the system fails over immediately to SearXNG or Serper without hanging the request.
2. **Quota Handling:**
   - Validated via `test_tavily_quota_handling.py`. Quota exhaustion states are tracked and prevent subsequent requests from hammering the exhausted provider during the cooldown window.
3. **Response Latency Hardening:**
   - Validated via `test_search_quality_latency_hardening.py`. Parallel dispatch bounds search turnaround to under 2.5 seconds on fast connections.
4. **Citation Format:**
   - Sources are formatted into clickable Markdown reference links: `[[1] Source Title](URL)`.

---

## 4. Citation Correspondence & Grounding Fidelity

### Citation Fidelity Mechanism
- `FastResearchEngine.synthesize()` pairs extracted text snippets with their source URLs.
- The synthesis prompt instructs the LLM:
  *"Every factual statement derived from the web must cite the corresponding source number [1], [2]. Do not invent URLs or domains."*

### Residual Limitations & Gaps Identified:
1. **Citation Over-Attribution:**
   - When synthesizing multiple sources, the model sometimes attaches citations to general knowledge claims that were not present in the cited snippet.
2. **Conflicting Source Resolution:**
   - When two search results report conflicting information (e.g., conflicting dates or figures), the research engine currently presents a blended average or whichever source appeared first in the snippet list, rather than explicitly highlighting the discrepancy to the user.
3. **Deep Web & PDF Ingestion:**
   - The engine only consumes search engine summary snippets (100–300 words). It does not perform full webpage or PDF scraping for in-depth technical analysis.

---

## 5. Temporal Filtering & Freshness Detection

### Freshness Heuristics in `query_optimizer.py`
- Freshness triggers detect queries requiring recent data:
  - Relative dates: `"today"`, `"yesterday"`, `"this week"`, `"latest"`, `"current"`.
  - Event keywords: `"stock price"`, `"weather"`, `"election"`, `"release date"`.
- **Identified Gap:** The optimizer does not dynamically compute the current date in relative queries when formulating search strings. For example, a query "What was released two days ago?" should resolve to an exact date range (e.g., `after:2026-10-24`), but instead sends the raw relative phrase to search providers.

---

## 6. Research & Citation Audit Verdict & Matrix

| Feature | Audited Status | Verification Reference | Phase 3 Action |
| :--- | :--- | :--- | :--- |
| **Search Failover** | Fully Implemented | `test_search_provider_failover.py` | Maintain (no rewrite) |
| **Quota Recovery** | Fully Implemented | `test_tavily_quota_handling.py` | Maintain |
| **Result Caching** | Fully Implemented | `data/research_cache.json` | Maintain |
| **Conflict Detection** | Partially Implemented | Heuristic discrepancy notice | Enhance conflict resolution logic |
| **Date Resolution** | Missing | Raw string passed to search API | Add dynamic calendar date injection |
| **Full Page Scrape** | Missing | Snippet-only consumption | Evaluate lightweight DOM extractor |
