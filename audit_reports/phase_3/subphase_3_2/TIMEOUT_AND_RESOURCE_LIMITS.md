# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## TIMEOUT BUDGETS, RESOURCE CONTROL & THREAD SAFETY AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_2/TIMEOUT_AND_RESOURCE_LIMITS.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.2: Runtime Reliability & Cancellation Hardening  
**Engineering Team:** Reliability & Performance Engineer, Concurrency and Cancellation Engineer  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

This report establishes the timeout deadlines, concurrency limits, and memory safety controls governing the NEXUS AI Brain runtime following Sub-Phase 3.2.

---

## 2. Hardened Timeout Budgets & Deadline Hierarchy

NEXUS enforces a multi-tiered timeout hierarchy to guarantee that slow third-party providers cannot block Flask server workers indefinitely:

```
[Global Request Deadline: NEXUS_CHAT_TIMEOUT = 20.0s]
├── Flask WSGI Request Thread Watchdog:  20.0s (hard join limit)
├── ModelRouter Fallback Loop Deadline:  20.0s (start_time + 20.0s)
│   ├── Provider 1 Connect Timeout:       10.0s
│   ├── Provider 1 Read Timeout:          15.0s (bounded by remaining budget)
│   ├── Provider 2 Connect Timeout:       5.0s
│   └── Provider 2 Read Timeout:          10.0s (bounded by remaining budget)
└── Search Provider Parallel Timeout:    6.0s (per provider future)
```

### Remaining Time Calculation
Before invoking any candidate provider, `ModelRouter` calculates:
```python
remaining_time = deadline - time.time()
if remaining_time <= 0.2:
    logger.warn("ROUTER", f"Request {req_id} deadline expired. Halting provider loop.")
    break
```
If only 0.2s remains, the loop terminates immediately and returns the offline friendly apology, rather than launching an HTTP request that is guaranteed to fail or exceed the user's wait tolerance.

---

## 3. Resource Control & Bounded Registries

### 3.1 Cancellation Registry Pruning (`CancellationRegistry`)
- **Max Entries:** 5,000 entries.
- **TTL Window:** 300 seconds (5 minutes).
- **Pruning Strategy:** Rather than clearing all entries when full, `_cleanup_expired_locked()` evicts entries older than 300 seconds. If still full, it drops the oldest entries in chronological order.
- **Finding:** Memory growth is strictly $O(1)$ bounded.

### 3.2 Session Lock Registry (`SessionLockManager`)
- Stores threading locks keyed by `session_id`.
- Reused across requests for the same session.

---

## 4. Timeout & Resource Limits Verdict

Timeout enforcement and resource management are **VERIFIED AND BOUNDED**. Memory leaks, unbound worker execution, and cascading timeout delays have been eliminated.
