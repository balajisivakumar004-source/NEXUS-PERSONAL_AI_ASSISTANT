# NEXUS — PHASE 10
# DESKTOP-LOCAL V1.0 LAUNCHER & PACKAGING RECONCILIATION SPECIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Specification Status:** `REVISED SPECIFICATION ONLY — IMPLEMENTATION UNAUTHORIZED`  
**Phase 9 Status:** `CLOSED WITH DOCUMENTED LIMITATIONS` (`2026-12-06`)  
**Target Scope:** `Option A — Desktop-Local v1.0 Release`

---

## 1. Authorization and Scope Statement
This document is a strictly read-only, bounded implementation specification authorized by the owner to address exactly three desktop-local v1.0 findings:
1. **`OPS-01`** — Windows desktop launcher HTTPS, service-identity readiness, and local CA trust onboarding.
2. **`ARC-01`** — Deterministic release manifest semantics, private-data exclusion, runtime completeness, and reproducible packaging.
3. **`FE-01`** — Isolated HTTPS HUD smoke tests (`HUD-01`–`HUD-12`) and Windows launcher integration acceptance tests (`WIN-01`–`WIN-09`).

**Explicit Non-Authorization:** This specification does **not** authorize source edits, test creation or execution, builds, packaging, dependency installation, Git mutations, or release approval. Separate explicit owner authorization is required before any implementation begins.

---

## 2. Recorded Owner Decisions (`OD-P10-1`, `OD-P10-2`)

### `OD-P10-1` — Local CA Trust (`ACCEPTED — EXPLICIT FIRST-RUN USER CONSENT`)
- **Decision:** Accept explicit first-run user consent for installing the local `NEXUS Local Root CA` (`nexus-ca.crt`) into Windows `CurrentUser\Root` only.
- **Mandatory Rules:**
  - Check whether the exact expected CA certificate (matching SHA-256 thumbprint) is already trusted in `Cert:\CurrentUser\Root`.
  - If not trusted, explain in plain language what local CA trust means and why NEXUS requires it for HTTPS localhost, display the CA SHA-256 fingerprint, and require explicit user confirmation before installing into `CurrentUser\Root`.
  - Never silently install into `CurrentUser\Root` or `LocalMachine\Root`. Never use browser certificate bypass flags, disabled TLS verification, or HTTP fallback.
  - If the user declines, stop safely with actionable instructions without repeatedly prompting or launching an unusable browser session.
- **Security Limitation — Same-Host Trust Bootstrap:** A SHA-256 fingerprint computed from a certificate file read from the same potentially compromised local filesystem does **not** independently authenticate that certificate. To establish genuine authenticity, the user must compare the displayed fingerprint against an independent trusted channel (e.g., the fingerprint recorded when `scripts/provision_local_tls.py` was originally run in a clean setup, or signed/pinned release provisioning metadata). Because no external out-of-band distribution channel currently exists for dynamically generated local CAs, this remains an **explicit first-run trust limitation** requiring owner-approved secure bootstrap design if protection against pre-existing local-filesystem tampering is required.

### `OD-P10-2` — `SEC-02` HTTP Security Response Headers (`DEFERRED`)
- **Decision:** **DEFER** `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and `CSP` to a separate future hardening decision. No source changes, tests, or implementation scope are added for `SEC-02` in this specification.

---

## 3. Verified Baseline and Existing Implementation Analysis
- **Branch / HEAD:** `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d` (`0` staged, `100` modified, `2` deleted, `199` untracked).
- **`Launch_NEXUS_App.bat` (`L10-124`):** Currently checks `:3000 LISTENING` via `netstat`, starts `server/server.py`, and opens `http://localhost:3000` (`L117, L119, L121`) without TLS cert checks, CA trust checks, or HTTPS service-identity verification.
- **`server/server.py` (`L686-706`, `L1645-1716`):** Enforces mandatory TLS (`TLS >= 1.2`) via `validate_server_tls_config()` and `build_server_ssl_context()`, failing closed if certs are missing/invalid/expired. `GET /api/health` returns `200` JSON: `{"status": "ok", "healthy": true, "service": "NEXUS Core Python Server", ...}`.
- **`scripts/provision_local_tls.py` (`L93-233`):** Generates `nexus-ca.crt`, `nexus-ca.key`, `nexus-server.crt` (SANs `127.0.0.1`, `localhost`), and `nexus-server.key` (default `data/tls`), enforcing owner-only `icacls` permissions on `.key` files.
- **`packaging/release_manifest.json`, `scripts/validate_release_manifest.py`, `scripts/build_standalone_zip.py`:** Divergent allowlists/denylists; `release_manifest.json` omits required runtime directories (`ai`, `task_router`, `llm`, `adb_controller`, `laptop_controller`, `browser_controller`) and includes `data/` without excluding `conversations.json`, `nexus_memory.json`, `nexus_shield.db`, `user_credentials.json`, or `data/tls/*`.

---

## 4. OPS-01: Windows Launcher and Browser Trust Specification

### 4.1 Five Separate Lifecycle Operations
1. **Certificate Provisioning Check:** Resolve `NEXUS_TLS_CERT` / `NEXUS_TLS_KEY` / `NEXUS_TLS_CA_CERT` (defaulting to `data/tls/nexus-server.crt`, `data/tls/nexus-server.key`, `data/tls/nexus-ca.crt`). If missing, expired, or invalid (e.g., leaf SAN missing `localhost`/`127.0.0.1` or CA `BasicConstraints.cA != True`), fail closed with an actionable error directing the user to run `python scripts/provision_local_tls.py` (never auto-overwrite an existing CA silently).
2. **CA Trust Inspection & Explicit Consent (`CurrentUser\Root`):**
   - Inspect `Cert:\CurrentUser\Root` for certs matching `Subject = "CN=NEXUS Local Root CA, O=NEXUS Local Personal AI"` and compare SHA-256 thumbprints against `nexus-ca.crt`.
   - **Idempotent Match:** If the exact thumbprint is already present in `CurrentUser\Root`, proceed without prompting.
   - **Conflicting CA Detected:** If a `NEXUS Local Root CA` exists in `CurrentUser\Root` with a **different** thumbprint, **fail closed**: warn the user of certificate replacement/conflict, display both thumbprints, and require manual removal (`certutil -user -delstore Root <old_thumbprint>`) before proceeding. Never silently replace an already-trusted CA.
   - **Not Trusted:** Explain local CA trust, display the SHA-256 fingerprint (noting the out-of-band verification check), and prompt `[Y/N]` for explicit consent to install into `CurrentUser\Root` via `certutil -user -addstore Root`. If declined, exit cleanly with instructions (`certutil -user -addstore Root` or manual import) and do **not** launch the browser or re-prompt in a loop.
   - **Trust Removal & Recovery:** Document `certutil -user -delstore Root <thumbprint>` in `README.md` to revoke trust cleanly.
3. **Backend Startup & Port-3000 Listener Validation:**
   - Production launcher port remains fixed at **`3000`** (no configurable-port scope expansion).
   - If port `3000` is **not** listening, start `server/server.py` (which enforces `startup_validator` OS PID lock).
   - If port `3000` **is** already listening, do **not** assume it is NEXUS; proceed directly to Step 4 to verify cryptographic identity + NEXUS service readiness.
4. **HTTPS Readiness & Cryptographic Service-Identity Verification (Proposed Contract):**
   - *(Distinction: Current `Launch_NEXUS_App.bat` only checks `netstat` TCP `:3000`, and `server/server.py:686-706` exposes JSON `/api/health`; no leaf-pinning probe exists yet in the launcher.)*
   - Poll `https://127.0.0.1:3000/api/health` using Python `ssl.create_default_context(cafile=<nexus-ca.crt>)` (strict CA-chain & hostname verification, TLS `>= 1.2`, no redirects).
   - **Cryptographic Leaf Identity Check (Single Fixed Algorithm):** Extract the peer leaf certificate bytes (`ssock.getpeercert(binary_form=True)`), compute `hashlib.sha256(peer_der).hexdigest()`, and require exact equality against `hashlib.sha256(provisioned_leaf_der).hexdigest()` over the complete DER-encoded provisioned `nexus-server.crt`. On certificate replacement or mismatch, **fail closed** with an explicit *"server certificate mismatch / unexpected listener on port 3000"* error. *(Preserves the `OD-P10-1` same-host trust-bootstrap limitation; this is not independent CA authenticity.)*
   - **Application Readiness Check (Additional, Not a Substitute):** Require HTTP `200` AND JSON `status == "ok"`, `healthy is True`, and `service == "NEXUS Core Python Server"`. If cryptographic identity or application readiness cannot be established, **fail closed** and exit without launching the browser.
5. **Browser Launch:** Open `https://localhost:3000` (Edge/Chrome `--app="https://localhost:3000"` or `start https://localhost:3000`). Zero `http://` fallback, zero `--ignore-certificate-errors`.

### 4.2 Exact Proposed Changes (`OPS-01`)
- **`Launch_NEXUS_App.bat`:** Implement Steps 1–5 (`https://localhost:3000`, cert/CA validation, `CurrentUser\Root` consent, HTTPS `/api/health` identity probe, fail-closed errors).
- **`README.md` (`L161`):** Update `http://localhost:3000` -> `https://localhost:3000`; document CA provisioning, fingerprint verification, and `certutil -user -delstore Root` removal/recovery.

---

## 5. ARC-01: Deterministic Packaging and Privacy Specification

### 5.1 Path Normalization, Symlink, and Filesystem Semantics
- **Normalization:** Convert `\` -> `/`, strip leading `./`, collapse redundant `/`, and reject empty paths.
- **Traversal & Escapes:** Reject `..` segments, absolute paths (`/`, `\`, `C:\`), and UNC/extended-length prefixes (`\\`, `//`, `\\?\`).
- **Windows Case-Insensitive Collisions:** Track `norm_path.lower()` across all candidate entries; if two distinct paths collide case-insensitively, **fail closed**.
- **Symlinks, Junctions & Reparse Points:** Check every path component with `os.lstat`, `Path.is_symlink()`, `getattr(os.path, "isjunction", None)`, and Windows `FILE_ATTRIBUTE_REPARSE_POINT` (`0x400`). Reject any symlink/junction/reparse point or any `os.path.realpath` resolving outside `PROJECT_ROOT`; fail closed on ambiguous classification.

### 5.2 Pattern Semantics & Sensitive-Material Denylist
- **Wildcards:** `*` matches within a single path segment (`[^/]*`); `?` matches one non-`/` char; `**` matches zero or more directory segments recursively across nested paths.
- **Precedence:** `forbidden_patterns` (denylist) **always overrides** `allowed_directories` / `allowed_root_files` (allowlist). Any forbidden match during validation **fails closed**.
- **Mandatory Denylist:**
  - Secrets: `.env`, `.env.*` (explicit exception: `.env.example` at root only), `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.crt`, `id_rsa*`, `*token*.json`, `*credentials*.json`.
  - User/Runtime Data & DBs: `data/**`, `logs/**`, `*.db`, `*.sqlite`, `*.sqlite3`, `*.db-journal`, `*.db-wal`, `*.db-shm`, `**/conversations.json`, `**/nexus_memory.json`, `**/nexus_shield.db`, `**/user_credentials.json`, `**/sessions.db*`, `**/trusted_phones.json`, `**/reminders.json`, `**/auth_audit.log`.
  - Dev/Test/Cache: `tests/**`, `audit_reports/**`, `scratch/**`, `backups/**`, `.git/**`, `.venv/**`, `venv/**`, `**/__pycache__/**`, `*.pyc`, `*.pyo`, `.pytest_cache/**`, `**/test_*.py`, `**/temp_*.py`, `**/verify_*.py`, `**/check_*.py`, `**/investigate_*.py`, `**/reproduce_*.py`, `*.apk`, `*.zip`.
- **Public vs. Private TLS Material:** `scripts/provision_local_tls.py` is packaged; `data/tls/nexus-ca.key`, `data/tls/nexus-server.key`, and workspace `data/tls/*.crt` are **excluded** (`data/**`, `*.key`, `*.crt`).

### 5.3 Runtime Dependency Completeness & Clean-Install Initialization
| Directory / Asset | Evidence | Required for v1.0? |
|---|---|---|
| `core/`, `server/`, `services/` | Core app, blueprints, providers, auth, Shield | **Yes** |
| `ai/` | Imported by `server/blueprints/sync.py`, `core/ultron_core.py`, `explanation_engine.py`, `services/chat_orchestrator.py` | **Yes** |
| `task_router/`, `llm/` | Imported by `core/ultron_core.py` (`task_router`) and `ai/intent_classifier.py` (`llm`) | **Yes** |
| `adb_controller/`, `laptop_controller/`, `browser_controller/` | Imported unconditionally by `server/server.py`, `devices.py`, `task_manager.py`, `instagram/whatsapp_automation.py` even when endpoints return `403` | **Yes** (must retain unless imports removed) |
| `packaging/`, `scripts/`, `docs/` | Manifest, TLS provisioning (`provision_local_tls.py`), docs | **Yes** |
| `ultron_hud.html`, root `.bat`/`.vbs`/deps/docs | Served at `/`/`/login`; launcher & dependency manifests (`requirements.txt`, `pyproject.toml`, `setup.cfg`, `constraints.txt`, `.env.example`, `README.md`, `LICENSE`) | **Yes** |
| `logger/`, `memory/`, `research_agent/`, `ui/`, `ultron_companion/`, `data/` | `0` runtime imports in `server/`/`core/`/`services/`/`ai/` (or mobile/runtime data) | **No** (excluded) |

- **Clean-Install `data/` Initialization:** Because `data/` is excluded from the package, on first run `scripts/provision_local_tls.py` creates `data/tls/` (certs + ACL-protected keys) and `server/server.py` + `core/` subsystems create `data/`, `data/auth/`, `sessions.db`, `nexus_shield.db` (`CREATE TABLE IF NOT EXISTS`), `conversations.json`, and `nexus_memory.json` cleanly at runtime.

### 5.4 Reproducibility (`release_manifest.json` Single Source of Truth)
- `packaging/release_manifest.json` is the **sole** authoritative selection/exclusion spec.
- `scripts/build_standalone_zip.py` must load `packaging/release_manifest.json` directly (no separate hardcoded directory list), sort entries deterministically, reject symlinks/collisions/denylist matches, and emit an archive inventory.
- `scripts/validate_release_manifest.py` must validate both the manifest/source tree AND the final `.zip` archive contents (`0` forbidden matches).
- **Clean-Checkout Procedure:** Never package from the dirty `301`-item worktree; future release builds must export/clone a reconciled commit to a clean temp directory, run `validate_release_manifest.py` + `build_standalone_zip.py`, and verify clean-start initialization.

---

## 6. FE-01: HTTPS HUD & Windows Launcher Verification Specification

### 6.1 Mandatory TLS Test Trust Policy
1. **Valid Positive Test:** Browser genuinely trusts the disposable test CA via `Cert:\CurrentUser\Root` (or a dedicated test Chromium NSS/certificate profile configured with the test CA).
2. **Valid Negative Test:** Browser without test CA trust rejects the connection (`ERR_CERT_AUTHORITY_INVALID`).
3. **PROHIBITED Invalid Test:** Using Playwright `ignoreHTTPSErrors: true`, `--ignore-certificate-errors`, or any TLS bypass to pass a positive test is **strictly forbidden** and invalidates the test run.

### 6.2 Group A — Isolated Ephemeral-Server HUD Tests (`HUD-01`–`HUD-12`)
Environment: Isolated `make_server` on `127.0.0.1:<port>` with disposable test CA/leaf certs, `NEXUS_TEST_MODE=1`, disposable `TemporaryDirectory` datastores, mocked AI/search providers, zero canonical `data/` or `.env` access.

| ID | Preconditions | Exact Action | Expected Result | Security Assertion | Isolation / Cleanup | Blocks v1.0? |
|---|---|---|---|---|---|---|
| **HUD-01** | Disposable HTTPS server; test CA trusted in browser profile | Open `https://127.0.0.1:<port>/` | HUD loads (`200`), login/setup renders | Genuine CA-verified TLS `>= 1.2`; zero `ignoreHTTPSErrors` | Temp dir; close browser | **Yes** |
| **HUD-02** | HUD loaded over HTTPS | Monitor requests; attempt `http://` fetch | Zero `http://` subresources; `http://` fails | No HTTP downgrade or mixed content | Temp dir | **Yes** |
| **HUD-03** | Disposable user in temp `auth` dir | Log in via HUD form | `nexus_session` cookie set; UI unlocks | `HttpOnly`, `SameSite=Lax`; no secret in `localStorage` | Clear cookies | **Yes** |
| **HUD-04** | Authenticated HUD | Click logout | Session invalidated; `/api/*` returns `401` | Server-side session revoked | None | **Yes** |
| **HUD-05** | Authenticated HUD | Mutating `POST` without `X-CSRF-Token` vs. via HUD | Missing CSRF -> `403`; HUD `POST` -> `200` | `X-CSRF-Token` + `Origin` enforced | None | **Yes** |
| **HUD-06** | Authenticated HUD + mocked LLM | Send chat prompt | Reply renders; `<script>` escaped | XSS-safe DOM; CSRF attached | Clear temp convs | **Yes** |
| **HUD-07** | Authenticated HUD + mocked `search_web` | Run research & `/api/tavily/updates` | Results render; unauth `/api/tavily/updates` -> `401` | Decision B auth enforced | None | **Yes** |
| **HUD-08** | Authenticated HUD + `dry_run` | Open Shield tab | Telemetry/safe error renders | `dry_run` intact; no OS mutation | None | **Yes** |
| **HUD-09** | Authenticated HUD | Create/toggle task in Tasks UI | Task persists in temp store | CSRF enforced; temp store only | None | **No** |
| **HUD-10** | Authenticated HUD; backend/provider offline | Send chat/research | Typed sanitized error shown | No tracebacks, secrets, or external fallback | Cleanup temp dir | **Yes** |
| **HUD-11** | Browser profile **without** test CA trust | Open `https://127.0.0.1:<port>/` | Fails with `ERR_CERT_AUTHORITY_INVALID` | Fail-closed TLS; no auto-bypass | Close browser | **Yes** |
| **HUD-12** | Full `HUD-01`–`HUD-10` run | Inspect `console.error`, `pageerror`, `5xx` | `0` `pageerror`s, `0` unexpected `5xx`s | No leaked tokens/keys in console | Remove temp dir | **Yes** |

### 6.3 Group B — Windows Launcher Integration Tests (`WIN-01`–`WIN-09`)
Environment: Disposable extracted clean-package directory + isolated `NEXUS_TEST_MODE=1` temp datastores + disposable test CA (`CurrentUser\Root` managed by exact unique test-CA thumbprint and cleaned up in `finally:` without ever altering unrelated user or machine certificates). **Port-3000 Requirement:** Because `Launch_NEXUS_App.bat` remains fixed at port `3000`, `WIN-01`–`WIN-09` require port `3000` to be free at test start (pre-test check fails/skips safely if an external non-test process holds `:3000`; `WIN-08` binds its own disposable dummy listener to `:3000`). Note: A separate Chromium `--user-data-dir` profile on Windows still reads Windows root trust stores (`CurrentUser\Root`, `LocalMachine\Root`), so `WIN-09` must verify the disposable test CA is absent from **all** effective browser trust sources before navigation (or be marked `NOT VERIFIED` if isolation cannot be established).

| ID | Preconditions | Exact Action | Expected Result | Security Assertion | Isolation / Cleanup | Blocks v1.0? |
|---|---|---|---|---|---|---|
| **WIN-01** | Clean extracted dir + valid test certs + trusted test CA | Run `Launch_NEXUS_App.bat` | Discovers Python, starts `server.py`, passes `/api/health` | HTTPS-only startup; PID lock acquired | Stop server; remove temp CA/dir | **Yes** |
| **WIN-02** | `WIN-01` running | Inspect launched browser URL | Opens `https://localhost:3000` (never `http://`) | Genuine browser trust; no bypass flags | Close browser; stop server | **Yes** |
| **WIN-03** | Clean extracted dir; test CA **not** in `CurrentUser\Root` | Run `Launch_NEXUS_App.bat` & decline `[N]` | Stops safely with actionable instructions; no browser launch | No silent trust-store edit; no HTTP fallback | Stop any temp state | **Yes** |
| **WIN-04** | Clean extracted dir; test CA **not** trusted | Run `Launch_NEXUS_App.bat` & accept `[Y]` | Displays fingerprint, installs into `CurrentUser\Root`, launches `https://localhost:3000` | User-consented `CurrentUser\Root` only | Remove test CA from `CurrentUser\Root` | **Yes** |
| **WIN-05** | Test CA already in `CurrentUser\Root` | Re-run `Launch_NEXUS_App.bat` | Idempotent: no duplicate prompt, launches cleanly | No duplicate CA certs | Stop server; remove test CA | **Yes** |
| **WIN-06** | Missing or expired `nexus-server.crt`/`.key` | Run `Launch_NEXUS_App.bat` | Fails closed with actionable cert error; no browser launch | No HTTP fallback on cert failure | Cleanup temp dir | **Yes** |
| **WIN-07** | Different `NEXUS Local Root CA` thumbprint already in `CurrentUser\Root` | Run `Launch_NEXUS_App.bat` | Fails closed with replacement warning & removal command | No silent CA replacement | Remove test CA from `CurrentUser\Root` | **Yes** |
| **WIN-08** | Unrelated dummy HTTP/HTTPS listener bound to `:3000` | Run `Launch_NEXUS_App.bat` | Detects non-NEXUS listener via `/api/health` identity check & aborts | Never attaches browser to unrelated service | Kill dummy listener | **Yes** |
| **WIN-09** | Disposable test server running on `:3000` **without** reinstalling/silently trusting the test CA; disposable test CA verified absent from **all** effective browser trust sources (`CurrentUser\Root`, `LocalMachine\Root`, profile store) prior to navigation (run before `WIN-04` or after removing only that exact disposable thumbprint; if isolation cannot be established, mark `NOT VERIFIED`) | Open `https://localhost:3000` with no `ignoreHTTPSErrors` or bypass flags | Browser rejects untrusted CA (`ERR_CERT_AUTHORITY_INVALID`) | Genuine untrusted-CA failure; no TLS bypass or HTTP fallback | Stop server; verify only disposable test CA thumbprint absent; never touch unrelated user/machine certs; remove temp dir | **Yes** |

---

## 7. Cross-Component Consistency & Proposed File Inventory
- Launcher (`Launch_NEXUS_App.bat`), server (`server/server.py`), and `FE-01` all align on `https://localhost:3000`, `127.0.0.1:3000/api/health`, `data/tls/nexus-{ca,server}.{crt,key}`, and genuine CA trust without bypasses.
- **Proposed File-Level Inventory (Unauthorized Until Approved):**
  1. `Launch_NEXUS_App.bat` (`OPS-01`)
  2. `README.md` (`OPS-01`)
  3. `packaging/release_manifest.json` (`ARC-01`)
  4. `scripts/validate_release_manifest.py` (`ARC-01`)
  5. `scripts/build_standalone_zip.py` (`ARC-01`)
  6. `tests/test_phase10_https_hud_smoke.py` *(new)* (`FE-01`: `HUD-01`–`HUD-12` + `WIN-01`–`WIN-09`)

---

## 8. Acceptance Criteria, Unresolved Items, and Implementation Order
- **Acceptance Criteria:** `Launch_NEXUS_App.bat` enforces Steps 1–5 with zero `http://` or cert-bypass flags; `validate_release_manifest.py` passes on both tree and `.zip` archive with `0` denylist matches and all required runtime dirs; `HUD-01`–`HUD-12` and `WIN-01`–`WIN-09` pass without `ignoreHTTPSErrors`.
- **Unresolved Trust Limitation:** Same-host CA fingerprint verification in `OD-P10-1` cannot independently defeat pre-existing local filesystem tampering without an out-of-band trust anchor (documented as a first-run limitation).
- **Deferred Owner Decision:** `OD-P10-2` (`SEC-02` security headers) remains **DEFERRED**.
- **Dependency-Aware Implementation Order:** (1) `ARC-01` manifest/validator/builder -> (2) `OPS-01` launcher & `README.md` -> (3) `FE-01` (`HUD-01`–`HUD-12` + `WIN-01`–`WIN-09`) & clean-checkout verification.

---

## 9. Explicit Non-Authorization Statement
**Implementation remains UNAUTHORIZED.** No source files, tests, manifests, or configurations were modified, and no tests, builds, packaging, or Git operations were executed. Wait for separate explicit owner authorization.
