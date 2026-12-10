# NEXUS — Phase 9 Gate 1: Post-Implementation Security & Acceptance Audit

**Verdict:** `GATE 1 — NOT READY; REMEDIATION REQUIRED`

---

## 1. Initial and Final Git Baseline

- **Repository:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Branch:** `rc1-readiness-assessment`
- **HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Gate 1 Working-Tree Status:**
  - `M server/blueprints/sync.py`
  - `M server/pc_bridge.py`
  - `M server/server.py`
  - `?? core/auth/companion_token.py`
  - `?? core/config/tls_config.py`
  - `?? scripts/provision_local_tls.py`
  - `?? tests/test_phase9_gate1_tls_and_tokens.py`
  - `?? NEXUS_PHASE9_GATE1_POST_IMPLEMENTATION_ACCEPTANCE_AUDIT.md` (created by this audit)
- Zero source/test edits, zero test runs, zero `.env`/datastore accesses, and zero Git mutations were performed.

---

## 2. Independent Review of All Seven Authorized Files

1. **`core/config/tls_config.py`:** Enforces TLS >= 1.2, cert parsing, validity window, and SAN matching when TLS is enabled or `bind_host` is non-loopback (`L57-L94`). **Defect:** Line `L57` (`must_use_tls = bool(require_tls) or is_tls_enabled() or not is_loopback_host(bind_host)`) allows loopback (`127.0.0.1`) to run in HTTP mode when `NEXUS_TLS_ENABLED` is unset or `0`.
2. **`scripts/provision_local_tls.py`:** Generates RSA-2048 CA (`SubjectKeyIdentifier`) and SAN leaf cert (`SubjectKeyIdentifier`, `AuthorityKeyIdentifier`, `SERVER_AUTH`), supports `--renew-leaf` preserving CA identity, restricts `.key` ACLs via `icacls` (failing closed by unlinking on failure, `L24-L48`), and returns only public CA path + SHA-256 fingerprint. **Pass.**
3. **`core/auth/companion_token.py`:** Fails closed in `NEXUS_TEST_MODE=1` without isolated path (`L36-L46`), recognizes `NEXUS_TRUSTED_DEVICES_FILE`, `NEXUS_TEST_DATA_DIR`, and `NEXUS_AUTH_DIR`, sets `expires_at` (`L121`), and fails closed (rejecting and removing) tokens with missing, malformed, or expired `expires_at` (`L145-L162`). **Pass.**
4. **`server/server.py`:** Calls `validate_server_tls_config(NEXUS_HOST)` (`L1692`) and passes `ssl_context` to `app.run(...)` (`L1704`). **Defects:** (a) Permits HTTP on `127.0.0.1` when `NEXUS_TLS_ENABLED` is unset/`0`; (b) continues using Werkzeug's built-in development server (`app.run(...)`) even for LAN-facing binds.
5. **`server/pc_bridge.py`:** `check_auth()` delegates Priority 2 to `companion_token.validate_token(token)` (`L129-L130`), and `run_bridge_server()` validates TLS for `NEXUS_BRIDGE_HOST` and wraps `httpd.socket` (`L613-L624`). **Defects:** (a) Permits HTTP on `127.0.0.1` when `NEXUS_TLS_ENABLED` is unset/`0`; (b) internal `is_ultron_online()` (`L85`) and `notify_node_phone_state()` (`L604`) still hardcode `http://127.0.0.1:3000/...`.
6. **`server/blueprints/sync.py`:** `/api/sync/revoke-token` (`L168-L197`) enforces `@require_authenticated_principal`, rejects unauthenticated `401`, blocks cross-device companion revocation (`403`), and passes `request.current_user` to `companion_token.revoke_token()`. **Pass.**
7. **`tests/test_phase9_gate1_tls_and_tokens.py`:** Verified `test_01`–`test_05` cover provisioning/ACLs/renewal, `tls_config` fail-closed checks, `ssl.MemoryBIO` handshake, token expiry/isolation, and cross-process revocation. **Limitation:** `test_03` uses `ssl.MemoryBIO` (no real TCP listener test) and `DatastoreProtectionHarness` does not itself guard `data/trusted_phones.json` (checked separately in `setUpClass`/`tearDownClass`).

---

## 3. HTTPS-Only Invariant Verdict — **FAIL (REMEDIATION REQUIRED)**

- **Loopback HTTP Exception Remains:** Under `core/config/tls_config.py:57` (`must_use_tls = bool(require_tls) or is_tls_enabled() or not is_loopback_host(bind_host)`), both `server/server.py:1692` and `server/pc_bridge.py:613` start in plain **HTTP** mode on `127.0.0.1` whenever `NEXUS_TLS_ENABLED` is unset or `"0"`.
- **Internal Plaintext Calls:** `pc_bridge.py:85` (`is_ultron_online`) and `pc_bridge.py:604` (`notify_node_phone_state`) hardcode `http://127.0.0.1:3000/...`.
- **Expired/Invalid/SAN-Mismatched Certs:** Fail closed via `TlsConfigurationError` when TLS is active (`tls_config.py:62-94`).
- **Redirects:** Server-side redirects are not emitted on API/bridge JSON endpoints; client-side `followRedirects=false` enforcement belongs to Gate 2.

---

## 4. Werkzeug Deployment Safety Verdict — **DEPLOYMENT BLOCKER**

- `server/server.py:1704` still invokes Werkzeug's development server (`app.run(..., debug=False, threaded=True)`). `waitress` is not installed; no production WSGI server or reverse proxy is configured.
- Enabling `ssl_context` on `app.run()` does **not** make Werkzeug production-safe for LAN-facing exposure. Non-loopback LAN exposure of Werkzeug must either be replaced by a production WSGI server (e.g., Waitress behind a TLS terminator or TLS-capable WSGI) or explicitly accepted as a workstation-only personal-assistant limitation by the owner.

---

## 5. Actual TCP Listener Verification Limitations

- `test_03` (`tests/test_phase9_gate1_tls_and_tokens.py:146-191`) verified `build_server_ssl_context()` + `ssl.create_default_context(cafile=...)` over `ssl.MemoryBIO` (proving X.509 chain validation, untrusted CA rejection, and SAN hostname mismatch rejection).
- Actual TCP socket binding and HTTP-over-TLS request/response handling in `app.run(ssl_context=...)` (`server/server.py:1704`) and `HTTPServer` wrapped socket (`server/pc_bridge.py:620`) remain **unverified at runtime** due to Windows sandbox `WinError 10013` socket restrictions.

---

## 6. Token, Revocation & Test Isolation Verdicts — **PASS (WITH MINOR GUARD NOTE)**

- **Token Lifecycle & Revocation:** Legacy/malformed/expired tokens fail closed (`companion_token.py:145-162`); API and bridge share `companion_token.validate_token()`; `/api/sync/revoke-token` enforces `@require_authenticated_principal`, rejects `401`, blocks cross-device companion revocation (`403`), and enforces owner-only revocation (`sync.py:168-197`).
- **Test Isolation:** `NEXUS_TEST_MODE=1` without isolated storage raises `RuntimeError` (`companion_token.py:42-45`); `NEXUS_AUTH_DIR` and `NEXUS_TRUSTED_DEVICES_FILE` resolve consistently. `data/trusted_phones.json` is protected in `test_phase9_gate1_tls_and_tokens.py` via `NEXUS_TRUSTED_DEVICES_FILE` redirection + pre/post SHA-256 check, though `tests/datastore_guard.py` itself does not list `data/trusted_phones.json`.

---

## 7. CA Private-Key Protection Verdict — **PASS**

- `scripts/provision_local_tls.py` keeps `.key` files on PC, enforces `icacls` owner-only ACLs (deleting the key and raising `RuntimeError` on failure, `L24-L48`), never logs/returns private keys, and preserves CA identity during `--renew-leaf`.

---

## 8. Explicit Remediation Required Before Gate 1 Closure

1. **Enforce HTTPS-Only on Loopback (or Require Explicit Owner Waiver):** Update `core/config/tls_config.py:57` (and/or pass `require_tls=True` from `server/server.py:1692` and `server/pc_bridge.py:613`, plus `https://` in `pc_bridge.py:85,604`) if *"no HTTP exception for loopback"* applies to all server startups (note: `NEXUS_TEST_MODE=1` `app.test_client()` does not call `app.run()`, so Flask unit tests remain unaffected).
2. **Resolve Werkzeug LAN Deployment Blocker:** Either authorize a production WSGI server (e.g., Waitress + TLS proxy) or formally record an owner-accepted limitation restricting LAN TLS to trusted private LAN personal-assistant use.
3. **Optional Isolation Hardening:** Add `data/trusted_phones.json` to `tests/datastore_guard.py` in a future test-guard update, and run one out-of-sandbox TCP HTTPS listener smoke test when owner authorizes.

Stopping here. Do not close Gate 1, authorize Gate 2, or approve production deployment.
