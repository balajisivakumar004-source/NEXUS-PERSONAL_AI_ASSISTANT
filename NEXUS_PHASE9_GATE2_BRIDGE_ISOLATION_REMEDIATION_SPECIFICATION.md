# NEXUS — PHASE 9 GATE 2
# BRIDGE ISOLATION READ-ONLY AUDIT & REMEDIATION SPECIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Audit Verdict:** `BRIDGE AUDIT COMPLETE — SPECIFICATION READY FOR OWNER REVIEW`  
*(This specification is for owner review only. It does NOT authorize source edits, test runs, or Bridge startup.)*

---

## 1. Executive Findings and Severity

| ID | Severity | Component & Lines | Finding Summary |
|---|---|---|---|
| **BRG-F1** | **CRITICAL** | `server/pc_bridge.py:27-28, 43, 50, 62-79` | Hardcoded `../data/trusted_phones.json` and `../data/pc_bridge.log` with import-time `os.makedirs(..., exist_ok=True)` (`L43`) ignoring `NEXUS_TEST_MODE=1` and `NEXUS_TEST_DATA_DIR`. |
| **BRG-F2** | **CRITICAL** | `server/scheduler.py:12-17, 19-47` | Hardcoded `../data/reminders.json` and `../data/pc_bridge.log` with import-time `os.makedirs(DATA_DIR, exist_ok=True)` (`L17`) ignoring `NEXUS_TEST_MODE=1` and `NEXUS_TEST_DATA_DIR`. |
| **BRG-F3** | **HIGH** | `server/scheduler.py:351-378` | `show_desktop_notification()` writes `ultron_notify_<uuid>.ps1` to OS `TEMP` (`L370`) and spawns `powershell -ExecutionPolicy Bypass` (`L375-376`), escaping `<TEST_ROOT>` and triggering OS UI side effects. |
| **BRG-F4** | **HIGH** | `server/pc_bridge.py:16-19` | Module-level `_bridge_session_manager = SessionManager()` (`L19`) binds auth path at import time; `sys.path.append` (`L13-14`) eagerly triggers `scheduler.py` import-time side effects. |
| **BRG-F5** | **HIGH** | `server/pc_bridge.py:621-645`, `server/scheduler.py:413-458` | No Bridge PID/lock file (duplicate-instance risk), single-threaded `HTTPServer`, `while True:` scheduler thread lacks stop `Event` / `join()`, and `reminders.json` lacks file locking or atomic write-replace. |
| **BRG-F6** | **MEDIUM** | `server/pc_bridge.py:238, 576` | `log_event()` logs raw 6-digit pairing codes in plaintext (`L238`, `L576`); `validate_deployment_bind(bridge_host)` is not called in `run_bridge_server()` (`L624-626`); `Content-Length` parsing lacks `ValueError` guard (`L141, 355, 393, 421, 440, 460, 479, 515`). |
| **BRG-F7** | **INFO** | `server/pc_bridge.py:219-220, 247-266` | `/pairing-code` bypasses `nexus_session` under `NEXUS_TEST_MODE=1` (`L219-220`, not production auth evidence); `/companion` serves `phone_companion.html` (excluded under Gate 1 **OD-2**). |

---

## 2. Exact Repository Baseline
- **Branch / HEAD:** `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`.
- **Pre-Existing Bridge Diffs:** `server/pc_bridge.py` (`+144 / -38` lines vs `HEAD`); `server/scheduler.py` (`0` diff lines, clean vs `HEAD`). All pre-existing work must be preserved.

---

## 3. Complete Bridge Import/Startup and Call-Chain Map
1. **`import server.pc_bridge`:**
   - `L13-14`: Appends `server/` to `sys.path` and imports `server/scheduler.py` -> executes `os.makedirs(DATA_DIR, exist_ok=True)` (`scheduler.py:17`) creating canonical `PROJECT_ROOT/data/`.
   - `L16-19`: Imports `SessionManager` (`core/auth/session_manager.py`) and `companion_token` (`core/auth/companion_token.py`), instantiating `_bridge_session_manager = SessionManager()` at import time.
   - `L27-28, 43`: Defines `TRUSTED_DEVICES_FILE` and `LOG_FILE` in `../data/` and executes `os.makedirs(os.path.dirname(TRUSTED_DEVICES_FILE), exist_ok=True)`.
2. **Startup (`__main__`, `L640-645`):**
   - Spawns daemon thread `run_scheduler_loop()` (`scheduler.py:413-458`, polls `load_reminders()` every 5s, calls `trigger_notification()` -> `show_desktop_notification()`).
   - Calls `run_bridge_server()` (`L621-639`): `validate_server_tls_config(bridge_host)` + `build_server_ssl_context(cert_path, key_path)` (`core/config/tls_config.py`) -> binds `HTTPServer((bridge_host, 3001), BridgeHTTPHandler)` wrapped in TLS `>= 1.2`.
3. **Request Handling (`BridgeHTTPHandler`):**
   - `GET /api/sync/*` (`L179-181`) & `POST /api/sync/*` (`L343-345`): `proxy_request(3000)` -> `_bridge_https_urlopen()` (`validate_https_url` + `build_https_opener()` with `NoRedirectHTTPRedirectHandler` and `NEXUS_TLS_CA_CERT`).
   - `GET /api/scheduler/list`, `POST /api/scheduler/*`, `POST /scheduler/*`: Enforces `check_auth()` (`NEXUS_BRIDGE_SECRET` HMAC or `companion_token.validate_token()`) -> calls `scheduler.py` reminder CRUD.
   - `GET /pairing-code` (`L197-244`): Loopback-only (`127.0.0.1`/`localhost`/`::1`) + `SessionManager.validate_session` (bypassed to `nexus_admin` under `NEXUS_TEST_MODE=1`).
   - `POST /pair` (`L498-580`): Per-IP & per-code rate-limited -> `companion_token.register_token()`.
   - `GET /bridge-status` (`L269-274`), `GET /status` (`L277-321`, `check_auth()` + `is_ultron_online()` HTTPS ping to `3000`), `POST /start`/`/stop` (`410 Gone`, `L583-601`).

---

## 4. Full Filesystem Consumer Inventory

| Consumer | Current path source | Import-time side effect | Runtime read/write | Proposed isolated path (`NEXUS_TEST_MODE=1`) | Validation required |
|---|---|---|---|---|---|
| **Bridge Log** (`pc_bridge.py` & `scheduler.py`) | `../data/pc_bridge.log` | `os.makedirs(../data)` at `pc_bridge.py:43` & `scheduler.py:17` | Append on `log_event()` | `<TEST_ROOT>/logs/pc_bridge.log` (override: `NEXUS_BRIDGE_LOG_FILE`) | `resolve_test_contained_path`, reparse/canonical checks at init & write |
| **Bridge Legacy Trusted Devices** (`pc_bridge.py:27`) | `../data/trusted_phones.json` | `os.makedirs(../data)` at `L43` | `read_trusted_tokens` / `save_trusted_token` (unused by `/pair`) | Delegate to `companion_token.get_trusted_devices_file()` (`<TEST_ROOT>/trusted_phones.json`) | `resolve_test_contained_path(..., override_env_var="NEXUS_TRUSTED_DEVICES_FILE")` |
| **Reminders Store** (`scheduler.py:13`) | `../data/reminders.json` | `os.makedirs(../data)` at `L17` | `load_reminders()` / `save_reminders()` | `<TEST_ROOT>/reminders.json` (+ `.lock`, `.tmp.<pid>`) (override: `NEXUS_BRIDGE_REMINDERS_FILE`) | `resolve_test_contained_path` + atomic `os.replace` + lock |
| **Desktop Notification Temp PS1** (`scheduler.py:370`) | `os.environ.get('TEMP', '.')/ultron_notify_*.ps1` | None | Write `.ps1` + spawn `powershell` | **Disabled in `NEXUS_TEST_MODE=1`** (no OS `TEMP` write, no `powershell` spawn; if path helper called, `<TEST_ROOT>/tmp/`) | `is_test_mode()` guard before `open`/`Popen` |
| **Bridge Session Manager** (`pc_bridge.py:19`) | `SessionManager()` (`NEXUS_AUTH_DIR`) | Constructs singleton at import | `validate_session()` on `/pairing-code` | `<TEST_ROOT>/auth/sessions.db` via lazy `_get_session_manager()` | Fail closed if `NEXUS_AUTH_DIR` unset in test mode |
| **Bridge Companion Tokens** (`pc_bridge.py:17, 137, 558`) | `core.auth.companion_token` | None | `validate_token()`, `register_token()` | `<TEST_ROOT>/trusted_phones.json` | Already isolated via `companion_token.py` |
| **Bridge TLS Cert/Key/CA** (`pc_bridge.py:82, 625`) | `NEXUS_TLS_CERT`, `NEXUS_TLS_KEY`, `NEXUS_TLS_CA_CERT` | None | Read cert/key/CA at startup & proxy | `<TEST_ROOT>/tls/{server.crt,server.key,ca.crt}` | `validate_server_tls_config()` + `build_https_opener()` |
| **Bridge PID & Lock** *(New)* | None currently | None | None currently | `<TEST_ROOT>/nexus_bridge.pid` & `.lock` (override: `NEXUS_BRIDGE_PID_FILE`) | `resolve_test_contained_path` + exclusive OS lock |

---

## 5. Current Behavior and Concrete Defect for Each Finding
- **BRG-F1 & BRG-F2:** Importing `server.pc_bridge` or `server.scheduler` immediately creates `PROJECT_ROOT/data/` and binds `LOG_FILE` / `REMINDERS_FILE` / `TRUSTED_DEVICES_FILE` to `PROJECT_ROOT/data/` even when `NEXUS_TEST_MODE=1` and `NEXUS_TEST_DATA_DIR` are set.
- **BRG-F3:** `show_desktop_notification()` writes executable `.ps1` files to `%TEMP%` and launches `powershell.exe` asynchronously, bypassing `<TEST_ROOT>` containment.
- **BRG-F4:** Eager `SessionManager()` construction at `pc_bridge.py:19` freezes session DB resolution at import time instead of lazily resolving after environment setup.
- **BRG-F5:** Missing PID lock allows duplicate Bridge instances on port `3001`; `while True:` scheduler thread cannot be stopped cleanly on shutdown; `save_reminders()` truncates `reminders.json` in-place without lock or atomic `os.replace()`.
- **BRG-F6:** Plaintext 6-digit pairing codes are written to `pc_bridge.log`; `validate_deployment_bind(bridge_host)` is skipped; malformed `Content-Length` causes unhandled `ValueError`.

---

## 6. Exact Path-Isolation Design (Using `core/config/test_isolation.py`)
1. **Zero Import-Time Side Effects:** Remove top-level `os.makedirs(...)` from both `server/pc_bridge.py:43` and `server/scheduler.py:17`, and replace top-level `_bridge_session_manager = SessionManager()` (`pc_bridge.py:19`) with a lazy thread-safe `_get_session_manager()` accessor.
2. **Unified Path Resolvers + Immutable Test Boundary:**
   - Add `_resolve_bridge_log_file()` (shared or mirrored cleanly in `scheduler.py` / `pc_bridge.py`) and `_resolve_reminders_file()` using `resolve_path_for_mode()` / `resolve_test_contained_path()`:
     - Production (`NEXUS_TEST_MODE != "1"`): `PROJECT_ROOT/data/pc_bridge.log` and `PROJECT_ROOT/data/reminders.json` (preserving normal behavior).
     - Test mode (`NEXUS_TEST_MODE == "1"`): `<TEST_ROOT>/logs/pc_bridge.log` (`NEXUS_BRIDGE_LOG_FILE` optional override) and `<TEST_ROOT>/reminders.json` (`NEXUS_BRIDGE_REMINDERS_FILE` optional override), validated with `auxiliary_suffixes=(".lock", ".tmp")` and component-wise reparse/symlink rejection.
   - Freeze resolved test-mode state (`_frozen_in_test_mode`, `_frozen_test_root`) under `threading.Lock()` on first Bridge/Scheduler write (matching `core/logger/logger.py` pattern): post-init mutation of `NEXUS_TEST_MODE` or `NEXUS_TEST_DATA_DIR` must fail closed (`RuntimeError`).
   - Replace `read_trusted_tokens()` / `save_trusted_token()` usage of `TRUSTED_DEVICES_FILE` (`pc_bridge.py:27, 62-79`) with `companion_token.get_trusted_devices_file()` (or remove legacy `../data/trusted_phones.json` constant so no path points to `PROJECT_ROOT/data` in test mode).
   - Guard `show_desktop_notification()` (`scheduler.py:351`) with `if is_test_mode(): log_event("NOTIFICATION_SUPPRESSED", ...); return`.

---

## 7. PID/Lock and Lifecycle Design
- **Bridge PID & Lock (`server/pc_bridge.py`):**
  - Mirror `core/utils/startup_validator.py`'s `acquire_pid_file` / `remove_pid_file` contract (without modifying `startup_validator.py` unless needed—use `resolve_test_contained_path("nexus_bridge.pid", "NEXUS_BRIDGE_PID_FILE", auxiliary_suffixes=(".lock",))` in test mode, or `PROJECT_ROOT/data/nexus_bridge.pid` in prod mode).
  - Acquire OS-level exclusive lock (`msvcrt.locking` at offset 0 on Windows, `fcntl.flock` on POSIX) before binding port `3001`. Fail closed if another Bridge instance holds the lock or if PID record schema is malformed/escaping `<TEST_ROOT>`.
  - Release PID/lock only if owned by current PID/instance in `finally:` on shutdown.
- **Scheduler Lifecycle (`server/scheduler.py` & `server/pc_bridge.py`):**
  - Pass a `stop_event: Optional[threading.Event] = None` to `run_scheduler_loop(stop_event=None)` using `stop_event.wait(5)` instead of `time.sleep(5)`.
  - Protect `load_reminders()` / `save_reminders()` with a `threading.Lock()` + atomic write-to-`.tmp` + `os.replace()`.
  - On `run_bridge_server()` exit (`KeyboardInterrupt` or `httpd.shutdown()`), set `stop_event.set()`, `t.join(timeout=5.0)`, `httpd.server_close()`, and release the Bridge PID/lock.

---

## 8. TLS, Proxy, Network, and Authentication Requirements
- **Server TLS (`pc_bridge.py:621-630`):** Call `validate_deployment_bind(bridge_host)` before `validate_server_tls_config(bridge_host)` and `build_server_ssl_context(cert_path, key_path)` (`TLS >= 1.2`). Reject missing/invalid TLS config fail-closed.
- **Proxy (`pc_bridge.py:140-175`):** Keep `_bridge_https_urlopen()` (`validate_https_url` + `build_https_opener()` with `NoRedirectHTTPRedirectHandler` and `NEXUS_TLS_CA_CERT`). Add safe `_read_json_body()` helper handling missing/negative/non-integer `Content-Length` (`400 Bad Request`). Sanitize proxy error responses so no internal exception details or tokens leak.
- **Loopback / Non-Egress in Test Mode:** Default `NEXUS_BRIDGE_HOST=127.0.0.1`; Bridge makes zero external provider calls (only local HTTPS to `https://127.0.0.1:3000`).
- **Secret Handling:** Redact pairing codes in `log_event()` (`L238, L576` -> log code length/masked or event without raw 6-digit code). Preserve `/pairing-code` test-mode bypass warning (never cite as production auth evidence).

---

## 9. Concurrency and Shutdown Requirements
- Consider `ThreadingHTTPServer` (or document `HTTPServer` single-threaded behavior) with `daemon_threads = True` and `allow_reuse_address = True`.
- All shared state (`_pairing_lock`, `_scheduler_file_lock`, `_bridge_path_lock`) must be acquired without lock-order cycles.
- Shutdown must stop `httpd`, signal `stop_event`, join scheduler thread, and remove owned Bridge PID file cleanly.

---

## 10. Exact Production Source-File Allowlist (For Future Remediation Authorization)
Only these **2** existing production files require modification:
1. `server/pc_bridge.py`
2. `server/scheduler.py`

*(No changes to `server/server.py`, `core/config/test_isolation.py`, `core/config/tls_config.py`, `core/auth/*`, or `server/blueprints/*` are required.)*

---

## 11. Exact Test-File Allowlist (For Future Remediation Authorization)
Create exactly **1** new focused test file:
1. `tests/test_phase9_gate2_bridge_isolation.py`

---

## 12. Required Focused Test Cases (`tests/test_phase9_gate2_bridge_isolation.py`)
1. **Import-time non-mutation:** Fresh subprocess import of `server.pc_bridge` and `server.scheduler` under `NEXUS_TEST_MODE=1` creates zero files/dirs in `PROJECT_ROOT/data/`.
2. **Path containment & escape rejection:** `pc_bridge` log, `reminders.json`, `trusted_phones.json`, and Bridge PID/lock resolve inside `<TEST_ROOT>`; traversal/`..`/UNC/junction overrides fail closed (`RuntimeError`).
3. **Post-init env mutation fail-closed:** Changing `NEXUS_TEST_MODE` or `NEXUS_TEST_DATA_DIR` after first Bridge/scheduler write raises `RuntimeError`.
4. **Notification suppression in test mode:** `show_desktop_notification()` writes nothing to OS `TEMP` and does not call `subprocess.Popen`.
5. **PID lock contention & cleanup:** Second Bridge instance fails closed; owner shutdown removes PID file cleanly.
6. **Secret redaction & malformed `Content-Length`:** Pairing logs contain no raw 6-digit code; invalid `Content-Length` returns `400`.
7. **Scheduler clean stop:** `stop_event.set()` terminates `run_scheduler_loop()` promptly.

---

## 13. Required Dual-Listener Runtime Verification Matrix (Future Authorization)
1. **Bridge Startup & Isolation:** `python -m server.pc_bridge` on `https://127.0.0.1:3001` alongside API on `https://127.0.0.1:3000`, all writes inside `<TEST_ROOT>`, zero writes in `PROJECT_ROOT/data/`.
2. **`BRG-01`–`BRG-05` & TLS:**
   - `GET /bridge-status` (`200`), `POST /pair` (valid `200`, bad code `400`, rate limit `429`), `GET /status` (`401` unauth, `200` Bearer), `GET/POST /api/scheduler/*` (`401` unauth, `200` Bearer, `reminders.json` written in `<TEST_ROOT>`), `POST /start` & `/stop` (`410`).
   - Bridge-to-API HTTPS proxy (`/api/sync/*` `3001 -> 3000` validating `3000` cert via `NEXUS_TLS_CA_CERT`).
   - Bridge TLS: IP/DNS SAN (`TLS >= 1.2`), untrusted CA rejection, SAN mismatch rejection, `< TLS 1.2` downgrade rejection, HTTP cleartext rejection.
3. **Graceful Shutdown:** Both Bridge (`3001`) and API (`3000`) stop cleanly; scheduler thread exits; ports `3000`, `3001`, `55432` free.

---

## 14. Explicit Exclusions and Pending Owner Decisions
- **Excluded:** `server/phone_companion.html` (**OD-2**), `server/blueprints/research.py` (`/api/tavily/updates`, **Decision B** pending), Android accessibility files (**Decision C** pending), `ALLOWED_ORIGINS` (**OD-3** pending), Cheroot/Tier 5 (**OD-5** deferred).
- **Dependency Note:** Bridge does not proxy `/api/tavily/updates`; **Decision B** and **Decision C** do not block Bridge isolation remediation.

---

## 15. Implementation Order (When Authorized)
1. Remediate `server/scheduler.py` (lazy/contained `REMINDERS_FILE` & `LOG_FILE`, atomic/locked `save_reminders`, `show_desktop_notification` test-mode guard, `stop_event` in `run_scheduler_loop`).
2. Remediate `server/pc_bridge.py` (remove import-time `os.makedirs` & eager `SessionManager()`, lazy/contained `LOG_FILE` & `companion_token` delegation, Bridge PID/lock lifecycle, `validate_deployment_bind`, safe `Content-Length`, redacted pairing logs, clean shutdown).
3. Create and run `tests/test_phase9_gate2_bridge_isolation.py`.
4. Perform independent read-only audit of Bridge remediation.
5. Execute separately authorized dual-listener (`3000` + `3001`) isolated runtime verification.

---

## 16. Acceptance Criteria and Stop Conditions
- **Acceptance Criteria:** Zero `PROJECT_ROOT/data/` side effects on import or runtime; all `tests/test_phase9_gate2_bridge_isolation.py` tests pass; independent audit passes; live dual-listener (`3000` + `3001`) runtime verification (`BRG-01`–`BRG-05` + TLS) passes.
- **Stop Conditions:** Any write escaping `<TEST_ROOT>`, any `.env`/canonical `data/` access, any `powershell`/OS `TEMP` execution in test mode, any TLS/auth bypass, or any edit outside the 2-file allowlist.
