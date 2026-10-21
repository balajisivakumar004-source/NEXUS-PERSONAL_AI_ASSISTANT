# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.4
## AUDIT REPORT 2: FIRST-RUN SETUP & BOOTSTRAP LIFECYCLE REPORT

**Document ID:** NEXUS-SEC-P1-SP14-002  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.4 — Secure Authentication, Authorization & Session Management  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Executive Summary

In unconfigured environments, standard software often resorts to hardcoded default credentials (e.g. `admin / admin`), shipping default master keys in source files, or failing open until configured. 

In NEXUS Sub-Phase 1.4, an explicit, secure, single-use bootstrap mechanism was engineered in [core/auth/credential_store.py](file:///c:/Users/balaj/Downloads/NEXUS_project/core/auth/credential_store.py):
1. **Dynamic Generation:** When no owner credentials exist (`user_credentials.json` missing), a 32-byte cryptographically secure random token is generated and written to `data/auth/bootstrap_token`.
2. **Access Lockdown:** Until enrollment is completed, all sensitive `/api/*` endpoints fail closed (HTTP 401 Unauthorized with `setup_required: True`).
3. **Single-Use Enrollment:** The bootstrap endpoint `POST /api/auth/setup` validates the token using `constant_time_compare`.
4. **Immediate Destruction:** Upon successful creation of the owner account, the bootstrap token file is permanently deleted from disk.
5. **Secondary Setup Lockout:** Any subsequent invocation of `POST /api/auth/setup` returns HTTP 403 Forbidden ("Setup already completed").

---

### 2. Enrollment Lifecycle State Machine

| State | Accessible Endpoints | Inaccessible Endpoints | Transition Trigger |
| :--- | :--- | :--- | :--- |
| **`UNCONFIGURED`** | `/`, `/api/health`, `/api/auth/status`, `POST /api/auth/setup` | All `/api/chat`, `/api/shield/*`, `/api/pc/*`, `/api/vault/*` | Valid submission to `POST /api/auth/setup` with matching bootstrap token |
| **`CONFIGURED`** | All public routes + Authenticated routes (with valid session) | Secondary enrollment (`POST /api/auth/setup` returns 403) | Reversible only via manual CLI administrator reset |

---

### 3. Password Policy & Complexity Validation

The setup routine enforces minimum complexity requirements before accepting credentials:
- **Username:** Sanitized, non-empty, minimum 3 characters.
- **Password:** Minimum 8 characters in length.
- **Key Derivation:** Immediately processed through PBKDF2-HMAC-SHA256 (600,000 iterations); plaintext password is never retained in memory or written to disk.

---

### 4. Recovery & Re-Enrollment Protocol

If an operator forgets their master passkey in a local-first deployment, the documented manual recovery procedure is:
```bash
# 1. Terminate running NEXUS daemon
Stop-Process -Name python -Force

# 2. Remove credentials file to re-enter bootstrap state
Remove-Item -Path data/auth/user_credentials.json -Force

# 3. Restart server; a new one-time bootstrap token will be generated
python server/server.py
```
This requires direct filesystem access on the Windows host, maintaining the principle that local filesystem ownership is the root of trust.
