# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.4
## ACTIVE MEMORY ARCHITECTURE & LIFECYCLE MAP

**Document ID:** `audit_reports/phase_3/subphase_3_4/ACTIVE_MEMORY_ARCHITECTURE.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.4: Long-Term Memory & Semantic Retrieval Hardening  
**Date:** October 27, 2026  
**Status:** COMPLETE & VERIFIED  

---

### 1. Architectural Overview

The NEXUS AI Brain persistent memory architecture bridges multi-turn conversational dialogue with long-term personalization. The complete end-to-end lifecycle operates through six coordinated stages:

```mermaid
flowchart TD
    UserMsg["Incoming User Turn"] --> Resolver["ContextualResolver<br>(Disambiguate Referents & Shift Detection)"]
    Resolver --> Extraction{"Explicit or Turn Memory?"}
    
    Extraction -->|Explicit Memory Intent| IntentRouter["IntentRouter -> DeviceRouter<br>('remember that ...', 'recall', 'forget')"]
    IntentRouter --> Storage["MemoryManager.store_memory()<br>(Sensitive Data Filter, Session Scoped)"]
    
    Extraction -->|Conversational Turn| Retrieval["SemanticMemoryRetriever.rank_and_filter()<br>(Concept Clusters, Stopword Filter, Recency, Deduplication)"]
    Storage --> DiskStore[("data/nexus_memory.json<br>(Atomic .tmp + os.replace)")]
    DiskStore --> Retrieval
    
    Retrieval --> Contradiction["ContradictionDetector<br>(Slot Detection, Conflict Flagging, Instruction Override)"]
    Contradiction --> Budgeting["ContextBudgetManager.assemble_context()<br>(Bounded Top-K, Token-Budget Trimmed)"]
    Budgeting --> Injection["DataBoundary.wrap_memory_record()<br>(<untrusted_user_memory>)"]
    Injection --> ModelRouter["ModelRouter.execute_with_fallback()<br>(LLM Generation with Fallback & Circuit Breaker)"]
```

---

### 2. Module Mapping & Responsibility Matrix

| Subsystem / Module | File Path | Core Role |
| :--- | :--- | :--- |
| **`MemoryManager`** | `core/memory/memory_manager.py` | Central thread-safe controller for storage, session scoping, atomic persistence, and sensitive data filtering. |
| **`SemanticMemoryRetriever`** | `core/memory/semantic_retriever.py` | Hybrid concept taxonomy, normalized BM25 lexical scoring, recency decay, near-duplicate suppression, and threshold filtering. |
| **`ContradictionDetector`** | `core/memory/contradiction_detector.py` | Semantic slot identification, pairwise contradiction detection, and current-turn instruction precedence arbitration. |
| **`ContextBudgetManager`** | `core/context/context_budget_manager.py` | Dynamic token budgeting; ensures injected memories never overflow model context or output reserves. |
| **`DataBoundary`** | `core/security/data_boundary.py` | Neutralizes prompt injection strings and encloses memories within untrusted XML boundaries. |
| **`BrainManager`** | `ai/brain_manager.py` | Formats context with referents from `ContextualResolver` and coordinates generation. |
