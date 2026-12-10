# NEXUS — PHASE 9 GATE 1
# FINAL REMEDIATION SPECIFICATION — OWNER-APPROVAL AUDIT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Specification Audited:** `NEXUS_PHASE9_GATE1_FINAL_REMEDIATION_SPECIFICATION.md`

---

## 1. Verified Git Baseline
- **Initial & Final Branch:** `rc1-readiness-assessment` (matches expected)
- **Initial & Final HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d` (matches expected)
- **Working-Tree Delta:** Only `?? NEXUS_PHASE9_GATE1_FINAL_SPECIFICATION_OWNER_APPROVAL_AUDIT.md` was created; all pre-existing modified and untracked files (including `NEXUS_PHASE9_GATE1_FINAL_REMEDIATION_SPECIFICATION.md`) remain untouched.

---

## 2. Revised Specification Completeness Assessment
All five workstreams (A–E), the exact file-scope matrix, the owner-decision register (`OD-1`–`OD-5`), security invariants, acceptance criteria, deferred/excluded scope, and verification tiers in `NEXUS_PHASE9_GATE1_FINAL_REMEDIATION_SPECIFICATION.md` are internally consistent and traceable to inspected source locations, subject to two minor technical clarifications noted in Sections 3, 4, and 10 below.

---

## 3. Critical Audit A — Startup-Probe Architecture Verdict
**Verdict: NEEDS MINOR SPECIFICATION REVISION (Sound Architecture, Missing Two Edge-Case Details)**

- **Verified against `server/server.py:1644-1724` and `core/utils/startup_validator.py:32-66, 129-149`:**
  1. Separating TCP port-occupancy detection (`SO_REUSEADDR=0`), optional verified-HTTPS existing-instance identification (`build_https_opener()`), and post-bind readiness verification is technically sound and directly eliminates the false `PORT_OCCUPIED_OTHER` `sys.exit(1)` caused by sending plain `http://` to a running HTTPS NEXUS listener.
  2. Failed or inconclusive HTTPS identification (missing `NEXUS_TLS_CA_CERT`, untrusted cert, timeout, non-NEXUS process) safely returns `PORT_OCCUPIED_OTHER` without falling back to `http://` or `CERT_NONE`.
  3. Post-start readiness verification is properly separated to run only after the new listener binds, so preflight never probes a service that has not started yet.
- **Minor Gaps Identified:**
  1. **TOCTOU Race Not Explicitly Documented:** The specification does not explicitly note the time-of-check-to-time-of-use (TOCTOU) window between `test_sock.close()` in `is_port_available()` and Werkzeug/Cheroot binding `(host, port)`.
  2. **Exception Boundary at `server/server.py:1667`:** `execute_preflight_checks()` is wrapped in `try ... except Exception`, so `identify_running_nexus_https()` must catch `TlsConfigurationError` / `URLError` / `SSLError` internally and return `PORT_OCCUPIED_OTHER` rather than letting an exception propagate into `server.py:1667`.

---

## 4. Critical Audit B — Advertised-Identity & SAN Validation Verdict
**Verdict: PASS WITH ONE MINOR DETAIL**

- **Verified against `core/config/tls_config.py:22-57, 156-207`, `server/server.py:1691-1724`, `server/pc_bridge.py:621-630`, and `scripts/provision_local_tls.py:73-90, 156-200`:**
  - `NEXUS_TLS_ADVERTISED_HOST` is the sole canonical advertised-identity variable (no competing fallbacks).
  - Wildcard binds (`0.0.0.0`, `::`, `*`) fail closed if `NEXUS_TLS_ADVERTISED_HOST` is missing, empty, malformed, or SAN-mismatched; wildcard bind addresses are never treated as advertised client identities.
  - Comma-separated IPv4/IPv6 entries match `x509.IPAddress` SANs and DNS entries match `x509.DNSName` SANs.
  - `validate_deployment_bind()` preserves loopback-only restrictions in `development` mode.
- **Minor Gap Identified:** `_check_san_matches_host()` (`core/config/tls_config.py:42-57`) does not strip `[...]` brackets on concrete IPv6 `bind_host` values (unlike `is_loopback_host()` at `L27-28`); the specification should explicitly require bracket stripping for concrete IPv6 `bind_host` as well as `NEXUS_TLS_ADVERTISED_HOST` entries.

---

## 5. Critical Audit C — CA Trust-Anchor Correctness Verdict
**Verdict: PASS (Technically Sufficient)**

- **Verified against `core/config/tls_config.py:101-129` and `scripts/provision_local_tls.py:108-209`:**
  - `scripts/provision_local_tls.py` issues a Root CA (`nexus-ca.crt`, `BasicConstraints ca=True, path_length=0`, `KeyUsage key_cert_sign=True`) distinct from the server leaf (`nexus-server.crt`, `BasicConstraints ca=False`, `ExtendedKeyUsage SERVER_AUTH`) and private key (`nexus-server.key`).
  - Removing the `NEXUS_TLS_CERT` fallback in `build_client_ssl_context()` and requiring explicit `NEXUS_TLS_CA_CERT` (or explicit `ca_cert_path`), `BasicConstraints.ca=True`, `KeyUsage.key_cert_sign=True`, certificate validity window checks, `TLSv1_2` minimum, `CERT_REQUIRED`, and `check_hostname=True` is technically sufficient for the intended trust model.

---

## 6. Critical Audit D — Datastore Isolation Verdict
**Verdict: PASS (Technically Sound)**

- **Verified against `tests/test_phase9_gate1_tls_and_tokens.py:24-67, 195-235` and `tests/datastore_guard.py:527-585, 843-903`:**
  - Removes canonical `data/trusted_phones.json` `read_bytes()`/SHA-256 checks from `setUpClass`/`tearDownClass` and removes `DatastoreProtectionHarness` from `test_05` without modifying `tests/datastore_guard.py`.
  - Accurately states that `InterceptedProductionWriteGuard` only intercepts write/delete/rename operations (`WRITE_MODES`, `O_WRONLY`/`O_RDWR`) and does **not** prove read isolation.
  - Enforces pre-import temporary environment setup, resolved-path containment (`Path.resolve().is_relative_to(...)`), symlink/traversal escape rejection, zero indirect canonical access via helpers, and preservation of `test_04`'s fail-closed missing-test-path `RuntimeError`.

---

## 7. Critical Audit E — HTTP/HTTPS Scope Verdict
**Verdict: PASS**

- `server/phone_companion.html` remains deferred under Phase 8 Scope B (`OD-2`).
- `core/auth/csrf_validator.py` and `core/diagnostics/api_checker.py` remain excluded unless separately approved (`OD-3`).
- `server/server.py` `ALLOWED_ORIGINS` updates are explicitly conditional on owner verification of frontend origins (`OD-3`).
- Ollama (`11434`) and SearXNG (`8888`) are explicitly recorded as local backend HTTP exceptions (`OD-4`), not proof of universal HTTPS enforcement.
- Cheroot installation remains unauthorized and Tier 5 production WSGI verification remains outstanding (`OD-5`).

---

## 8. Exact Categorized File-Scope Matrix

| Category | File | Proposed Operation | Additional Authorization? |
|---|---|---|---|
| **A — Previously in Gate 1** | `core/config/tls_config.py` | Remove `NEXUS_TLS_CERT` CA fallback; enforce CA `BasicConstraints`/`KeyUsage`/validity; enforce `NEXUS_TLS_ADVERTISED_HOST` on wildcard binds (plus `[...]` IPv6 strip) | **Yes** — new remediation pass |
| **A — Previously in Gate 1** | `tests/test_phase9_gate1_tls_and_tokens.py` | Remove canonical `data/` reads/hashes & `DatastoreProtectionHarness`; add path-containment, symlink/traversal, CA-role, and advertised-host tests | **Yes** — new remediation pass |
| **A — Previously in Gate 1** | `server/server.py` | Update startup banner `http://` -> `https://`; update `ALLOWED_ORIGINS` only if verified under `OD-3` | **Yes** — new remediation pass |
| **C — Verification-only** | `server/pc_bridge.py` | No code change; verify bridge HTTPS client fails closed when `NEXUS_TLS_CA_CERT` is unset | Verification-only |
| **C — Verification-only** | `scripts/provision_local_tls.py` | No code change; CA/leaf roles verified | Verification-only |
| **C — Verification-only** | `core/auth/companion_token.py` | No code change; `NEXUS_TEST_MODE=1` isolation verified | Verification-only |
| **C — Verification-only** | `server/blueprints/sync.py` | No code change; revocation routes verified | Verification-only |
| **B — Newly proposed** | `core/utils/startup_validator.py` | Separate port occupancy check, verified-HTTPS instance ID, and post-bind readiness | **Yes — explicit scope expansion required (`OD-3`)** |
| **D — Explicitly excluded** | `core/diagnostics/api_checker.py` | Excluded unless `OD-3` approved | Excluded |
| **D — Explicitly excluded** | `core/auth/csrf_validator.py` | Excluded unless `OD-3` approved | Excluded |
| **D — Explicitly excluded** | `server/phone_companion.html` | Deferred under Phase 8 Scope B (`OD-2`) | Excluded |
| **D — Explicitly excluded** | `tests/datastore_guard.py` | Do not modify shared guard | Excluded |
| **D — Explicitly excluded** | `requirements.txt` / Python env | Do not modify or install `cheroot` (`OD-5`) | Excluded |

---

## 9. Acceptance-Criteria Completeness Assessment
All five acceptance criteria in Section 6 of the specification are objectively testable, tied to findings `F1`–`F6` and specific files, and verifiable without canonical datastore access. The five verification tiers in Workstream E (MemoryBIO, standalone loopback TCP TLS, `server.py` development startup, bridge-to-API HTTPS proxy, and Cheroot production WSGI) are cleanly separated with no cross-tier substitution.

---

## 10. Remaining Technical Defects or Ambiguities
1. Explicitly document the TOCTOU race between `is_port_available()` socket close and server listener bind, plus internal exception handling in `identify_running_nexus_https()` so `server.py:1667` does not mask configuration errors.
2. Explicitly specify stripping `[...]` brackets on concrete IPv6 `bind_host` values in `_check_san_matches_host()`.

---

## 11. Remaining Owner Decisions
- **OD-1:** Approve `NEXUS_TLS_ADVERTISED_HOST` as the sole advertised-identity env var for wildcard binds.
- **OD-2:** Confirm `server/phone_companion.html` remains deferred under Phase 8 Scope B.
- **OD-3:** Approve adding `core/utils/startup_validator.py` to Gate 1 scope, confirm verified frontend origins for `ALLOWED_ORIGINS`, and confirm `csrf_validator.py` / `api_checker.py` remain excluded.
- **OD-4:** Confirm Ollama (`11434`) and SearXNG (`8888`) local HTTP integrations remain excluded.
- **OD-5:** Decide when to authorize `cheroot` installation and Tier 5 production runtime verification.

---

## 12. Final Recommendation

**`APPROVE WITH SPECIFICATION CORRECTIONS`** *(incorporate the two minor clarifications in Section 10; specification approval does not authorize implementation or test execution).*

---

## 13. Final Governance Statement
- This was a read-only specification audit.
- No implementation was performed.
- No test execution was authorized or performed.
- Gate 1 remains unaccepted.
- Gate 2 remains unauthorized.
- Cheroot installation remains unauthorized.
- Release approval has not been granted.
- Any subsequent implementation requires a separate, explicit owner authorization naming the exact file allowlist and permitted operations.
