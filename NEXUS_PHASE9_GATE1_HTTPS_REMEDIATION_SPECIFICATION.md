# NEXUS — Phase 9 Gate 1: HTTPS-Only & Deployment Safety Remediation Specification

**Verdict:** `REMEDIATION SPECIFICATION — READY FOR OWNER REVIEW`

---

## 1. Verified Git Baseline

- **Repository:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Branch:** `rc1-readiness-assessment`
- **HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Working-Tree Status (Relevant Paths):**
  - `M server/blueprints/sync.py`
  - `M server/pc_bridge.py`
  - `M server/server.py`
  - `?? core/auth/companion_token.py`
  - `?? core/config/tls_config.py`
  - `?? scripts/provision_local_tls.py`
  - `?? tests/test_phase9_gate1_tls_and_tokens.py`
  - `?? NEXUS_PHASE9_GATE1_HTTPS_REMEDIATION_SPECIFICATION.md` (this specification)
- Zero existing files modified; zero tests, installations, `.env` reads, datastore accesses, or Git mutations performed.

---

## 2. Root Cause of Each Blocker

1. **Loopback HTTP Permitted (`core/config/tls_config.py:57`):**
   `must_use_tls = bool(require_tls) or is_tls_enabled() or not is_loopback_host(bind_host)` returns `None` on `127.0.0.1` when `NEXUS_TLS_ENABLED` is unset or `0`, allowing both `server/server.py:1692` and `server/pc_bridge.py:613` to start in plain HTTP.
2. **Hardcoded `http://` Paths in `server/pc_bridge.py`:**
   - `L85` (`is_ultron_online`): `http://127.0.0.1:{ULTRON_PORT}/api/settings`
   - `L101` (`end_headers` CORS): `http://localhost:3000`, `http://127.0.0.1:3000`, etc.
   - `L143-L147` (internal proxy): `http://127.0.0.1:{target_port}{self.path}` (also logs `headers` containing `Authorization` at `L144` and uses default `urllib.request.urlopen` which follows redirects).
   - `L600` (`notify_node_phone_state`): `http://127.0.0.1:{ULTRON_PORT}/api/phone/bridge-state`
3. **Werkzeug Development Server (`server/server.py:1704`):**
   `app.run(...)` runs Werkzeug's development server for both loopback and LAN binds; `waitress` and `cheroot` are not installed.
4. **TCP Listener Runtime Verification Gap:**
   `test_03` used `ssl.MemoryBIO` because Windows sandbox blocks TCP `127.0.0.1` test sockets (`WinError 10013`).

---

## 3. Exact Remediation Design

### A. HTTPS-Only Enforcement (No Loopback Exception)
- **`core/config/tls_config.py`:**
  - Change `validate_server_tls_config(bind_host)` so TLS is **always mandatory** (`NEXUS_TLS_ENABLED=0` or missing `NEXUS_TLS_CERT`/`NEXUS_TLS_KEY` raises `TlsConfigurationError` on both loopback and non-loopback binds).
  - Add `build_client_ssl_context(ca_cert_path)` (standard `ssl.create_default_context(cafile=...)`, TLS >= 1.2, strict hostname & cert verification—never `CERT_NONE`).
  - Add `validate_https_url(url)` and a non-redirecting `NoRedirectHTTPRedirectHandler(urllib.request.HTTPRedirectHandler)` that rejects any `3xx` redirect (preventing HTTPS-to-HTTP downgrade or bearer leakage).
- **`server/server.py`:**
  - Always require `validate_server_tls_config(NEXUS_HOST)` and pass `ssl_context=build_server_ssl_context(*tls_pair)` (never start plain HTTP).
- **`server/pc_bridge.py`:**
  - Always require `validate_server_tls_config(bridge_host)` and wrap `httpd.socket` with `build_server_ssl_context(*tls_pair)`.
  - Replace all `http://` URLs (`L85`, `L143`, `L600`) with validated `https://` URLs using `build_client_ssl_context` + `NoRedirectHTTPRedirectHandler`.
  - Update `L101` CORS allowlist to `https://` origins.
  - Redact `Authorization` header from `L144` `[PROXY LOG]`.

### B. Development vs. Production Deployment Architecture
- **Deployment Mode Contract (`NEXUS_DEPLOYMENT_MODE`, default `development`):**
  - **`development` mode:** Permits Werkzeug `app.run(ssl_context=..., threaded=True)` **strictly on loopback (`127.0.0.1` / `localhost` / `::1`)**. Any non-loopback `NEXUS_HOST` in `development` mode must **fail closed** on startup.
  - **`production` mode (required for LAN-facing service):** Must **not** use Werkzeug `app.run()`. Use **`cheroot` (`cheroot.wsgi.Server` + `cheroot.ssl.builtin.BuiltinSSLAdapter`)**, which is pure-Python, Windows-compatible, multi-threaded, and natively supports TLS (`ssl.SSLContext`) for Flask WSGI without needing an external reverse proxy. If `cheroot` or valid TLS config is unavailable in `production` mode, fail closed on startup.

---

## 4. Exact File Allowlist & Dependency Requirements

| Category | Exact Path | Purpose / Change |
|---|---|---|
| **Prod (Existing)** | `core/config/tls_config.py` | Mandatory TLS (remove loopback HTTP exemption), client CA `SSLContext`, `validate_https_url`, non-redirecting handler, deployment-mode/loopback guard. |
| **Prod (Existing)** | `server/server.py` | Enforce mandatory TLS + `development` (loopback-only Werkzeug) vs `production` (`cheroot` WSGI + TLS, fail closed if missing). |
| **Prod (Existing)** | `server/pc_bridge.py` | Mandatory TLS on `run_bridge_server()`, convert `L85`/`L143`/`L600` to `https://` with CA verification & no-redirect opener, `https://` CORS (`L101`), redact `Authorization` log (`L144`). |
| **Config / Deps** | `requirements.txt` *(if dependency pinning desired)* | Add `cheroot>=10.0.0` (owner-authorized dependency install required; `waitress` does not provide native TLS without an external proxy). |
| **Test (Existing)** | `tests/test_phase9_gate1_tls_and_tokens.py` | Add unit tests for loopback HTTP rejection, non-loopback Werkzeug rejection in `development` mode, `production` fail-closed without `cheroot`/TLS, no hardcoded `http://` in `pc_bridge.py`, redirect downgrade rejection, and preserved token/revocation/CA tests. |

*(Existing passing `core/auth/companion_token.py`, `scripts/provision_local_tls.py`, and `server/blueprints/sync.py` remain unchanged.)*

---

## 5. Test & Verification Strategy
- **Unit & Source Checks (Runnable in sandbox):**
  - `validate_server_tls_config("127.0.0.1")` raises `TlsConfigurationError` without TLS certs.
  - Non-loopback bind in `development` mode fails closed; `production` mode without `cheroot` or TLS fails closed.
  - Static/AST check verifying zero `http://` URLs remain in `server/pc_bridge.py`.
  - `NoRedirectHTTPRedirectHandler` rejects `301`/`302` downgrade attempts; `validate_https_url` rejects `http://`.
  - Preserve all 5 existing Gate 1 token/expiry/revocation/ACL/handshake tests.
- **Runtime TCP Verification (Requires out-of-sandbox execution):**
  - Actual TCP HTTPS requests against `server/server.py` (`3000`) and `server/pc_bridge.py` (`3001`) remain **NOT VERIFIED** inside the Windows sandbox (`WinError 10013`) and require an explicit out-of-sandbox verification run (`BypassSandbox: true` or host terminal) before claiming TCP listener completion.

---

## 6. Remaining Limitations
- Production WSGI (`cheroot`) requires explicit owner authorization to install the `cheroot` package.
- Live TCP HTTPS listener verification requires running outside the Windows sandbox.

**Verdict:** `REMEDIATION SPECIFICATION — READY FOR OWNER REVIEW`

Stopping here and awaiting explicit owner authorization.
