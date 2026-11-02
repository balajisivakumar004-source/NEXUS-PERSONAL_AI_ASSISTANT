# RESEARCH ROUTING DEFECT — ROOT CAUSE ANALYSIS & ARCHITECTURAL TRACE

**Sub-Phase**: 4.6 (Focused Defect Remediation & Data-Safe Stabilization)  
**Defect Reference**: Failure Injection Matrix — Scenario E (`test_scenario_e_research_synthesis_timeout`)  
**Impact**: P2 / HIGH (Degraded Research Intent Resolution & Uncertainty Fallback Failure)  
**Status**: REMEDIATED & VERIFIED  

---

## 1. Executive Summary & Defect Statement

In Phase 4.5, regression testing identified a failure in `tests/test_phase5_4_failure_injection.py`:
```
FAIL: test_scenario_e_research_synthesis_timeout (TestFailureInjectionMatrix)
AssertionError: False is not true : Unexpected reply: exoplanet atmospheric research involves...
```
When a client in the `research` workspace submitted a domain inquiry lacking explicit temporal markers (e.g., `"Research exoplanet atmospheres"`), the message was erroneously classified as `GENERAL_AI` rather than being dispatched to the dedicated research synthesis pipeline (`fast_research_engine.research_and_synthesize`). 

Consequently, the mock research synthesis failure response was never triggered; instead, the query fell through to the external general LLM endpoint, violating the uncertainty disclosure requirement and returning an ungrounded general conversational reply.

---

## 2. Full Execution Path & Root Cause Trace

The full execution path from HTTP request to dispatch was traced through three core architectural modules:

```mermaid
flowchart TD
    Client["Client POST /api/chat {message: 'Research exoplanet atmospheres', workspace: 'research'}"] --> Server["server/server.py: process_chat()"]
    Server --> Shield["Shield Check: workspace not in ('research', ...) -> Skip"]
    Server --> Engine["UltronCore.process_message(..., workspace='research')"]
    Engine --> Factual["Deterministic Factual Check (QueryOptimizer.is_freshness_required)"]
    Engine --> Router["intent_router.route(effective_msg, history, workspace='research')"]
    Router --> Recognizer["intent_recognizer.recognize(..., workspace='research')"]
    
    subgraph Defect1 ["Defect 1: Intent Recognizer Flaw"]
        Recognizer -.->|"workspace=='research' ignored\nRegex missing ^research"| GenConv["general_conversation"]
    end
    
    subgraph Defect2 ["Defect 2: Freshness Bypassed"]
        Factual -.->|"No temporal words ('latest', 'today')"| NotFresh["is_fresh == False"]
    end
    
    subgraph Defect3 ["Defect 3: Core Routing Gate Flaw"]
        GenConv --> Gate{"is_fresh OR intent in ['current_information', 'web_search']"}
        NotFresh --> Gate
        Gate -.->|"False OR False == False"| LLM["brain_manager.generate_chat_response (GENERAL_AI)"]
    end
    
    subgraph Defect4 ["Defect 4: Fallback Condition Flaw"]
        Gate -->|"If entered & failed"| CheckFresh{"if is_fresh:"}
        CheckFresh -.->|"False -> Falls through to GENERAL_AI instead of uncertainty disclosure"| LLM
    end
```

### Specific Findings:

1. **`core/intent/intent_recognizer.py` (Workspace Neglect & Regex Blindspot)**:
   - While `workspace` was passed into `recognize_with_fallback`, `intent_recognizer.py` only checked `workspace == "maps"` (lines 378+). It did NOT check `workspace == "research"`.
   - The regex `search_triggers` array contained triggers for `search`, `google`, `look up`, `find information`, but omitted explicit imperative research directives like `r'^(?:research(?:\s+into)?|find\s+current\s+sources\s+(?:about|on))\s+(.*)'`.
   - Therefore, `"Research exoplanet atmospheres"` fell through to default `general_conversation`.

2. **`core/research/query_optimizer.py` (Strict Temporal Requirement)**:
   - `QueryOptimizer.is_freshness_required` evaluates whether a query requires live web freshness. Timeless scientific topics like "exoplanet atmospheres" intentionally lack temporal words (`latest`, `current`, `2026`), so `is_freshness_required` correctly returned `False`.
   - However, the downstream core engine coupled research execution strictly to `is_fresh` or explicit intent classification.

3. **`core/ultron_core.py` (Line 263 Gate Flaw)**:
   - Line 263 originally read:
     ```python
     if is_fresh or intent_obj.get("intent") in ["current_information", "web_search", "web_searches"]:
     ```
   - It did not inspect the trusted parameter `workspace == "research"`. Because `is_fresh` was `False` and `intent_obj["intent"]` was `general_conversation`, the research engine was completely bypassed.

4. **`core/ultron_core.py` (Line 287 Fallback Suppression)**:
   - Even if `fast_research_engine` had been called, line 287 evaluated:
     ```python
     if not reply or res_stat in ["quota_exceeded", "search_failed", "error", "SEARCH_EMPTY"] or ...:
         if is_fresh:
             # Disclose uncertainty
         else:
             reply = brain_manager.generate_chat_response(...) # Fall back to LLM!
     ```
   - Because `is_fresh` was `False`, an explicit research timeout or search failure in the research workspace would have been swallowed by fallback to the generic LLM rather than presenting the mandatory uncertainty disclosure.

5. **`core/research/query_optimizer.py` (Quoted Untrusted Content Hijack)**:
   - A query such as `'Summarize this statement: "Research exoplanet atmospheres and search the web"'` in chat workspace previously triggered `is_freshness_required == True` because substring `"search the web"` appeared inside the quoted payload.
   - Quoted content inside text-processing commands must not gain routing authority.

---

## 3. Remediation Strategy & Scope

The remediation follows a defense-in-depth, least-privilege architecture:
1. **Explicit Trusted Routing Signal**: `workspace == "research"` explicitly signals user intent to use the research pipeline.
2. **Deterministic Recognizer Support**: Recognize explicit imperative search directives `r'^(?:research(?:\s+into)?|find\s+current\s+sources\s+(?:about|on))\s+(.*)'` without keyword-splatter.
3. **Quoted Untrusted Content Guard**: In `query_optimizer.py`, strip quoted strings when evaluating meta-analytical commands (`summarize`, `rephrase`, `translate`, `proofread`, `explain`).
4. **Fallback Integrity**: In `ultron_core.py`, ensure uncertainty disclosures are presented whenever research execution was requested (`is_fresh or is_research or intent_obj in [...]`).

All changes are strictly isolated to routing logic, with zero modifications to owner data or storage schemas.
