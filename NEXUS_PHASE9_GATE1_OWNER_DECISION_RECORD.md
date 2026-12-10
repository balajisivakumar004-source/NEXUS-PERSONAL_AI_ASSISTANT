# NEXUS — PHASE 9 GATE 1
# OWNER DECISION RECORD & FROZEN IMPLEMENTATION SCOPE

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Status:** `OWNER DECISIONS RECORDED — IMPLEMENTATION SCOPE FROZEN` *(No Implementation or Test Execution Authorized)*

---

## 1. Confirmed Owner Decisions (`OD-1` through `OD-6`)

| ID | Decision Topic | Recorded Owner Decision | Scope / Constraints |
|---|---|---|---|
| **OD-1** | Advertised Identity Variable | **APPROVED** | `NEXUS_TLS_ADVERTISED_HOST` is the sole canonical advertised-identity variable (comma-separated DNS names and IPv4/IPv6 addresses). |
| **OD-2** | Phase 8 Scope B (`server/phone_companion.html`) | **DEFERRED / EXCLUDED** | Remains deferred under Phase 8 Scope B. |
| **OD-3** | Startup Validator, Banner & CORS | **APPROVED (Validator & Banner) / PENDING (CORS)** | (1) `core/utils/startup_validator.py` approved for future implementation with the three-stage architecture (advisory TCP occupancy, verified-HTTPS existing-instance ID, optional post-bind readiness), preserving TOCTOU authority and internal exception handling. (2) `server/server.py` startup-banner remediation approved. (3) `server/server.py` `ALLOWED_ORIGINS` CORS changes remain **PENDING** independent verification of actual frontend origins. (4) `core/auth/csrf_validator.py` and `core/diagnostics/api_checker.py` remain **EXCLUDED**. |
| **OD-4** | Non-Companion Local HTTP Backends | **EXCLUDED** | Ollama and SearXNG local HTTP integrations remain excluded. |
| **OD-5** | Cheroot & Tier 5 Production Verification | **DEFERRED / UNAUTHORIZED** | Cheroot installation and Tier 5 production runtime verification remain deferred and unauthorized. |
| **OD-6** | Application-Layer Test-Mode Path Containment | **APPROVED (Narrowly Scoped)** | `core/auth/companion_token.py` approved for future implementation strictly under `NEXUS_TEST_MODE=1`: resolve paths via `Path.resolve()`, enforce containment inside the explicitly configured temporary test root, reject `..` traversal and symlink escapes, fail closed when the test root is missing/invalid/inconsistent, preserve valid temporary test paths, leave production-mode path resolution untouched, never read canonical production datastores, and preserve missing-test-path `RuntimeError`. |

---

## 2. Exact Future Implementation File-Scope Matrix

### Approved for Future Implementation Authorization
1. `core/config/tls_config.py`
2. `tests/test_phase9_gate1_tls_and_tokens.py`
3. `server/server.py` — startup banner only (`ALLOWED_ORIGINS` CORS changes excluded pending independent frontend-origin verification)
4. `core/utils/startup_validator.py`
5. `core/auth/companion_token.py` — `NEXUS_TEST_MODE=1` path containment only

### Verification-Only
- `server/pc_bridge.py`
- `scripts/provision_local_tls.py`
- `server/blueprints/sync.py`

### Excluded
- `core/auth/csrf_validator.py`
- `core/diagnostics/api_checker.py`
- `server/phone_companion.html`
- `tests/datastore_guard.py`
- `requirements.txt` and Cheroot installation

---

## 3. Remaining Technical Limitations
- `server/server.py` `ALLOWED_ORIGINS` CORS changes remain pending independent verification of actual frontend origins (**OD-3**).
- Cheroot installation and Tier 5 production WSGI runtime verification remain deferred and unauthorized (**OD-5**).
- Preflight TCP port occupancy check remains advisory due to inherent OS-level TOCTOU; actual Werkzeug/Cheroot listener binding remains authoritative.

---

## 4. Authorization Boundary & Read-Only Compliance
- This document records owner decisions and freezes the proposed future implementation scope only.
- Read-only source inspection (reading source/documentation files and Git metadata without executing code or accessing `.env`/canonical `data/` datastores) is distinct from source modification. No source or test files were modified.
- **No implementation, test execution, application execution, dependency installation, Git mutation, Gate 1 acceptance, Gate 2 authorization, or release approval is granted or inferred.** Separate explicit owner authorization is required before any edits or tests begin.
