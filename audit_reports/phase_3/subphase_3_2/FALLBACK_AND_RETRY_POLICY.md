# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## PROVIDER FALLBACK, TIMEOUT DEADLINE & RETRY POLICY AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_2/FALLBACK_AND_RETRY_POLICY.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.2: Runtime Reliability & Cancellation Hardening  
**Engineering Team:** Multi-Provider AI Reliability Specialist, Reliability & Performance Engineer  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

This report assesses the fallback routing policies in `core/routing/model_router.py`. In Sub-Phase 3.2, fallback execution was reinforced with strict end-to-end deadline budgets, elimination of false-positive reply keyword triggers, and circuit-breaker cooldown enforcement.

---

## 2. Hardened Fallback State Machine

```mermaid
stateDiagram-v2
    [*] --> CandidateSelection: Incoming Request
    CandidateSelection --> ProviderAttempt: Select Primary (e.g., Gemini)
    
    state ProviderAttempt {
        [*] --> CheckCanceled
        CheckCanceled --> CheckDeadline: is_canceled == False
        CheckDeadline --> InvokeProvider: remaining_time > 0.2s
        CheckDeadline --> DeadlineHalt: remaining_time <= 0.2s
        InvokeProvider --> ValidateReply
    }
    
    ValidateReply --> SuccessOutput: Reply Valid & No Error Prefix
    ValidateReply --> RecordFailure: Error Prefix Detected OR Exception
    
    RecordFailure --> CheckCanceledAfterFail
    CheckCanceledAfterFail --> FallbackCandidate: is_canceled == False & remaining_time > 0.2s
    CheckCanceledAfterFail --> CancelHalt: is_canceled == True
    
    FallbackCandidate --> ProviderAttempt: Next Candidate (NVIDIA / Groq / OpenRouter)
    FallbackCandidate --> OfflineApology: All Candidates Exhausted
    
    SuccessOutput --> [*]
    CancelHalt --> [*]: Return {status: "canceled"}
    DeadlineHalt --> OfflineApology
    OfflineApology --> [*]: Return Deterministic Apology
```

---

## 3. Key Policy Refinements Implemented

### 3.1 Total Request Timeout Budget & Deadline Enforcement
- **Watchdog Parameter:** `NEXUS_CHAT_TIMEOUT=20.0s`.
- **Implementation in `model_router.py`:**
  ```python
  deadline = start_time + float(os.environ.get("NEXUS_CHAT_TIMEOUT", "20.0"))
  ...
  remaining_time = deadline - time.time()
  if remaining_time <= 0.2:
      logger.warn("ROUTER", f"[ROUTER] Request {req_id} total time budget expired. Halting provider loop.")
      break
  ```
- **Verified via `test_O_timeout_deadline_enforcement`:** When budget expires during a provider attempt, subsequent fallback candidates are skipped, avoiding worker thread starvation.

### 3.2 Elimination of False-Positive Reply Error Triggers
- **Historical Defect:** Previous versions scanned user-facing response text for words like `"404"`, `"500"`, `"api error"`. If a user asked "What does HTTP 404 mean in web development?", the valid explanation was mistaken for a provider crash and failed over.
- **Sub-Phase 3.2 Fix:** The router now inspects structured provider error prefixes (e.g. `clean_reply_lower.startswith("google gemini api error:")`) or explicit error indicators, allowing educational answers about HTTP error codes to pass through cleanly without false failover.

### 3.3 Cooldown Enforcement & Circuit Recovery
- During a provider's cooldown period (15s to 60s), the provider is skipped in candidate selection with zero network latency.
- After cooldown expires, the circuit transitions from `OPEN` to `HALF_OPEN`, allowing a single probe request. If successful, state reverts to `CLOSED` (`HEALTHY`).
- **Verified via `test_P_circuit_breaker_recovery`**.

---

## 4. Fallback Policy Audit Verdict

The fallback and retry policy is **OPTIMAL AND BOUNDED**. Indefinite retry loops, false-positive failover triggers, and deadline overruns have been eliminated.
