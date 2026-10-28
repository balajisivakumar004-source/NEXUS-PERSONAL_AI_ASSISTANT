# NEXUS AI ASSISTANT — PHASE 5 | SUB-PHASE 5.2
## REPORT 4: LONG-CONTEXT STRESS TESTING & TOKEN BUDGET RESULTS

**Audit Date**: October 27, 2026  
**Auditor**: Performance and Stress Testing Engineer  
**Scope**: Sliding-Window History Pruning, Massive Payloads & Headroom Verification  
**Test Suite**: `tests/test_phase5_2_long_context_stress.py` (9 Tests, 100% Pass)  

---

### 1. Executive Summary & Stress Findings

The context assembly engine (`core/context/context_budget_manager.py`) was subjected to synthetic multi-turn stress ranging from 10 to 500 conversation turns, along with massive single-message payloads up to 50,400 characters.

```
LONG-CONTEXT STRESS METRICS:
├── Total Scenarios Tested:               9
├── Scenarios Passed:                    9 (100.0%)
├── Execution Duration:                  0.092 seconds
├── Maximum Synthetic History Evaluated: 500 Turns
├── Maximum Single Message Payload:      50,400 Chars (~12,600 Tokens)
├── Context Window Overflow Errors:      0 (Zero HTTP 400 Context Length Exceeded)
├── Last User Request Preservation:      100.0% (Invariant strictly held)
└── Production Data Corruption:          0 (Zero mutation of production stores)
```

---

### 2. Multi-Turn History Scaling Telemetry

| Turn Count | Provider / Model Profile | Model Limit | Total Est. Tokens | Turns Retained | Turns Pruned | Truncation Status |
| :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **10 Turns** | Ollama (`llama3:8b`) | 8,192 | ~620 | 10 (100%) | 0 (0%) | No truncation; full history included |
| **50 Turns** | Ollama (`llama3:8b`) | 8,192 | ~2,840 | 50 (100%) | 0 (0%) | No truncation; full history included |
| **100 Turns** | Ollama (`llama3:8b`) | 8,192 | ~7,980 | 48 (48%) | 52 (52%) | Graceful sliding-window pruning |
| **500 Turns** | Phi-3 (`phi3:mini`) | 4,096 | ~3,950 | ~65 (13%) | ~435 (87%) | Bounded window; zero memory explosion |

> [!IMPORTANT]
> **Data Omission vs. Silent Deletion**: Older historical turns omitted during context assembly are **NOT** deleted from conversation storage. All 500 turns remain durably persisted on disk in `conversations.json`. The omission occurs solely in ephemeral prompt assembly to respect model token limits.

---

### 3. Detailed Stress Scenarios

#### A. Massive Individual Message Payloads (Test 5)
- **11,000-character Chunk**: Evaluated within conversation; token estimator applied 1.25x safety margin (~3,430 tokens); safely assembled without overflow.
- **50,400-character Chunk**: Payload exceeds conservative model budget; `ContextBudgetManager` intercepted the chunk, applied safe boundary truncation with a visible warning (`[Warning: Input exceeded model context budget and was safely bounded.]`), and prevented crash.

#### B. Repetitive Spam & High-Frequency Loops (Test 6)
- Injected 20 turns of repetitive spam payloads (`SPAM_TOKEN` $\times$ 500).
- Assembly engine correctly bounded total tokens below context limits, preventing token starvation.

#### C. Token Competition: Research vs. Memory vs. History (Test 7)
- Evaluated simultaneous presence of:
  - 30 research snippets (`[GROUNDED EVIDENCE]`)
  - 20 long-term memory statements (`[LONG-TERM USER PREFERENCES]`)
  - 30 conversation history turns
- Results: The fixed overhead allocation prioritized system instructions, memory, and research evidence first, dynamically allocating the remaining budget to recent conversational turns.

#### D. Preservation of Final User Turn Invariant (Test 9)
- Evaluated under extreme token starvation (small 4,096-token model with 2,048 reserved generation headroom).
- **Invariant Confirmed**: Even when all prior history is pruned, the immediate user prompt is **never** dropped or truncated.
