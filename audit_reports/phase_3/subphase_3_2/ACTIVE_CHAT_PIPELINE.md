# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## ACTIVE RUNTIME CHAT PIPELINE & EXECUTION TRACE

**Document ID:** `audit_reports/phase_3/subphase_3_2/ACTIVE_CHAT_PIPELINE.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.2: Runtime Reliability & Cancellation Hardening  
**Engineering Team:** Senior Python/Flask Backend Engineer, Principal AI Systems Architect, LLM Provider Integration Specialist  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

This document traces the active runtime execution path of user chat queries following the Sub-Phase 3.2 hardening. The pipeline now incorporates end-to-end request identification, concurrency serialization locks, cancellation propagation checks, dynamic token context budgeting, and bounded fallback loops.

---

## 2. Hardened End-to-End Chat Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as User / HUD UI
    participant Server as server.py (/api/chat)
    participant Registry as CancellationRegistry
    participant LockMgr as SessionLockManager
    participant Core as UltronCore
    participant CtxMgr as ContextBudgetManager
    participant Brain as BrainManager
    participant Router as ModelRouter
    participant Providers as APIProviderManager

    User->>Server: POST /api/chat {message, requestId, conversationId}
    Server->>Registry: register_request(requestId, conversationId)
    Server->>LockMgr: acquire session_lock(conversationId)
    Server->>Registry: is_canceled(requestId)?
    alt Pre-Canceled by Operator
        Server-->>User: 200 OK {status: "canceled", reply: "Operation halted..."}
    else Active Request
        Server->>Core: process_message(..., request_id=requestId)
        Core->>Registry: is_canceled(requestId)?
        alt Canceled
            Core-->>Server: {status: "canceled"}
        else Active
            Core->>CtxMgr: assemble_context(messages, provider, model)
            CtxMgr-->>Core: {budgeted_messages, system_instruction, tokens}
            Core->>Brain: generate_chat_response(budgeted_messages, request_id=requestId)
            Brain->>Router: execute_with_fallback(..., request_id=requestId)
            loop Candidate Providers (with Deadline Watchdog)
                Router->>Registry: is_canceled(requestId)?
                alt Canceled Before / Mid-Provider
                    Router-->>Brain: {status: "canceled"}
                else Active
                    Router->>Providers: prov.generate(...)
                    Providers-->>Router: reply text
                    alt Success
                        Router-->>Brain: {status: "success", reply: reply}
                    else Provider Error
                        Router->>Router: Record error & try next fallback candidate
                    end
                end
            end
            Brain-->>Core: reply string
            Core-->>Server: result {reply, status}
        end
        Server->>Registry: is_canceled(requestId)?
        alt If Canceled During Execution
            Server-->>User: 200 OK {status: "canceled", reply: "Operation halted..."}
            Note over Server: Discard output; DO NOT persist to SQLite or sync_manager
        else If Succeeded
            Server->>Server: sync_manager.append_message("assistant", reply)
            Server->>Server: save_to_postgres / SQLite
            Server-->>User: 200 OK {status: "success", reply: reply}
        end
    end
    Server->>LockMgr: release session_lock
    Server->>Registry: unregister_request(requestId)
```

---

## 3. Pipeline Module Roles & Interfaces

| Module / Component | Active Method | Input Arguments | Output / Action |
| :--- | :--- | :--- | :--- |
| `server/server.py` | `process_chat()` | `POST /api/chat` payload | Serializes turn with `session_lock_manager`, registers with `cancellation_registry`, evaluates pre/post cancellation. |
| `server/server.py` | `cancel_chat_request()` | `POST /api/chat/cancel` | Validates session ownership via `cancellation_registry.cancel_request()`; rejects cross-session cancellations (403). |
| `core/concurrency/cancellation_registry.py` | `CancellationRegistry` | `request_id`, `session_id` | Thread-safe, TTL-pruned in-flight request tracker preventing fallback leakage and late persistence. |
| `core/concurrency/cancellation_registry.py` | `SessionLockManager` | `session_id` | Per-session mutex ensuring sequential processing of rapid messages within the same user session. |
| `core/ultron_core.py` | `process_message()` | `request_id=req_id` | Restores session history using `ContextBudgetManager`, checks cancellation before/after brain invocation. |
| `core/context/context_budget_manager.py` | `assemble_context()` | `messages`, `system_instruction`, `provider` | Dynamically budgets history turns backward from current user prompt; bounds context within model capacity. |
| `ai/brain_manager.py` | `generate_chat_response()` | `request_id=req_id`, `messages` | Coordinates memory formatting, budgets context, passes `request_id` to model router, enforces 20s watchdog. |
| `core/routing/model_router.py` | `execute_with_fallback()` | `request_id=req_id` | Enforces deadline, evaluates cancellation before each candidate, suppresses late outputs, halts fallback loop on cancel. |

---

## 4. Pipeline Trace Verification

The active pipeline was verified through 30 automated adversarial tests (`tests/test_phase3_2_adversarial.py`) and 46 core regression tests (`tests/test_model_router_acceptance.py`, `tests/test_conversational_intelligence_and_context.py`, etc.). All tests passed with zero unhandled exceptions.
