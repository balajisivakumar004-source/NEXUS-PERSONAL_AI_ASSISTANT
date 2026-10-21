# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.4
## AUDIT REPORT 5: CSRF, ORIGIN & HOST HEADER PROTECTION REPORT

**Document ID:** NEXUS-SEC-P1-SP14-005  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.4 — Secure Authentication, Authorization & Session Management  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Executive Summary

Web browsers automatically attach cookies on cross-site requests unless strict defenses are applied. A user visiting a malicious site while running NEXUS on `localhost:3000` could be subjected to Cross-Site Request Forgery (CSRF) or DNS Rebinding attacks that manipulate local AI memory, exfiltrate files, or reconfigure security policies.

In Sub-Phase 1.4, three complementary defensive layers were implemented in [core/auth/csrf_validator.py](file:///c:/Users/balaj/Downloads/NEXUS_project/core/auth/csrf_validator.py) and enforced in Flask's `before_request` pipeline:
1. **CSRF Token Validation (`X-CSRF-Token`):** Required for all state-changing cookie requests.
2. **Host Header Validation:** Defends against DNS Rebinding attacks by enforcing a strict Host header allowlist.
3. **Origin & Referer Header Inspection:** Enforces trusted origin matching for browser requests.

---

### 2. Multi-Layer Defense Architecture

```mermaid
flowchart LR
    Browser["Browser Request"] --> HValidation["Host Header Validator"]
    HValidation -- Invalid Host (e.g. attacker.com) --> HReject["400 Bad Request"]
    HValidation -- Valid Host (127.0.0.1 / localhost) --> OValidation["Origin / Referer Validator"]
    OValidation -- Untrusted Origin (e.g. evil.com) --> OReject["403 Forbidden (Origin Rejected)"]
    OValidation -- Trusted Origin --> CSRFValidation["CSRF Token Validator"]
    CSRFValidation -- Missing / Invalid X-CSRF-Token --> CReject["403 Forbidden (CSRF Failed)"]
    CSRFValidation -- Valid X-CSRF-Token --> Success["Proceed to Handler"]
```

---

### 3. Layer Breakdown

#### Layer 1: Host Header Defense (Anti-DNS Rebinding)
When an external DNS server resolves an attacker domain (e.g., `attacker.com`) to `127.0.0.1`, the browser issues requests containing `Host: attacker.com`. The `validate_host_header()` hook evaluates the host:
- **Allowed Hosts:** `localhost:3000`, `127.0.0.1:3000`, `localhost:5173`, `127.0.0.1:5173`, `localhost`, `127.0.0.1`
- **Result:** External or forged host headers are rejected with HTTP 400 Bad Request before session lookup occurs.

#### Layer 2: Origin & Referer Inspection
For mutating browser requests (`POST`, `PUT`, `DELETE`, `PATCH`), `validate_origin()` verifies that the `Origin` or `Referer` matches the trusted origin whitelist:
- Requests originating from `https://evil-attacker.com` fail with HTTP 403 Forbidden.

#### Layer 3: Synchronizer Token Pattern (CSRF Token)
- Every active session is bound to an unpredictable 256-bit entropy token generated via `secrets.token_urlsafe(32)`.
- Client applications must echo this token in the `X-CSRF-Token` request header.
- Verification is performed using `hmac.compare_digest` to prevent timing attacks.
- Non-browser API clients using `Authorization: Bearer <token>` are exempt, as browsers cannot inject custom authorization headers cross-origin.
