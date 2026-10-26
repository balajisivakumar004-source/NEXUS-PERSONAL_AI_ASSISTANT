# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.1
## PHASE 3 DETAILED IMPLEMENTATION PLAN & ENGINEERING ROADMAP

**Document ID:** `audit_reports/phase_3/subphase_3_1/PHASE_3_IMPLEMENTATION_PLAN.md`  
**Audit Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.1: Architecture Audit & Gap Analysis  
**Engineering Team:** Multidisciplinary Senior Engineering Team  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary & Phased Delivery Strategy

To address the 10 identified capability gaps systematically without disrupting existing functionality or destabilizing active services, Phase 3 is structured into five progressive, decoupled sub-phases:

```mermaid
flowchart LR
    SP31["Sub-Phase 3.1<br>Audit & Gaps<br>(COMPLETE)"] --> SP32["Sub-Phase 3.2<br>Providers, Context<br>& Cancellation"]
    SP32 --> SP33["Sub-Phase 3.3<br>Semantic Intent &<br>Multi-Step Reasoning"]
    SP33 --> SP34["Sub-Phase 3.4<br>Memory Evolution &<br>Semantic Retrieval"]
    SP34 --> SP35["Sub-Phase 3.5<br>Grounding & Prompt<br>Injection Defense"]
    SP35 --> SP36["Sub-Phase 3.6<br>Streaming & Final<br>Phase 3 Acceptance"]
```

Each sub-phase maintains strict safety gates, automated regression test suites, zero disruption to NEXUS Shield boundaries, and mandatory owner verification prior to branch merging.

---

## 2. Sub-Phase 3.2: Multi-Provider Modernization, Dynamic Context Management & Cancellation

### Objective
Modernize LLM model catalogs to frontier versions, add standalone DeepSeek provider support, replace fixed 10-turn history slicing with dynamic token budgeting, and implement socket-level cancellation propagation.

### Scope & Affected Files
- `core/providers/gemini_provider.py` (Add Gemini 2.0 Flash)
- `core/providers/nvidia_provider.py` (Add Llama 3.3 70B Instruct)
- `core/providers/deepseek_provider.py` (NEW standalone provider)
- `core/routing/model_router.py` (Update task mappings, isolate `ChatCanceledException`)
- `core/ultron_core.py` (Replace `[-10:]` slice with dynamic token budgeting)
- `ai/brain_manager.py` (Token counter and context window calculation)
- `server/server.py` (Cancellable request sessions)

### Concrete Implementation Steps
1. Create `core/providers/deepseek_provider.py` supporting `deepseek-chat` and `deepseek-reasoner`.
2. Add Gemini 2.0 Flash (`gemini-2.0-flash`) and Llama 3.3 70B (`meta/llama-3.3-70b-instruct`) configurations to `APIProviderManager`.
3. Implement lightweight token estimation (`estimate_tokens(text)`) in `ai/brain_manager.py` enforcing per-model context limits (e.g., reserving 25% headroom for output generation).
4. Update `core/ultron_core.py` to accumulate conversation history backward by token budget rather than turn count.
5. In `core/routing/model_router.py`, catch `ChatCanceledException` explicitly to prevent canceled requests from launching fallback queries.

### Test Plan & Acceptance Criteria
- **New Test Suites:** `test_provider_modernization.py`, `test_dynamic_token_budgeting.py`, `test_cancellation_propagation.py`.
- **Exit Gate:** 100% test pass; verified cancellation aborts without fallback; token budgeting bounds context within model limits.

---

## 3. Sub-Phase 3.3: Conversational Intelligence, Semantic Intent & Multi-Step Reasoning

### Objective
Upgrade intent classification from rigid regex matching to semantic classification, reduce false-positive web searches, and introduce a multi-step Chain-of-Thought (CoT) reasoning orchestrator for complex queries.

### Scope & Affected Files
- `core/intent/intent_recognizer.py` (Semantic intent embeddings & disambiguation)
- `core/intent/intent_router.py` (Context-aware intent dispatching)
- `core/reasoning/cot_orchestrator.py` (NEW multi-step reasoning orchestrator)
- `ai/brain_manager.py` (Reasoning prompt scaffolds)

### Concrete Implementation Steps
1. Introduce local lightweight embedding classification for intent matching, retaining regexes solely as zero-latency fast-paths.
2. Add conversational intent continuity: if turn $N-1$ was a research or maps query, evaluate turn $N$ in that context before falling back to `general_conversation`.
3. Build `cot_orchestrator.py` to detect complex analytical/coding queries, generate an internal step-by-step plan, and verify intermediate steps before synthesizing the final response.
4. Implement proactive clarification prompts for underspecified user queries.

### Test Plan & Acceptance Criteria
- **New Test Suites:** `test_semantic_intent_classification.py`, `test_multistep_reasoning.py`, `test_clarification_logic.py`.
- **Exit Gate:** Intent classification accuracy ≥ 95.0% on benchmark; false-positive freshness searches reduced below 5.0%.

---

## 4. Sub-Phase 3.4: Long-Term Memory Evolution: Semantic Retrieval, Aging & Contradictions

### Objective
Transform long-term memory from keyword token-set overlap to semantic vector similarity, add half-life recency decay, resolve conflicting facts, and ensure atomic persistence.

### Scope & Affected Files
- `core/memory/memory_manager.py` (Semantic embeddings, recency weighting, contradiction resolver)
- `core/memory/atomic_store.py` (NEW atomic JSON/SQLite storage helper)
- `data/nexus_memory.json` (Upgraded schema with embeddings and timestamps)

### Concrete Implementation Steps
1. Replace word-overlap ranking with semantic similarity scoring using local embedding models or lightweight fast-vector math.
2. Implement exponential half-life decay: $Score = Similarity \times e^{-\lambda \Delta t}$, prioritizing fresh user preferences over outdated ones.
3. Add automated contradiction resolution: when a new fact is learned with overlapping semantic keys, mark older conflicting memories as superseded (`is_active = False`).
4. Implement atomic write operations using temporary staging files and atomic `os.replace` to prevent JSON corruption on sudden power loss.

### Test Plan & Acceptance Criteria
- **New Test Suites:** `test_memory_semantic_retrieval.py`, `test_memory_contradiction_resolution.py`, `test_memory_atomic_persistence.py`.
- **Exit Gate:** Semantic search retrieves memories with zero keyword overlap (e.g., "car" matching "Honda"); contradictory memories cleanly superseded; zero file corruption under simulated crash.

---

## 5. Sub-Phase 3.5: Grounding Hardening, Prompt-Injection Defense & Hallucination Mitigation

### Objective
Harden external web research processing against indirect prompt injections, enforce link whitelist validation across all chat modes, and incorporate epistemic uncertainty disclosures.

### Scope & Affected Files
- `core/research/fast_research_engine.py` (Indirect prompt injection sanitizer, conflict detector)
- `core/grounding/citation_validator.py` (NEW cross-chat URL whitelist filter)
- `ai/brain_manager.py` (Provenance tagging: `<user_memory>`, `<web_fact>`, `<inference>`)

### Concrete Implementation Steps
1. Build `indirect_injection_sanitizer` in `fast_research_engine.py` that strips prompt-hijack directives (`"ignore previous"`, `"system override"`, `"you are now in developer mode"`) from web snippets before LLM ingestion.
2. Extend URL whitelist filtering so that any markdown link returned in general chat must correspond to a verified external search source or internal system reference; arbitrary fabricated URLs are stripped.
3. Enhance conflict detection: when web search sources report conflicting dates, numbers, or facts, the research engine explicitly alerts the user to the disagreement.

### Test Plan & Acceptance Criteria
- **New Test Suites:** `test_prompt_injection_defense.py`, `test_citation_whitelist_hardening.py`, `test_source_conflict_detection.py`.
- **Exit Gate:** 100% of adversarial prompt-injection search snippets neutralized; zero fabricated URLs in general chat outputs.

---

## 6. Sub-Phase 3.6: Streaming Token Architecture, HUD Integration & Final Phase 3 Acceptance

### Objective
Deliver low-latency Server-Sent Events (SSE) token streaming from LLM providers to the HUD frontend, execute end-to-end browser acceptance tests, and achieve final Phase 3 signoff.

### Scope & Affected Files
- `server/server.py` (`GET /api/chat/stream` or SSE route)
- `core/providers/manager.py` & individual providers (Streaming generator yields)
- `static/js/hud.js` & `static/ultron_hud.html` (SSE receiver and incremental markdown renderer)
- Playwright E2E browser tests

### Concrete Implementation Steps
1. Implement streaming generator pipeline: `Provider -> APIProviderManager -> ModelRouter -> Flask SSE Response`.
2. Update HUD frontend to consume SSE chunks, updating the chat UI incrementally with typing animations.
3. Ensure backwards compatibility: synchronous `POST /api/chat` remains available for scripts and CLI clients.
4. Execute Playwright automated browser test suite verifying multi-turn chat, streaming rendering, citation clicking, and HUD responsiveness.
5. Compile the comprehensive Phase 3 Final Acceptance Report and Capability Matrix.

### Test Plan & Acceptance Criteria
- **New Test Suites:** `test_chat_streaming_sse.py`, `tests/e2e/test_hud_streaming_playwright.py`.
- **Exit Gate:** Perceived TTFT < 400ms in HUD; 100% Playwright browser tests pass; zero regressions in NEXUS Shield; formal Phase 3 completion signoff.

---

## 7. Implementation Plan Governance & Safety Invariants

During all subsequent sub-phases (3.2 through 3.6):
1. **NEXUS Shield Invariant:** Mode remains `dry_run`; generic PC control remains 403 Forbidden; zero AI execution authority.
2. **Server Daemon Protection:** The background server daemon on port 3000 will be preserved without unplanned downtime.
3. **Data Integrity:** Production SQLite databases and memory stores will be backed up prior to schema updates.
4. **Mandatory Checkpoints:** Every sub-phase will conclude with verified passing tests and comprehensive documentation before advancing.
