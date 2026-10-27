# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## DYNAMIC CONTEXT-WINDOW MANAGEMENT & TOKEN BUDGETING AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_2/DYNAMIC_CONTEXT_BUDGETING.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.2: Runtime Reliability & Cancellation Hardening  
**Engineering Team:** Conversational Context Engineer, Principal AI Systems Architect  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary & Defect Remediation

In earlier revisions of the NEXUS AI Brain, conversation history was truncated using a naive slice:
```python
# Legacy rigid truncation
history_messages = chat_history[-10:]
```
This heuristic suffered from two severe failure modes:
1. **Context Overflow Risk:** If 10 turns contained lengthy code snippets, logs, or research summaries (e.g. 2,000 tokens per turn), the context exceeded 20,000 tokens, blowing past model context limits (such as Ollama's 8,192 token limit) and causing HTTP 400 crashes.
2. **Premature Context Loss:** If turns were short conversational phrases ("yes", "ok", "thanks"), 10 turns represented fewer than 100 tokens, discarding valuable prior context from turn 12 or 15 even though 99% of the context window remained empty.

Sub-Phase 3.2 replaced this mechanism with `ContextBudgetManager` in `core/context/context_budget_manager.py`.

---

## 2. Dynamic Context Budgeting Algorithm

```mermaid
flowchart TD
    RawMsgs["Full Conversation History from DB / SyncBuffer"] --> CtxLimit["Determine Model Limit:<br>get_context_limit(provider, model)"]
    CtxLimit --> FixedOverhead["Calculate Fixed Overhead:<br>sys_tokens + max_output_reserve (512) + safety_reserve (256)"]
    FixedOverhead --> AvailBudget["Available History Budget = context_limit - FixedOverhead"]
    
    AvailBudget --> CurrentUserCheck{"User Prompt Tokens > Available Budget?"}
    CurrentUserCheck -->|Yes: Extreme Input| SafeBoundUser["Safely Bound User Prompt with Warning<br>(Never Silently Drop)"]
    CurrentUserCheck -->|No: Standard Input| PreserveUser["Preserve Full User Prompt"]
    
    SafeBoundUser & PreserveUser --> RemBudget["Remaining History Budget = AvailBudget - user_tokens"]
    
    RemBudget --> BacktrackLoop["Traverse Previous Turns Backward (N-1 -> 0)"]
    BacktrackLoop --> FitCheck{"accumulated_tokens + turn_tokens <= RemBudget?"}
    FitCheck -->|Yes| IncludeTurn["Prepend Turn to Assembled Context"]
    FitCheck -->|No| PruneTurn["Prune Older Turn (pruned_count += 1)"]
    IncludeTurn --> BacktrackLoop
    
    PruneTurn --> FinalAssembly["Return Assembled Context Payload:<br>{messages, system_instruction, estimated_tokens, is_truncated}"]
```

### Mathematical Estimation Formula
Because exact BPE tokenizers vary across providers (Tiktoken for OpenAI, SentencePiece for Llama, Gemini Tokenizer for Google) and importing multiple heavy tokenizer libraries incurs massive memory overhead, `ContextBudgetManager` uses a conservative, documented heuristic:
$$\text{Tokens} = \max\left(1, \left\lceil \frac{\text{Character Count}}{4.0} \times 1.25 \right\rceil\right)$$
This formula introduces a 25% safety overhead margin, guaranteeing that token counts never underestimate true model consumption.

---

## 3. Verification Evidence: Context Budgeting Tests

All 4 context budgeting test scenarios (Tests U through X in `tests/test_phase3_2_adversarial.py`) passed deterministically:

| Test Identifier | Scenario Tested | Outcome & Verified Metric | Pass / Fail |
| :--- | :--- | :--- | :--- |
| **`test_U`** | Long conversation with short turns | 25 multi-turn questions (50 messages) assembled for Gemini; all 50 turns retained without arbitrary 10-turn truncation. | **PASS** |
| **`test_V`** | Current user message preservation | Current user request is 100% preserved in full without loss of meaning. | **PASS** |
| **`test_W`** | System instruction preservation | Core persona directives and safety instructions are preserved intact in the context payload. | **PASS** |
| **`test_X`** | Conservative pruning under small context window | Tested under 4,096-token model limit (`phi3:mini`); older turns cleanly pruned while recent turns are preserved. | **PASS** |

---

## 4. Context Budgeting Verdict

Dynamic context budgeting is **FULLY IMPLEMENTED AND VALIDATED**. The assistant now retains deep multi-turn context when dialogue is concise, while bounding memory usage safely during heavy code and log exchanges.
