# NEXUS — PHASE 10
# V1.0 DESKTOP-LOCAL RELEASE SCOPE FREEZE & BLOCKER RECONCILIATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Audit Mode:** Strictly read-only scope & blocker reconciliation  
**Phase 9 Status:** `CLOSED WITH DOCUMENTED LIMITATIONS` (`2026-12-06`)

*(This is a release-scope planning and reconciliation document. It does NOT waive security requirements, approve known defects, authorize implementation, or grant release approval.)*

---

## 1. Owner-Selected v1.0 Release Scope

The owner has selected **Option A — Desktop-Local v1.0 Release**, targeting NEXUS v1.0 initially as a secure **Windows desktop-local** application using:
- Windows desktop launcher (`Launch_NEXUS_App.bat`).
- Local backend (`server/server.py` in loopback-only `development` mode with mandatory `TLS >= 1.2`).
- HTTPS localhost communication (`https://localhost:3000` / `https://127.0.0.1:3000`).
- Local authentication, session protection, and CSRF enforcement (`core/auth/`).
- Existing NEXUS AI, research, memory, database, and NEXUS Shield capabilities, subject to their individual release-readiness evidence.

---

## 2. Explicit In-Scope and Out-of-Scope Capabilities

### In Scope (Desktop-Local v1.0)
- Windows desktop launcher and local Python backend startup/shutdown.
- Local TLS provisioning (`scripts/provision_local_tls.py`) and HTTPS-only loopback serving (`core/config/tls_config.py`, `server/server.py`).
- Local authentication, `nexus_session` cookies, CSRF protection, and `enforce_security_and_auth()`.
- AI provider routing (`ModelRouter` Option 4A, `FREE_ONLY_MODE`), Research engine (`cancellation_registry`, `/api/tavily/updates` auth), Memory/SQLite initialization, NEXUS Shield (`dry_run` default), and `ultron_hud.html` over HTTPS.
- Release packaging manifest hygiene (`packaging/release_manifest.json`) and clean reproducible commit baseline.

### Explicitly Out of Scope (Deferred Outside v1.0)
- Android companion production release, Kotlin/Gradle APK build, and live Android device verification (`TLS-01`–`TLS-15`, `API-01`–`API-05`, `BRG-01`–`BRG-05`, `STO-01`–`STO-07`, BoringSSL, Keystore).
- Production/LAN non-loopback deployment and public/externally hosted frontend deployment.
- Cheroot / Tier 5 production WSGI deployment (**OD-5**).
- External/non-local CORS configuration (**OD-3**).
- Previously deferred **OD-2** (`server/phone_companion.html`) and **OD-4** (Ollama/SearXNG local HTTP).

---

## 3. Reconciled Phase 10 Findings (Desktop-Local v1.0)

| ID | Finding | Reconciled v1.0 Status | Desktop-Local Threat & Scope Assessment |
|---|---|---|---|
| **OPS-01** | Desktop launcher HTTP/HTTPS mismatch (`Launch_NEXUS_App.bat:116-122`, `README.md:161`) | **`FAIL`** *(In-Scope Blocker)* | **Confirmed Defect.** Launcher opens `http://localhost:3000` while `server/server.py` enforces HTTPS-only. Must target `https://localhost:3000` and document/verify local CA trust so browser launches cleanly without weakening TLS. |
| **OPS-02** | Cheroot / Production WSGI absent (`server/server.py:1658-1672`) | **`DEFERRED`** *(Outside v1.0)* | `production` mode correctly fails closed (`TlsConfigurationError`) when `cheroot` is missing. Desktop-local v1.0 runs in loopback-only `development` mode (`Werkzeug make_server` + TLS `>= 1.2`). |
| **AND-01** | Android Gradle build & live runtime (`ultron_companion/`) | **`DEFERRED`** *(Outside v1.0)* | Retained as **`NOT VERIFIED`** and deferred outside v1.0 (`TLS-01`–`TLS-15`, `API-01`–`API-05`, `BRG-01`–`BRG-05`, `STO-01`–`STO-07`, BoringSSL, Keystore). |
| **SEC-01** | CORS `ALLOWED_ORIGINS` (`server/server.py:187-194`, `OD-3`) | **`DEFERRED`** *(External Web)* | Same-origin `https://localhost:3000` HUD requests do not require cross-origin CORS headers, and `validate_origin` (`core/auth/csrf_validator.py:26-31`) permits `https://localhost`/`https://127.0.0.1`. External origins remain deferred (`OD-3`); no wildcard CORS authorized. |
| **SEC-02** | Missing HTTP security response headers (`server/server.py`, no `@app.after_request`) | **`NOT VERIFIED`** *(Hardening Review)* | `X-Content-Type-Options: nosniff` and `X-Frame-Options` (`SAMEORIGIN`/`DENY`) are recommended low-risk hardening for desktop-local HTTPS. `CSP` requires compatibility testing against inline scripts/styles in `ultron_hud.html`. `HSTS` is **not** recommended for `localhost` private-CA setups. Not an automatic hard blocker for private loopback use, but `nosniff` + clickjacking header should be reviewed. |
| **ARC-01** | Dirty worktree (`301` uncommitted items) & `packaging/release_manifest.json` (`L7-77`) | **`FAIL`** *(Reproducibility / Privacy Risk)* | Dirty worktree is not a source defect, but blocks reproducible release builds. Furthermore, `release_manifest.json` omits `ai/`, `logger/`, `memory/`, `research_agent/`, `task_router/`, `ui/`, while `allowed_directories` includes `data/` without listing `conversations.json`, `nexus_memory.json`, or `nexus_shield.db` in `forbidden_patterns` (only `sessions.db*` and `.env*` are listed). |
| **DB-01** | No runtime SQLite schema migrator (`docs/DATABASE_MIGRATION_STRATEGY.md:16-18`) | **`PASS`** *(Clean Install; Maintainability Risk)* | Clean desktop-local installs initialize SQLite tables safely via `CREATE TABLE IF NOT EXISTS`. No current-install failure exists; `PRAGMA user_version` migrator is only needed for future schema upgrades. |
| **BRG-01** | POSIX `flock` & Windows symlink verification skips | **`ACCEPTED LIMITATION`** / **`NOT VERIFIED`** | POSIX `flock` does not affect the Windows desktop-local target; Windows symlink rejection (`WinError 1314`) remains `NOT VERIFIED` on hosts without `SeCreateSymbolicLinkPrivilege`. |
| **FE-01** | Frontend HTTPS E2E (`ultron_hud.html`) | **`NOT VERIFIED`** *(In-Scope Gap)* | Playwright `60/60` predates Phase 9 (`ec62923`). Desktop-local HTTPS smoke tests over `https://127.0.0.1:3000` (login, CSRF, chat, `/api/tavily/updates`, Shield) are not yet executed. |
| **API-01** | Decision B web-session `POST` CSRF test (`tests/test_stage_2_5b_blueprint_migration.py:327-347`) | **`ACCEPTED LIMITATION`** *(Optional Gap)* | Covered by shared `@require_authenticated_principal` -> `@require_auth` (`core/auth/decorators.py:163-195`); direct `POST` CSRF test is optional. |

---

## 4. Desktop-Local v1.0 Acceptance Matrix

| # | Criterion | Required Behavior | Implementation Location(s) | Existing Evidence | Confidence | Remaining Verification | Blocks v1.0? |
|---|---|---|---|---|---|---|---|
| **1** | Windows desktop startup & shutdown | Portable Python discovery, server launch, graceful `SIGINT`/`SIGTERM`/`SIGBREAK` & PID cleanup | `Launch_NEXUS_App.bat`, `server/server.py:1674-1716` | Dual-listener shutdown `RC=0` + PID cleanup (`NEXUS_PHASE9_GATE2_FINAL_CLOSURE_VERIFICATION_REPORT.md`) | High (server); Low (`.bat`) | Verify `Launch_NEXUS_App.bat` end-to-end | **Yes** (`OPS-01`) |
| **2** | Launcher-to-HTTPS endpoint correctness | Browser window opens `https://localhost:3000`, never `http://` | `Launch_NEXUS_App.bat:116-122` | Direct inspection shows `http://localhost:3000` | High (`FAIL`) | Fix `.bat` URL & test HTTPS launch | **Yes** (`OPS-01`) |
| **3** | Local TLS cert provisioning & browser trust | Private Root CA + SAN leaf cert provisioned with restricted ACLs; browser trusts CA without bypass | `scripts/provision_local_tls.py`, `core/config/tls_config.py` | Python TLSv1.3 + SAN + downgrade rejection verified (`NEXUS_PHASE9_GATE2_DUAL_LISTENER_RUNTIME_VERIFICATION_REPORT.md`) | Medium | Verify Windows/Edge/Chrome local CA trust UX | **Yes** |
| **4** | Authentication & session lifecycle | Password setup/login, `HttpOnly` `nexus_session` cookie, session expiry/revocation | `server/blueprints/auth.py`, `core/auth/session_manager.py`, `core/auth/decorators.py` | Gate 2 auth tests + RC1 Batch 1 (`59/59`, pre-Phase-9) | High | Re-verify login/logout over HTTPS HUD | **No** (if #13 passes) |
| **5** | CSRF protection for state-changing requests | Origin/Referer + `X-CSRF-Token` enforced on cookie-authed `POST`/`PUT`/`DELETE`/`PATCH` | `server/server.py:376-420`, `core/auth/csrf_validator.py`, `ultron_hud.html:7926-7948` | Unit-tested in `core/auth/decorators.py` & `server.py` | High | Verify HUD mutating calls over HTTPS | **No** (covered by #13) |
| **6** | Localhost-only network exposure | Loopback-only bind (`127.0.0.1`/`localhost`/`::1`); non-loopback fails closed in `development` mode | `core/config/tls_config.py`, `server/server.py:1658-1680` | `test_phase9_gate1_tls_and_tokens.py` (`10/11`, `test_11` skipped) + Gate 2 `127.0.0.1:3000` bind | High | None | **No** |
| **7** | API authentication consistency | Global `@app.before_request` `/api/*` auth + fail-closed decommissioned `/api/pc/action`, `/api/phone/*` + `@require_authenticated_principal` on `/api/tavily/updates` | `server/server.py:268-374`, `server/blueprints/research.py:190-192` | `task-85361` (`RC=0`) + static route scan | High | Optional web `POST` CSRF test (`API-01`) | **No** |
| **8** | Backend startup & graceful shutdown | `make_server` + helper-thread `http_srv.shutdown()` + `remove_pid_file()` + OS PID lock | `server/server.py:1680-1716`, `core/utils/startup_validator.py` | `task-85193` (`57/59`) + live `CTRL_BREAK_EVENT` `RC=0` | High | `test_symlink_rejected` (`WinError 1314`) unverified | **No** |
| **9** | AI provider routing & strict free-only policy | `ModelRouter` Option 4A; `FREE_ONLY_MODE=true` deny-by-default; offline egress guard in test mode | `core/routing/model_router.py`, `services/research/free_tier_policy.py`, `core/providers/` | Phase 9.0 Group 4 audit + Gate 2 7-provider egress audit | Medium–High | Smoke-check local chat fallback (`Ollama` / offline) | **No** |
| **10** | Research routing, timeouts & cancellation | `cancellation_registry`, failover, 110-char snippet sanitization, fail-closed errors | `server/blueprints/research.py`, `core/concurrency/cancellation_registry.py` | Phase 4 audits + `task-85361` (`RC=0`) | High | None | **No** |
| **11** | Memory & database initialization/integrity | Clean SQLite (`sessions.db`, `nexus_shield.db`) & JSON (`conversations.json`, `nexus_memory.json`) init; atomic writes; test isolation | `server/database.py`, `core/memory/memory_manager.py`, `core/config/test_isolation.py` | Gate 2 isolation `57/59` + disposable PG `55432` verified | High | Verify clean-start empty `data/` initialization | **No** |
| **12** | NEXUS Shield lifecycle & protection | `SystemProtectionService` TTL/single-flight; `dry_run` default; clean `.stop()` on shutdown | `core/system_protection/service.py`, `server/blueprints/shield.py` | RC1/Phase 7 audits + `server.py:1706-1712` shutdown | Medium | Smoke-check Shield HUD tab over HTTPS | **No** |
| **13** | Frontend functionality over HTTPS | `ultron_hud.html` loads over `https://localhost:3000`, authenticates, sends `X-CSRF-Token`, renders chat/research/shield/tasks | `ultron_hud.html` | Pre-Phase-9 Playwright `60/60` (`ec62923`); **stale** | **Low** (`NOT VERIFIED`) | Run desktop-local HTTPS HUD smoke suite | **Yes** (`FE-01`) |
| **14** | Error handling & offline operation | Sanitized JSON errors (`400`/`401`/`403`/`404`/`413`), graceful offline/no-Tesseract degradation | `server/server.py:209-230`, `rc1_cleanup` OCR/search audits | `task-85361` + `rc1_cleanup` (`15/15` OCR, `31/31` search) | High | None | **No** |
| **15** | Secret handling & release packaging | Zero `.env`, `*.pem`, `*.key`, or private owner `data/` (`conversations.json`, `nexus_memory.json`, `nexus_shield.db`) in release package; full runtime tree included | `packaging/release_manifest.json` | Direct inspection shows missing runtime dirs & `data/` in `allowed_directories` | High (`FAIL`) | Fix `release_manifest.json` allowlist/exclusions | **Yes** (`ARC-01`) |
| **16** | Reproducible installation & launch | Clean committed Git baseline + deterministic venv/dependency install + working `.bat` launch | Git worktree (`301` uncommitted items), `requirements.txt`, `Launch_NEXUS_App.bat` | Direct Git status (`100 M`, `2 D`, `199 ??`) | High (`FAIL`) | Reconcile commits & test clean-checkout launch | **Yes** (`ARC-01`, `OPS-01`) |

---

## 5. Security Boundary Assessment

| Boundary | Status | Evidence |
|---|---|---|
| No accidental non-loopback exposure | **`PASS`** | `server/server.py:1658-1680` + `core/config/tls_config.py` fail closed on non-loopback bind in `development` mode. |
| No HTTP fallback for protected local API | **`PASS`** (server) / **`FAIL`** (launcher) | Server enforces TLS `>= 1.2`; `Launch_NEXUS_App.bat:117-121` still opens `http://localhost:3000` (`OPS-01`). |
| No disabled certificate verification | **`PASS`** | `tls_config.py` uses `ssl.create_default_context` + `NoRedirectHTTPRedirectHandler`; no `CERT_NONE` in server/Bridge. |
| No wildcard CORS | **`PASS`** | `ALLOWED_ORIGINS` (`server/server.py:187-194`) has no `*`; `OD-3` deferred. |
| No dev auth bypass in release path | **`PASS`** | `core/auth/dev_bypass.py:56-59` requires explicit `NEXUS_LOCAL_DEV_AUTH_BYPASS=1/true/yes` (off by default, fails closed). |
| No unintended credential/token persistence | **`NOT VERIFIED`** (packaging) | `packaging/release_manifest.json` includes `data/` without excluding `conversations.json`/`nexus_memory.json`/`nexus_shield.db` (`ARC-01`). |
| No canonical datastore access during tests | **`PASS`** | `core/config/test_isolation.py` + Gate 2 `57/59` + `task-85361` verified strict temp-root containment. |
| No silent fallback to insecure networking | **`PASS`** | `production` without `cheroot` fails closed; missing TLS certs fail closed (`TlsConfigurationError`). |

---

## 6. Confirmed Release Blockers (Desktop-Local v1.0)
1. **`OPS-01` (`FAIL`):** `Launch_NEXUS_App.bat` opens `http://localhost:3000` against an HTTPS-only server; local CA browser-trust onboarding is not integrated into the launch flow.
2. **`ARC-01` (`FAIL`):** `packaging/release_manifest.json` omits required runtime directories (`ai/`, `logger/`, `memory/`, `research_agent/`, `task_router/`, `ui/`) and permits `data/` without excluding private owner files (`conversations.json`, `nexus_memory.json`, `nexus_shield.db`), alongside `301` uncommitted worktree entries.
3. **`FE-01` (`NOT VERIFIED`):** No post-Phase-9 HTTPS smoke/E2E verification of `ultron_hud.html` against `https://127.0.0.1:3000`.

---

## 7. Unverified Acceptance Requirements
- `Launch_NEXUS_App.bat` HTTPS launch & Windows browser CA trust UX (`#1`, `#2`, `#3`).
- `ultron_hud.html` HTTPS smoke/E2E verification (`FE-01`, `#13`).
- `SEC-02` HTTP security response headers (`nosniff`, clickjacking, `CSP` compatibility).
- Clean-checkout / empty-`data/` initialization and clean-tree reproducibility (`#11`, `#15`, `#16`).
- `test_symlink_rejected` (`WinError 1314`) on a symlink-enabled Windows host (`BRG-01`).
- Optional direct web-session `POST /api/tavily/updates` CSRF test (`API-01`).

---

## 8. Deferred Phase 9 & Phase 10 Items
- **Outside v1.0 (Deferred):** `AND-01` (Android Kotlin/Gradle build + `TLS-01`–`TLS-15`, `API-01`–`API-05`, `BRG-01`–`BRG-05`, `STO-01`–`STO-07`, BoringSSL, Keystore), `OPS-02` / `OD-5` (`cheroot` / Tier 5 production WSGI), `SEC-01` / `OD-3` (external `ALLOWED_ORIGINS` CORS), `OD-2` (`phone_companion.html`), `OD-4` (Ollama/SearXNG local HTTP), `BRG-01` (`POSIX flock`), and `DB-01` (runtime SQLite schema migrator).

---

## 9. Release Packaging & Reproducibility Risks
- **Dirty Worktree (`301` entries):** `100` modified, `2` deleted, `199` untracked files are uncommitted on `rc1-readiness-assessment` (`4e1be1eb`), preventing reproducible clean-checkout builds.
- **Manifest Drift (`packaging/release_manifest.json`):** `allowed_directories` misses `ai`, `logger`, `memory`, `research_agent`, `task_router`, `ui` (which `server/server.py` and `core/` import at runtime), while `data/` is allowed without excluding `conversations.json`, `nexus_memory.json`, or `nexus_shield.db`.

---

## 10. Exactly One Recommended Next Action
- **Authorize a bounded Desktop-Local Launcher & Packaging Reconciliation Specification** covering `Launch_NEXUS_App.bat` (HTTPS URL + local CA trust check), `packaging/release_manifest.json` (runtime directory allowlist + private `data/` exclusions), and the HTTPS HUD smoke-test plan (`FE-01`), before any implementation or release packaging begins.

---

## 11. Final Governance Statement
- Confirmed: The selected v1.0 scope is **desktop-local**; Android and production/LAN deployment are **deferred**; existing Phase 9 closure (`CLOSED WITH DOCUMENTED LIMITATIONS`) and owner decisions remain unchanged; **no** implementation was authorized or performed; **no** tests or builds were executed; **no** `.env` or canonical datastore was accessed; **no** Git state was changed; and **no** release approval was granted.
