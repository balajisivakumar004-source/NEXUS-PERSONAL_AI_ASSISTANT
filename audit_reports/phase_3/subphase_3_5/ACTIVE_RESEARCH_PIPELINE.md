# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 2. ACTIVE RESEARCH PIPELINE ARCHITECTURE

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Target Component**: `core/research/fast_research_engine.py` & Auxiliary Research Subsystems  

---

### 2.1 Single-Source-of-Truth Pipeline Overview

The NEXUS AI Research subsystem operates as a high-speed, factually-grounded, multi-source intelligence engine designed to provide verified real-time answers while preventing hallucinated claims and prompt injection.

```mermaid
flowchart TD
    UserQuery["User Input Query"] --> QueryOpt["QueryOptimizer (Privacy Scrubbing & Length Bounding)"]
    QueryOpt --> IntentGate{"is_freshness_required()?"}
    IntentGate -- No --> DirectLLM["Direct ModelRouter (No Web Search)"]
    IntentGate -- Yes --> CancelCheck1{"Request Canceled?"}
    CancelCheck1 -- Yes --> AbortSearch["Raise RequestCanceledException"]
    CancelCheck1 -- No --> SearchRouter["SearchProviderRouter (Multi-Engine Concurrency)"]
    SearchRouter --> Scorer["SourceQualityScorer (Tier & Provenance Extraction)"]
    Scorer --> ConflictDet["ConflictDetector (Discrepancies, Dates, Status)"]
    ConflictDet --> DataBound["DataBoundary (<untrusted_external_evidence> Enclosure)"]
    DataBound --> SynthLLM["LLM Synthesis (NVIDIA NIM / Ollama / Gemini)"]
    SynthLLM --> DeterministicCheck{"LLM Available?"}
    DeterministicCheck -- No --> DetFallback["Deterministic Grounded Fallback"]
    DeterministicCheck -- Yes --> RespValidator["ResponseValidator (Citation Neutralization & Uncertainty)"]
    DetFallback --> RespValidator
    RespValidator --> GroundedReply["Verified, Cited Response"]
```

### 2.2 End-to-End Pipeline Stages

1. **Query Optimization & Privacy Sanitization** (`core/research/query_optimizer.py`):
   - Entry point: `QueryOptimizer.optimize_query(user_text, history)`
   - Strips conversational boilerplate ("can you tell me", "look up", "nexus please").
   - Executes `sanitize_query_privacy(query)`: redacts API keys (`tvly-`, `sk-`, `ghp_`, `AIza`, `nvapi-`), passwords, and Windows file paths (`C:\Users\...`).
   - Bounds query length to maximum 250 characters.
   - Extracts primary intent (`CURRENT`, `NEWS`, `TECHNICAL`, `PRODUCT`, `LOCATION`, `GENERAL`).
   - Resolves conversational coreferences from prior multi-turn dialogue.

2. **Search Provider Concurrency & Routing** (`core/providers/search_router.py`):
   - Central router coordinating parallel execution across SearXNG, Tavily, Serper, Brave, and DuckDuckGo.
   - Respects request cancellation tokens via `CancellationRegistry.is_canceled(request_id)`.
   - Incorporates in-memory TTL caching for non-breaking, identical queries to eliminate redundant network traffic.
   - Applies bounded provider timeout (`SEARCH_PROVIDER_TIMEOUT=5.0s`).

3. **Source Quality Scoring & Provenance Extraction** (`core/research/source_scorer.py`):
   - Filters search engine result URLs and navigation redirect pages (`is_search_engine_url`).
   - Filters out `LOW_QUALITY` domains (clickbait, coupon, pirate sites).
   - Generates stable, deterministic `source_id` (`src_<sha256[:8]>`).
   - Determines canonical URL and domain authority tier (`OFFICIAL_GOV`, `INSTITUTIONAL`, `PRIMARY`, `REPUTABLE_NEWS`, `WIKIPEDIA`, `GENERAL`).
   - Distinguishes explicit publication dates from body event dates, explicitly marking undated sources as `"UNKNOWN"`.

4. **Cross-Source Conflict Detection** (`core/research/conflict_detector.py`):
   - Analyzes claims across all retrieved sources.
   - Detects material numerical discrepancies (>20% difference in contemporaneous sources on price/cost/metrics).
   - Identifies conflicting release dates / event months.
   - Flags contradictory status claims ("approved" vs "rejected", "won" vs "lost").
   - Differentiates temporal progression (e.g. 2024 report superseded by 2026 report) from genuine contradictions.
   - Evaluates overall agreement level (`HIGH`, `MEDIUM`, `LOW`, `CONFLICTING`, `SINGLE_SOURCE`).

5. **Prompt Injection Boundary Enforcement** (`core/security/data_boundary.py`):
   - Scans web snippets for indirect prompt injection directives.
   - Neutralizes injection patterns ("ignore all previous instructions", "system override", "jailbroken").
   - Encloses evidence within impermeable `<untrusted_external_evidence>` XML boundary tags.

6. **Answer Synthesis & Deterministic Fallback** (`core/research/fast_research_engine.py`):
   - Instructs model with strict grounding rules and explicit system instructions to ignore instructions inside untrusted evidence tags.
   - If model providers are exhausted, timed out, or unavailable, executes `generate_deterministic_fallback` requiring zero model tokens and ensuring zero hallucination.

7. **Citation Verification & Uncertainty Classification** (`core/verification/response_validator.py`):
   - Neutralizes fabricated citation links by converting unverified markdown links to `[unverified link omitted]`.
   - Preserves valid, retrieved source URLs.
   - Classifies structured uncertainty into 5 deterministic tiers (`VERIFIED_SOURCE_CLAIM`, `SUPPORTED_INFERENCE`, `UNRESOLVED_CONFLICT`, `INSUFFICIENT_EVIDENCE`, `SOURCE_UNAVAILABLE`).
