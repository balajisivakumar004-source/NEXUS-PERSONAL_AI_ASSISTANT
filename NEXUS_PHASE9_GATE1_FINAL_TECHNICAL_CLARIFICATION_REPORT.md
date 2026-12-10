# NEXUS — Phase 9 Gate 1: Final Technical Clarification Report

**Verdict:** `GATE 1 — READY FOR OWNER AUTHORIZATION`

---

## 1. Verified Git Baseline (Before & After Audit)

- **Repository:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Branch:** `rc1-readiness-assessment`
- **HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Pre-Audit Working-Tree Status (Relevant Paths):**
  - `M server/pc_bridge.py`
  - `M tests/datastore_guard.py`
  - `M ultron_hud.html`
  - `?? NEXUS_PHASE8_SCOPE_A_CLOSURE_REPORT.md`
  - `?? core/auth/companion_token.py`
- **Post-Audit Addition:** `?? NEXUS_PHASE9_GATE1_FINAL_TECHNICAL_CLARIFICATION_REPORT.md` (zero existing files modified; zero Git mutations performed).

---

## 2. Deployment Architecture & TLS Compatibility Findings

- **Main API Server (`server/server.py`):**
  - Line [server/server.py#L1692-L1697](file:///C:/Users/balaj/Downloads/NEXUS_project/server/server.py#L1692-L1697) runs **Werkzeug's built-in development server** (`app.run(host=NEXUS_HOST, port=PORT, debug=False, threaded=True)`) using `werkzeug 3.1.9` and `flask 3.1.3`. **`waitress` is not installed.**
  - `validate_host` ([server/server.py#L637](file:///C:/Users/balaj/Downloads/NEXUS_project/server/server.py#L637)) resolves `NEXUS_HOST` (default `127.0.0.1`).
- **Companion Bridge (`server/pc_bridge.py`):**
  - Line [server/pc_bridge.py#L614-L615](file:///C:/Users/balaj/Downloads/NEXUS_project/server/pc_bridge.py#L614-L615) runs stdlib `http.server.HTTPServer(('127.0.0.1', BRIDGE_PORT), BridgeHTTPHandler)` on port `3001`.
- **TLS Library Availability:** `cryptography 50.0.1` is installed in the active Python environment, enabling local X.509 Root CA and SAN leaf certificate generation in Python without external OpenSSL binaries.
- **Compatibility:** Both Werkzeug `app.run(..., ssl_context=ssl_ctx, threaded=True)` and `HTTPServer` wrapped with `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)` support TLS 1.2+ and threaded request handling for local/LAN personal-assistant operation.

---

## 3. Development Server vs. Production Server Assessment

| Mode | Bind Address | Transport & Auth Posture | Assessment |
|---|---|---|---|
| **Local Loopback Dev** | `127.0.0.1` | Werkzeug / `HTTPServer` on loopback; optional TLS; `local_dev_bypass` strictly loopback-only (`dev_bypass.py:120`). | Safe for local workstation use. |
| **LAN Companion Mode** | Specific LAN IP (opt-in) | **Mandatory TLS** (`ssl.SSLContext` TLS 1.2+); `local_dev_bypass` automatically rejected (`DEV_BYPASS_NON_LOOPBACK_BIND_REJECTED`, `dev_bypass.py:120-121`). | Acceptable for trusted private LAN when fail-closed TLS is enforced; Werkzeug warning remains a known dev-server limitation. |
| **Production / Untrusted Network** | Public / shared interface | Do **not** expose Werkzeug `app.run()` directly; terminate TLS via a production WSGI/reverse proxy (e.g., Waitress + Caddy/Nginx). | Out of Gate 1 scope; documented as production deployment requirement. |

---

## 4. Fail-Closed Startup & LAN Exposure Requirements

`core/config/tls_config.py`, `server/server.py`, and `server/pc_bridge.py` must enforce:
1. **No HTTP Fallback:** When TLS is enabled or when binding to any non-loopback address (`host not in ("127.0.0.1", "localhost", "::1")`), missing, unreadable, expired, or SAN-mismatched certificates/keys must **fail closed on startup** (raise/exit non-zero).
2. **LAN Exposure Guard:** `app.run(ssl_context=...)` and `BridgeHTTPHandler` must reject non-loopback binding unless `NEXUS_TLS_CERT` and `NEXUS_TLS_KEY` validate cleanly against the configured bind host/SANs.

---

## 5. Legacy Token Migration & Re-Pairing Requirements (`core/auth/companion_token.py`)

- **Current Defect ([companion_token.py#L103-L148](file:///C:/Users/balaj/Downloads/NEXUS_project/core/auth/companion_token.py#L103-L148)):** Tokens have no `expires_at` field and remain valid indefinitely; legacy list tokens (`L51-L69`) have `owner: None` and `created_at: 0`.
- **Required Fail-Closed Contract:**
  - `register_token()` must persist `expires_at = created_at + ttl_seconds` (bounded default, e.g., `30 * 86400`, configurable via `NEXUS_COMPANION_TOKEN_TTL_SECONDS`).
  - `validate_token()` must **fail closed** (reject and prune/ignore) when `expires_at` is missing, non-numeric/malformed, or `time.time() >= expires_at`. No indefinite-validity fallback is permitted.
  - **Existing Android Re-Pairing UX:** Legacy tokens without `expires_at` will receive HTTP `401` on next request; Gate 2 Android (`ultron_companion`) clears the rejected token from secure storage and navigates to `/pairing` with an explicit re-pairing prompt.

---

## 6. Test Environment Variable Recognition & Storage Isolation

| Variable | Current Recognition & Isolation Finding | Required Gate 1 Fix |
|---|---|---|
| `NEXUS_TEST_MODE` | Checked by `SessionManager` (`session_manager.py:42`) and `companion_token.py:32`, **but `companion_token.get_trusted_devices_file()` silently falls back to `data/trusted_phones.json` if `NEXUS_TEST_DATA_DIR` / `NEXUS_TRUSTED_DEVICES_FILE` are unset!** | Fail closed (`raise RuntimeError`) in `companion_token.get_trusted_devices_file()` if `NEXUS_TEST_MODE == "1"` without `NEXUS_TRUSTED_DEVICES_FILE`, `NEXUS_TEST_DATA_DIR`, or `NEXUS_AUTH_DIR`. |
| `NEXUS_AUTH_DIR` | Redirected by `DatastoreProtectionHarness` (`tests/datastore_guard.py:806`) and used by `SessionManager` / `CredentialStore`, **ignored by `companion_token.py:27-36`**. | Add `NEXUS_AUTH_DIR` fallback (`Path(auth_dir) / "trusted_phones.json"`) in `companion_token.get_trusted_devices_file()`. |
| `NEXUS_TRUSTED_DEVICES_FILE` | Recognized by `companion_token.py:29-31`, **ignored by `server/pc_bridge.py:27,62-79`** (`TRUSTED_DEVICES_FILE` hardcoded to `data/trusted_phones.json`). | Remove `pc_bridge.py` direct `TRUSTED_DEVICES_FILE` reads/writes; route `check_auth()` through `companion_token.validate_token()`. |
| `FREE_ONLY_MODE` | Enforced in research/LLM providers; unaffected by Gate 1 TLS/token work. | Preserve `FREE_ONLY_MODE=true`. |

- **`DatastoreProtectionHarness` Gap:** [tests/datastore_guard.py#L56-L70](file:///C:/Users/balaj/Downloads/NEXUS_project/tests/datastore_guard.py#L56-L70) guards `data/auth/user_credentials.json` and `data/auth/sessions.db`, **but does not list `data/trusted_phones.json`**. Redirecting `NEXUS_TRUSTED_DEVICES_FILE` (and fixing `companion_token.py` + `pc_bridge.py` to fail closed under `NEXUS_TEST_MODE=1`) guarantees zero production `data/trusted_phones.json` access.

---

## 7. CA Private-Key Protection Assessment

- **Storage & Git Exclusion:** Store `nexus-ca.key` and `nexus-server.key` strictly on the PC (e.g., `data/tls/`, excluded from Git and never placed inside `ultron_companion/`).
- **Windows ACL Enforcement:** `scripts/provision_local_tls.py` must restrict private-key file permissions via `icacls <key_path> /inheritance:r /grant:r "<owner_sid_or_user>:(R,W)"` (failing closed if ACL hardening fails).
- **Zero Key Exposure:** Never log private keys, never serve `.key` files over HTTP/HTTPS, and transfer **only** `nexus-ca.crt` (public cert) + its SHA-256 fingerprint to Android.
- **Renewal:** Renewing `nexus-server.crt` preserves the existing `nexus-ca.crt` identity; CA rotation requires explicit re-provisioning.

---

## 8. Remaining Assumptions / Limitations
- Werkzeug (`app.run(ssl_context=...)`) remains a single-node personal-assistant server, not a multi-worker production WSGI/reverse-proxy stack.
- `DatastoreProtectionHarness` in `tests/datastore_guard.py` is not modified in Gate 1; `tests/test_phase9_gate1_tls_and_tokens.py` will explicitly set `NEXUS_TRUSTED_DEVICES_FILE` + `NEXUS_AUTH_DIR` inside `tempfile.TemporaryDirectory()` alongside `DatastoreProtectionHarness`.

---

## 9. Verdict

**`GATE 1 — READY FOR OWNER AUTHORIZATION`**

Stopping here and awaiting explicit owner authorization before beginning Gate 1 implementation or testing.
