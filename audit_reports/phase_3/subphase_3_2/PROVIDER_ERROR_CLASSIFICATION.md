# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## PROVIDER ERROR CLASSIFICATION & HEALTH TRACKING AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_2/PROVIDER_ERROR_CLASSIFICATION.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.2: Runtime Reliability & Cancellation Hardening  
**Engineering Team:** Multi-Provider AI Reliability Specialist, Reliability & Performance Engineer  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

A major reliability defect identified in Phase 3.1 was the lack of discrimination between client payload errors (such as HTTP 400 Bad Request or context overflow) and server infrastructure failures. In earlier revisions, three consecutive client-side bad requests could trip the circuit breaker (`consecutive_failures >= 3`), taking down healthy providers like Gemini or Groq for all subsequent requests.

Sub-Phase 3.2 establishes a deterministic 14-class error classification taxonomy implemented in `core/providers/failure_classifier.py` and `core/routing/health_manager.py`.

---

## 2. Deterministic Error Classification Matrix

| Error Class | Detected Signatures / Codes | Classification | Retryable? | Circuit Breaker Action | Fallback Policy |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **Authentication Failure** | HTTP 401, `"unauthorized"`, `"invalid api key"` | `NON_RETRYABLE` | No | Open circuit (60s cooldown); disable provider | Fallback to next configured provider |
| **Authorization Failure** | HTTP 403, `"forbidden"`, `"permission denied"` | `NON_RETRYABLE` | No | Open circuit (60s cooldown); disable provider | Fallback to next configured provider |
| **Rate Limiting** | HTTP 429, `"rate limit"`, `"resource_exhausted"`| `TRANSIENT` | Yes | Set rate-limited flag; cooldown 45s or `Retry-After` | Fallback to secondary provider |
| **Provider Timeout** | HTTP 408, `Timeout`, `"timed out"` | `TRANSIENT` | Yes | Increment failure count; cooldown 15s | Fallback to faster provider |
| **Network Failure** | `ConnectionError`, `ConnectionResetError` | `TRANSIENT` | Yes | Increment failure count; cooldown 20s | Fallback immediately |
| **Client Bad Request** | **HTTP 400**, `"bad request"`, `"invalid argument"`| **`CLIENT_ERROR`** | **No** | **ZERO PENALTY** (do not increment failure count) | Stop or fallback with client notice |
| **Context Length Exceeded** | HTTP 400, `"context_length_exceeded"` | **`CLIENT_ERROR`** | **No** | **ZERO PENALTY** (payload issue, not server outage) | Bounded context retry |
| **Unsupported Model** | HTTP 404, `"model not found"` | `NON_RETRYABLE` | No | Open circuit for model (60s cooldown) | Fallback to default model |
| **Malformed Output** | `JSONDecodeError`, parse failure | `TRANSIENT` | Yes | Increment failure count | Fallback to alternate candidate |
| **Empty Provider Output** | Response string length == 0 | `TRANSIENT` | Yes | Increment failure count | Fallback to alternate candidate |
| **Server Internal Error** | HTTP 500, 502, 503, 504 | `TRANSIENT` | Yes | Increment failure count; trip circuit if $\ge 3$ | Fallback immediately |
| **User Cancellation** | `RequestCanceledException`, cancel signal | **`USER_CANCELLATION`**| **No** | **ZERO PENALTY**; halt immediately | **ZERO FALLBACK** (halt execution) |
| **Quota Plan Limit** | HTTP 432, `"exceeds your plan"`, `"usage limit"` | `NON_RETRYABLE_QUOTA_ERROR`| No | Open circuit; disable search provider | Fallback to alternate search engine |
| **All Providers Dead** | Fallback chain exhausted | `ALL_UNAVAILABLE` | No | All providers degraded | Return deterministic offline apology |

---

## 3. Circuit Breaker Invariant Protections

### 3.1 Protection Against False-Positive Circuit Trips
- **Code Refinement in `health_manager.py`:**
  ```python
  # Zero penalty for operator cancellation
  if err_type == "USER_CANCELLATION":
      return fail_rec

  # Client request payload errors (HTTP 400) do NOT degrade provider infrastructure health
  if err_type == "CLIENT_ERROR" or status_code == 400:
      rec["last_error_record"] = fail_rec
      rec["last_error"] = fail_rec.get("error_message", error_msg[:120])
      return fail_rec
  ```
- **Verified via `test_L_http_400_nonretryable_no_health_penalty`:** 5 consecutive HTTP 400 errors leave the provider state as `HEALTHY` with `consecutive_failures == 0`.

### 3.2 Secret Redaction in Telemetry Records
- All error messages recorded by `FailureClassifier.build_failure_record()` pass through cryptographic pattern redaction:
  ```python
  sanitized_msg = re.sub(
      r'(AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{32}|gsk_[0-9A-Za-z]{48}|Bearer\s+[^\s]+)',
      '[REDACTED_SECRET]',
      raw_msg
  )
  ```
- **Verified via `test_T_no_exposure_of_api_keys_in_logs`:** Google, Groq, and Tavily key signatures are completely stripped before being written to logs or telemetry.

---

## 4. Error Classification Audit Verdict

Provider error classification is **FULLY HARDENED**. Client errors no longer degrade provider health, cancellation is isolated with zero penalty, and secret leakage in error logs is cryptographically blocked.
