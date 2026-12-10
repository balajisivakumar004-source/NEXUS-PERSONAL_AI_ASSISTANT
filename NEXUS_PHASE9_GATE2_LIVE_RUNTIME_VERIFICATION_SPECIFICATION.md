# NEXUS — PHASE 9 GATE 2
# LIVE ANDROID RUNTIME VERIFICATION SPECIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Authoritative Implementation Spec:** `NEXUS_PHASE9_GATE2_FINAL_IMPLEMENTATION_SPECIFICATION.md`  
**Owner Decisions:** `NEXUS_PHASE9_GATE2_OWNER_DECISION_RECORD.md`  
**Gate 1 Acceptance Record:** `NEXUS_PHASE9_GATE1_OWNER_ACCEPTANCE_RECORD.md`  
**Debug APK Artifact:** `ultron_companion/build/app/outputs/flutter-apk/app-debug.apk`  
**Recorded APK SHA-256:** `634a384b6fe92eae0a3339c495dcbf5eeb7802e0b22e436fedd660de7d51cbe4`  
**Status:** `READY FOR SEPARATE OWNER AUTHORIZATION — RUNTIME VERIFICATION NOT EXECUTED`

---

## 1. Purpose and Scope

This specification defines the mandatory live Android-to-PC runtime verification required before Phase 9 Gate 2 can be considered for owner acceptance.

It covers end-to-end verification of:
1. Debug APK integrity, installation, and startup on an Android device or emulator.
2. Secure pairing and Android Keystore-backed credential storage (`flutter_secure_storage`).
3. Private Root CA PEM onboarding (`x509_plus: 1.0.0` + 5 caller-side safeguards) and independent out-of-band SHA-256 fingerprint confirmation.
4. Live HTTPS connectivity to the NEXUS API on port `3000` (`server/server.py`).
5. Live HTTPS connectivity to the Companion Bridge on port `3001` (`server/pc_bridge.py`) **only after Bridge path isolation is remediated and proven**.
6. Live Android BoringSSL certificate-chain and hostname verification via `SecurityContext(withTrustedRoots: false)` (`TLS >= 1.2`).
7. Live DNS SAN and IP SAN validation (positive and negative cases).
8. HTTP cleartext and redirect rejection (`RedirectBlockedException`, `InsecureTransportException`).
9. Bearer-token authentication, `401` handling, token revocation, and safe re-pairing.
10. Bridge HTTPS proxy behavior (`pc_bridge.py` -> `server.py:3000` with `NEXUS_TLS_CA_CERT`), subject to Bridge isolation remediation.
11. Secure storage persistence, legacy `SharedPreferences` migration, and fail-closed recovery.

This document is a **planning and verification specification only**. It does **not** authorize APK installation, emulator creation, backend startup, pairing, datastore writes, or live test execution.

---

## 2. Verified Architecture and Endpoint Ownership

### Client-Side Architecture (`ultron_companion/`)
- **Networking (`lib/services/secure_http_client.dart`):** `SecureHttpClient` constructs `SecurityContext(withTrustedRoots: false)`, sets `minimumTlsProtocolVersion = TlsProtocolVersion.tls1_2`, loads only the validated Root CA PEM (`CaCertificateValidator.validateRootCaPem` using `x509_plus: 1.0.0`), leaves `badCertificateCallback` unset (delegating chain and DNS/IP SAN validation to BoringSSL), rejects non-`https://` URIs, and sets `followRedirects = false`.
- **Android Platform Defense in Depth (`AndroidManifest.xml`, `res/xml/network_security_config.xml`):** Sets `android:usesCleartextTraffic="false"` and `cleartextTrafficPermitted="false"`. Note: This governs Android Java/Kotlin/WebView stacks only and does **not** configure Dart `HttpClient`.
- **Persistence (`lib/services/auth_service.dart`):** Stores `auth_token`, `trusted_ca_pem`, and `ca_sha256_fingerprint` in `flutter_secure_storage` (Android Keystore-backed); stores non-secret routing metadata (`paired_ip`, `api_port`, `bridge_port`) in `SharedPreferences`.

### Backend Architecture (`server/server.py`, `server/pc_bridge.py`)
| Listener | Default Port | Transport | Key Endpoints | Auth Model |
|---|---|---|---|---|
| **NEXUS API** (`server/server.py`) | `3000` | HTTPS (`build_server_ssl_context`) | `/api/chat`, `/api/sync/history`, `/api/sync/message`, `/api/sync/conversations`, `DELETE /api/sync/conversation`, `/api/sync/batch`, `/api/sync/new-session`, `POST /api/sync/revoke-token` | Backend-enforced Companion/Session auth |
| **NEXUS API** (`server/blueprints/research.py`) | `3000` | HTTPS | `/api/tavily/updates` | Client sends `Authorization: Bearer`; **NOT enforced by backend** (Decision B pending) |
| **PC Bridge** (`server/pc_bridge.py`) | `3001` | HTTPS (`build_server_ssl_context`) | `GET /status`, `GET /api/scheduler/list`, `POST /api/scheduler/create`, `POST /api/scheduler/cancel`, `POST /start` (`410`), `POST /stop` (`410`) | Backend-enforced (`check_auth()`) |
| **PC Bridge** (`server/pc_bridge.py`) | `3001` | HTTPS | `POST /pair`, `GET /pairing-code`, `GET /bridge-status` | Pairing-code + rate-limit (`/pair`); loopback + session cookie (`/pairing-code`, bypassed under `NEXUS_TEST_MODE=1`); unauthenticated status (`/bridge-status`) |
| **PC Bridge Proxy** (`server/pc_bridge.py`) | `3001 -> 3000` | HTTPS (`_bridge_https_urlopen`) | Proxies `/api/sync/*`, `/api/scheduler/*` to `https://127.0.0.1:3000` | Validates API cert via `NEXUS_TLS_CA_CERT` |

### Networking Address Distinction (Do Not Conflate)
| Address / Target | Meaning & Behavior |
|---|---|
| **`127.0.0.1` on PC** | PC loopback interface only. `pc_bridge.py` defaults `NEXUS_BRIDGE_HOST` to `127.0.0.1` and proxies to `https://127.0.0.1:3000`. Not directly reachable by a physical Android device over Wi-Fi/LAN without `adb reverse`. |
| **`127.0.0.1` on Android** | Android device's own loopback interface. Reaches PC ports `3000`/`3001` **only** when `adb reverse tcp:3000 tcp:3000` and `adb reverse tcp:3001 tcp:3001` are active over USB/ADB. |
| **PC LAN IPv4 Address** | PC's LAN interface address on the local subnet. Required when a physical Android device connects over LAN/Wi-Fi; PC listeners must bind appropriately, Windows Firewall must allow inbound TCP `3000`/`3001`, and the server leaf certificate must include that exact IPv4 address in its **IP SAN**. |
| **DNS Hostname** | Hostname resolvable by Android DNS/mDNS to the PC. The server leaf certificate must include that exact hostname in its **DNS SAN** (CN fallback is prohibited). |
| **Emulator Host Networking (`10.0.2.2`)** | Standard Android Emulator alias for the host PC's `127.0.0.1`. Requires `10.0.2.2` in the server leaf **IP SAN** (or `adb reverse` using `127.0.0.1` with `127.0.0.1` in IP SAN). |

---

## 3. Runtime Prerequisites

Before separate runtime verification authorization can be executed, all prerequisites below must be verified:
1. **Android Target Available:** Either a physical Android device (USB debugging enabled, `adb devices` showing `device`) or an installed Android Emulator AVD (`emulator.exe` + system image). Resolve any ADB binary conflict between `C:\Users\balaj\Android\Sdk\platform-tools\adb.exe` and `C:\Users\balaj\platform-tools\adb.exe`.
2. **Debug APK Integrity:** Verify `ultron_companion/build/app/outputs/flutter-apk/app-debug.apk` exists and its SHA-256 matches `634a384b6fe92eae0a3339c495dcbf5eeb7802e0b22e436fedd660de7d51cbe4`.
3. **Pre-Startup Datastore Isolation Proof:** Complete the written path-resolution manifest in Section 4 proving every active component writes exclusively inside a dedicated disposable test directory.
4. **Unrestricted PC Listener Environment:** Execution must run outside any sandbox blocking loopback/LAN binds (`WinError 10013`), with `NEXUS_TLS_ADVERTISED_HOST`, `NEXUS_TLS_CA_CERT`, and provisioned test CA/leaf keypairs configured for the exact test target (LAN IP, DNS name, `10.0.2.2`, or `127.0.0.1` via `adb reverse`).
5. **Network / Firewall Reachability:** For LAN tests, verify Windows Firewall permits inbound TCP on ports `3000` and `3001` and `NEXUS_BRIDGE_HOST` is set to the LAN bind host (default `127.0.0.1` works for `adb reverse` only).

---

## 4. Test Environment Isolation Requirements (Pre-Startup Gate & Logger Checks)

**Mandatory Preflight Gate:** No backend or Bridge startup is permitted until every required path override, startup side effect, and service import chain has source-backed isolation evidence.

Runtime verification **MUST NOT** open, read, hash, stat, compare, copy, or write any canonical production datastore, `.env`, or production log—including `data/auth/sessions.db`, `data/nexus_shield.db` / `data/shield_actions.db`, `data/auth/user_credentials.json`, `data/nexus_memory.json`, `data/conversations.json`, `data/trusted_phones.json`, `data/pc_bridge.log`, or `logs/`.

**`NEXUS_TEST_MODE=1` alone does NOT prove isolation.** Before any backend startup, a **written pre-startup path-resolution manifest** must prove that:
1. Backend isolation uses a disposable, source-supported `NEXUS_TEST_DATA_DIR` root and all datastore consumers resolve strictly beneath it.
2. PID file, lock, temporary, logger, diagnostics, Vault, and provider paths remain isolated (and `NEXUS_ALLOW_LIVE_PROVIDERS` is unset / `!= "1"`, keeping all provider egress blocked in test mode).
3. The known `.env` writer (`POST /api/brain/config`) remains blocked (`HTTP 403`) in test mode and is **prohibited** during live runtime verification.
4. PostgreSQL verification uses an explicitly provisioned disposable test database and cannot connect to production.
5. Bridge startup (`server/pc_bridge.py`, `server/scheduler.py`) remains **PROHIBITED** until its hardcoded storage and logging paths have separate verified isolation.

**Mandatory Logger Runtime Verification Checks (Disposable Environment & Synthetic Files Only):**
1. Establish `NEXUS_TEST_MODE=1` and a valid disposable `NEXUS_TEST_DATA_DIR` **before** importing or initializing persistent-data consumers or starting the backend process.
2. Verify logger import and singleton initialization (`core.logger.logger`, `logger.telemetry_logger`) perform no production directory creation.
3. Verify first persistent write resolves inside `NEXUS_TEST_DATA_DIR`.
4. Verify concurrent first writes and configuration changes under concurrency resolve consistently inside `NEXUS_TEST_DATA_DIR`.
5. Verify attempted post-initialization changes to `NEXUS_TEST_MODE` and `NEXUS_TEST_DATA_DIR` are either rejected/fail closed or proven incapable of routing writes outside `NEXUS_TEST_DATA_DIR`.
6. Confirm zero test-mode writes reach any canonical production log path (`PROJECT_ROOT/logs/`) and never use production log paths as test targets.

### Required Environment-Variable Contract (Source-Verified)
| Consumer | Source Location | Controlling Env Var(s) | Precedence & Behavior Under `NEXUS_TEST_MODE=1` |
|---|---|---|---|
| **Companion Tokens** | `core/auth/companion_token.py:51-105` | `NEXUS_TEST_DATA_DIR`, `NEXUS_AUTH_DIR`, `NEXUS_TRUSTED_DEVICES_FILE` | `NEXUS_TEST_DATA_DIR` (or fallback `NEXUS_AUTH_DIR`) sets test root; `NEXUS_TRUSTED_DEVICES_FILE` must remain inside root; rejects `..`, symlinks, and canonical `data/`; fails closed (`RuntimeError`) if unset. |
| **Session Store (`sessions.db`)** | `core/auth/session_manager.py:40-54` | `NEXUS_AUTH_DIR` | Resolves `Path(NEXUS_AUTH_DIR) / "sessions.db"`; **ignores `NEXUS_TEST_DATA_DIR`**; fails closed (`RuntimeError`) if `NEXUS_AUTH_DIR` is unset under `NEXUS_TEST_MODE=1`. |
| **Long-Term Memory** | `core/memory/memory_manager.py:121-132` | `NEXUS_MEMORY_FILE` | Resolves `os.path.abspath(NEXUS_MEMORY_FILE)`; **ignores `NEXUS_TEST_DATA_DIR`**; fails closed (`RuntimeError`) if unset under `NEXUS_TEST_MODE=1`. |
| **Shield Action Store** | `core/system_protection/action_store.py:50-61` | `NEXUS_SHIELD_DIR`, `NEXUS_SHIELD_ACTIONS_DB` | Resolves `shield_actions.db` inside `NEXUS_SHIELD_DIR`; **ignores `NEXUS_TEST_DATA_DIR`**; fails closed (`RuntimeError`) if unset under `NEXUS_TEST_MODE=1`. |
| **Conversations JSON** | `server/sync_manager.py:13-22` | `NEXUS_CONVERSATIONS_FILE` | Resolves `NEXUS_CONVERSATIONS_FILE`; **ignores `NEXUS_TEST_DATA_DIR`**; fails closed (`RuntimeError`) if unset under `NEXUS_TEST_MODE=1`. |
| **PostgreSQL (`db_chat.py`, `db_session.py`)** | `server/database.py:77-115` | `NEXUS_TEST_DATABASE_URL` or `NEXUS_TEST_DB_NAME` | Validates target is a dedicated test DB; rejects `NEXUS_ALLOW_PROD_DB=1`; fails closed (`RuntimeError`) if unset under `NEXUS_TEST_MODE=1`. |

### Hardcoded Bridge Paths — Mandatory Stop Condition
- **Source Evidence (`server/pc_bridge.py:27-28, 43, 50`):**
  - `TRUSTED_DEVICES_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "trusted_phones.json")`
  - `LOG_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "pc_bridge.log")`
  - Import-time `os.makedirs(os.path.dirname(TRUSTED_DEVICES_FILE), exist_ok=True)` (`L43`) and `log_event()` appending directly to `LOG_FILE` (`L50`).
- **Disposition:** Neither path honors `NEXUS_TEST_MODE=1` or `NEXUS_TEST_DATA_DIR`, and `pc_bridge.py` cannot be redirected without modifying `server/pc_bridge.py`.
- **Mandatory Rule:** **ISOLATION NOT PROVEN FOR BRIDGE — DO NOT START `server/pc_bridge.py` FOR LIVE RUNTIME VERIFICATION** until a separate owner-authorized remediation updates `server/pc_bridge.py` to contain `TRUSTED_DEVICES_FILE` and `LOG_FILE` inside the disposable test directory under `NEXUS_TEST_MODE=1`.

---

## 5. TLS Verification Matrix (Live Android BoringSSL)

*Unit tests (`auth_api_service_test.dart`) verify `CaCertificateValidator` (`x509_plus: 1.0.0`) and mocked `_FakeHttpClient` behavior only; they do **not** prove live BoringSSL behavior. UI onboarding negative cases (`cA == false`, `keyCertSign == false`, multi-PEM, unknown critical extension, malformed PEM/DER, expired/not-yet-valid CA, fingerprint mismatch) must also be exercised on `PairingScreen` independently of unit tests.*

| ID | Test Case | Preconditions | Test Procedure | Expected Client Behavior | Expected Server Evidence | Safe Failure / Pass Criteria |
|---|---|---|---|---|---|---|
| **TLS-01** | Valid private CA + matching DNS SAN | Server leaf cert has matching DNS SAN; CA trusted via `PairingScreen` | Connect Android client using DNS hostname to `3000` (and `3001` once Bridge isolated) | TLS handshake succeeds (`TLS >= 1.2`); response parsed | Server logs successful TLS handshake & HTTP 200 | **PASS:** Request succeeds without trust-all or bypass |
| **TLS-02** | Valid private CA + matching IP SAN | Server leaf cert has matching IP SAN (`127.0.0.1` via `adb reverse` / `10.0.2.2` / LAN IP) | Connect Android client using exact matching IP literal | TLS handshake succeeds (`TLS >= 1.2`) | Server logs successful TLS handshake & HTTP 200 | **PASS:** Request succeeds |
| **TLS-03** | Untrusted CA | Server presents cert signed by a different/untrusted CA | Attempt `/api/chat` or `/status` | `TlsVerificationException` thrown; no system-root fallback | TLS alert / handshake aborted | **PASS:** Connection rejected; UI shows safe error |
| **TLS-04** | Expired certificate | Server presents expired leaf cert (or user imports expired CA) | Import expired CA in `PairingScreen`; test expired server leaf | Expired CA rejected at onboarding; expired leaf throws `TlsVerificationException` | Handshake aborted on expired leaf; no `/pair` call on expired CA | **PASS:** Rejected fail-closed |
| **TLS-05** | Not-yet-valid certificate | Server/CA `notBefore` is in the future | Import future CA in `PairingScreen`; test future server leaf | Rejected at onboarding / `TlsVerificationException` | Handshake aborted | **PASS:** Rejected fail-closed |
| **TLS-06** | DNS SAN mismatch | Server leaf cert has DNS SAN `wrong.nexus.local`; client connects to `nexus.local` | Attempt request over DNS hostname | BoringSSL rejects; `TlsVerificationException` thrown | Handshake aborted by client | **PASS:** Connection rejected (no CN fallback) |
| **TLS-07A** | DNS SAN cert connected by IP | Server leaf cert has DNS SAN only (`nexus.local`); client connects using IP literal (`127.0.0.1` / LAN IP / `10.0.2.2`) | Attempt HTTPS request using IP literal | BoringSSL rejects; `TlsVerificationException` thrown | Handshake aborted | **PASS:** DNS SAN not accepted for IP connection |
| **TLS-07B** | IP SAN cert connected by DNS | Server leaf cert has IP SAN only (`127.0.0.1` / LAN IP); client connects using DNS hostname | Attempt HTTPS request using DNS hostname | BoringSSL rejects; `TlsVerificationException` thrown | Handshake aborted | **PASS:** IP SAN not accepted for DNS connection |
| **TLS-08** | Missing required SAN | Server leaf cert has CN matching host but zero SAN extension | Attempt request | BoringSSL rejects; `TlsVerificationException` thrown | Handshake aborted | **PASS:** CN fallback does not occur |
| **TLS-09** | Invalid certificate chain | Server presents broken/incomplete/self-signed leaf not chaining to trusted CA | Attempt request | `TlsVerificationException` thrown | Handshake aborted | **PASS:** Connection rejected |
| **TLS-10** | HTTP instead of HTTPS | Target URI uses `http://` | Invoke `SecureHttpClient` with `http://` URI | `InsecureTransportException` thrown before socket open | Zero server packets received | **PASS:** Cleartext blocked |
| **TLS-11** | HTTPS redirect to HTTP | Test server returns `302 Location: http://...` over HTTPS | Send request to redirect endpoint | `RedirectBlockedException` thrown (`followRedirects = false`) | Server logs 302; zero follow-up HTTP request | **PASS:** Redirect blocked |
| **TLS-12** | Unexpected HTTPS redirect | Test server returns `301`/`307`/`308` to another `https://` URL | Send request to redirect endpoint | `RedirectBlockedException` thrown | Server logs 30x; zero follow-up request | **PASS:** Redirect blocked |
| **TLS-13** | TLS below 1.2 | Test server configured to offer TLS 1.0/1.1 only | Attempt connection (`minimumTlsProtocolVersion = tls1_2`) | `TlsVerificationException` thrown | Server logs protocol-version handshake failure | **PASS:** Downgrade rejected |
| **TLS-14** | Root CA replacement & cancellation | Device already trusts CA-1 + `auth_token`; user imports CA-2 | Test both: (a) Cancel replacement dialog; (b) Confirm replacement | (a) Existing CA-1 and `auth_token` remain unchanged; (b) `auth_token` cleared before CA-2 saved | No `/pair` request on cancel | **PASS:** No silent CA replacement |
| **TLS-15** | Invalid fingerprint confirmation | Valid Root CA PEM imported; wrong 64-hex or malformed fingerprint entered | Submit `PairingScreen` | `TlsVerificationException` shown; CA not saved; no `/pair` call | Zero `/pair` requests | **PASS:** Rejected fail-closed |

---

## 6. API (`3000`) and Bridge (`3001`) Verification Matrices

### API Port `3000` Matrix (`server/server.py`)
| ID | Endpoint / Scenario | Auth Enforcement | Expected Behavior |
|---|---|---|---|
| **API-01** | `POST /api/chat` (valid token) | Backend-enforced Bearer | HTTPS + CA/SAN verified; `200 OK` reply returned; zero direct `generativelanguage.googleapis.com` traffic |
| **API-02** | `POST /api/sync/message`, `GET /api/sync/history`, `GET /api/sync/conversations`, `DELETE /api/sync/conversation`, `POST /api/sync/batch`, `POST /api/sync/new-session`, `POST /api/sync/revoke-token` | Backend-enforced Bearer | HTTPS on port `3000`; `200 OK` with valid Bearer; `401` without/with revoked Bearer; `DELETE` & `revoke-token` succeed cleanly |
| **API-03** | `POST /api/tavily/updates` (via chat realtime query) | **Client sends Bearer; NOT enforced by backend** (`server/blueprints/research.py:190-191`, Decision B pending) | Routed to `https://<ip>:3000/api/tavily/updates` with Bearer; zero direct `api.tavily.com` traffic; never describe as backend-authenticated |
| **API-04** | Protected API call returning HTTP `401` | Backend-enforced Bearer | Client calls `clearAuthToken()`, throws `AuthUnauthorizedException`, routes user to `PairingScreen` (CA preserved) |
| **API-05** | API backend stopped / unreachable | N/A | Client throws `BackendUnavailableException` (or offline history fallback where specified); zero commercial fallback |

### Bridge Port `3001` Matrix (`server/pc_bridge.py` — Blocked Until Isolation Remediation)
| ID | Endpoint / Scenario | Auth Enforcement | Expected Behavior |
|---|---|---|---|
| **BRG-01** | `GET /bridge-status` | Unauthenticated (public status) | Reachable over HTTPS on port `3001` with CA/SAN verification |
| **BRG-02** | `POST /pair`, `GET /pairing-code` | `/pair`: pairing-code + rate-limit; `/pairing-code`: loopback (`127.0.0.1`/`localhost`/`::1`) + `nexus_session` cookie (bypassed to `user_id: "nexus_admin"` under `NEXUS_TEST_MODE=1`, `pc_bridge.py:219-220`) | `/pair` returns disposable test token (`200 OK`); rejects bad code (`400`) without saving token. *Warning: Test-mode `/pairing-code` bypass is NOT production auth evidence.* |
| **BRG-03** | `GET /status`, `GET /api/scheduler/list`, `POST /api/scheduler/create`, `POST /api/scheduler/cancel`, `POST /start` (`410`), `POST /stop` (`410`) | Backend-enforced (`check_auth()`; `401` if unauthenticated) | HTTPS on port `3001` with Bearer; `POST /start` and `POST /stop` return `410`; `401` clears token and routes to `/pairing`; TLS failure throws `TlsVerificationException` without cache fallback |
| **BRG-04** | Bridge HTTPS Proxy (`/api/sync/*` via `3001 -> 3000`) | Proxied via `_bridge_https_urlopen` | `pc_bridge.py` validates `server.py:3000` cert against `NEXUS_TLS_CA_CERT` |
| **BRG-05** | Bridge stopped / unreachable | N/A | Client surfaces safe offline/`BackendUnavailableException` without crashing or falling back to `http://` |

---

## 7. Secure Storage and Migration Verification Matrix

| ID | Scenario | Verification Procedure (Disposable Test Credentials Only) | Expected Outcome & Evidence |
|---|---|---|---|
| **STO-01** | First-time pairing & persistence | Pair with disposable test token | Token, `trusted_ca_pem`, `ca_sha256_fingerprint` stored in Android Keystore (`flutter_secure_storage`); `paired_ip`, `api_port`, `bridge_port` in `SharedPreferences` |
| **STO-02** | App restart & read-back | Force-stop and relaunch app | `AuthService.isPaired()` returns `true`; CA integrity (`validateRootCaPem` + SHA-256) passes on load |
| **STO-03** | Legacy `SharedPreferences` migration | Seed legacy `auth_token` + `paired_port` + valid CA in debug harness; trigger `getAuthToken()` | Token migrated to Keystore, read-back verified (`written == readBack`), legacy `SharedPreferences['auth_token']` deleted |
| **STO-04** | Concurrent migration | Trigger simultaneous `getAuthToken()` calls during migration | Serialized by `_migrationLock`; single write; all callers succeed or fail consistently |
| **STO-05** | Interrupted migration | Simulate both Keystore `auth_token` and legacy `SharedPreferences['auth_token']` present on startup | Valid Keystore token retained; legacy plaintext deleted |
| **STO-06** | Corrupted legacy / failed write / failed read-back | Inject invalid legacy token or Keystore write/read-back failure | `TokenMigrationException` thrown; both Keystore and legacy token wiped; user routed to `/pairing` |
| **STO-07** | Unpair & revocation | Tap Unpair in `SettingsScreen` | Best-effort `POST https://<ip>:3000/api/sync/revoke-token` sent; local token & pairing metadata cleared |

---

## 8. Test Execution Sequence (Authorized Runbook Order)

1. Establish the isolated disposable test environment (`NEXUS_TEST_MODE=1`, `NEXUS_TEST_DATA_DIR`, `NEXUS_AUTH_DIR`, `NEXUS_MEMORY_FILE`, `NEXUS_SHIELD_DIR`, `NEXUS_CONVERSATIONS_FILE`, `NEXUS_TEST_DATABASE_URL`/`NEXUS_TEST_DB_NAME`) and complete the written path-containment manifest proving no path resolves to canonical `data/`.
2. Start **only** components whose write targets are proven contained (until `pc_bridge.py` `LOG_FILE` / `TRUSTED_DEVICES_FILE` are isolated, Bridge startup remains **prohibited**).
3. Verify debug APK SHA-256 (`634a384b6fe92eae0a3339c495dcbf5eeb7802e0b22e436fedd660de7d51cbe4`) and install only after separate authorization.
4. Open `PairingScreen` on the Android target.
5. Import or paste the Root CA PEM (`nexus-ca.crt`).
6. Validate X.509 `BasicConstraints.cA == true`, `KeyUsage.keyCertSign`, validity dates, and single-PEM safeguards.
7. Display and independently confirm the canonical 64-hex SHA-256 fingerprint via an out-of-band channel.
8. Handle CA replacement confirmation (and verify cancellation leaves existing CA and token unchanged).
9. Save the validated trusted CA (`saveTrustedCa`).
10. Only then submit the pairing request (`POST /pair`) using a disposable test pairing code.
11. Verify resulting dual-port pairing and Android Keystore token storage (`STO-01`–`STO-07`).
12. Execute positive and negative TLS (`TLS-01`–`TLS-15`), API (`API-01`–`API-05`), and (once unblocked) Bridge (`BRG-01`–`BRG-05`) checks, including revocation and re-pairing.
13. Capture redacted evidence and verify all runtime writes remained strictly inside the disposable test directory.

---

## 9. Stop Conditions and Failure Handling

**STOP immediately** if any of the following occur:
1. Any datastore path resolves outside the disposable test directory.
2. Any datastore consumer has an unresolved fallback to canonical `data/`.
3. `pc_bridge.py` logging (`LOG_FILE`) or `TRUSTED_DEVICES_FILE` can write into canonical `data/`.
4. The database test URL/name cannot be proven to select a disposable test database.
5. Any backend startup side effect is not accounted for.
6. Any test would require inspecting, reading, hashing, statting, or modifying canonical production data.
7. TLS host identity does not match the server certificate SAN.
8. An unexpected certificate validation, fingerprint, or hostname-verification failure occurs (or a negative test `TLS-03`–`TLS-15` unexpectedly succeeds).
9. Any unexpected HTTP downgrade or redirect occurs.
10. Production authentication behavior is being inferred from `NEXUS_TEST_MODE=1` bypass behavior (`pc_bridge.py:219-220`).

---

## 10. Evidence Requirements

Collect and attach (with all secrets/tokens/private keys redacted; never inspect canonical files):
- Source references for each path resolver, complete isolation environment manifest, resolved absolute test paths, path-containment verification results, and proof that no fallback reaches canonical `data/`.
- Explicit Bridge `LOG_FILE` and `TRUSTED_DEVICES_FILE` disposition and clear statement of which components were safe to start vs. blocked.
- Android device model, Android OS version, ADB/LAN topology, and verified APK SHA-256.
- Leaf/CA certificate subject, issuer, validity window, SANs, canonical 64-hex Root CA SHA-256 fingerprint, and negotiated TLS version.
- Pass/fail table for `TLS-01`–`TLS-15`, `API-01`–`API-05`, `BRG-01`–`BRG-05`, and `STO-01`–`STO-07`, plus redacted logs.
- Initial and final Git branch and HEAD.

---

## 11. Outstanding Owner Decisions

- **Decision A (`x509_plus: 1.0.0`):** Approved with 5 mandatory caller-side safeguards (implemented).
- **Decision B (Tavily `/api/tavily/updates` backend auth):** **PENDING** — `/api/tavily/updates` remains client-Bearer-only; do not modify `server/blueprints/research.py`.
- **Decision C (Obsolete accessibility-service removal):** **PENDING** — Do not modify `MainActivity.kt`, `NexusAccessibilityService.kt`, or `accessibility_service_config.xml`.

---

## 12. Acceptance Criteria

Gate 2 live runtime verification is ready for owner acceptance review only when:
1. Complete pre-startup path-containment isolation proof and logger runtime checks (Section 4) are established for every component being started (including separate remediation/verification of `pc_bridge.py` `LOG_FILE` / `TRUSTED_DEVICES_FILE` before Bridge startup).
2. Platform-specific Windows symlink/junction and POSIX `fcntl.flock` tests are executed in their respective appropriate environments.
3. All 15 TLS cases (`TLS-01`–`TLS-15`), all API/Bridge cases (`API-01`–`API-05`, `BRG-01`–`BRG-05`), and all storage/migration cases (`STO-01`–`STO-07`) pass against the isolated test environment.
4. Zero secrets/tokens leak in logs, exceptions, or UI, and initial/final Git baseline remain intact.

---

## 13. Explicit Exclusions and Limitations

- **Inherited Gate 1 Limitations (Preserved):**
  1. Gate 1 `test_11` skipped due to Windows sandbox loopback restriction (`WinError 10013`).
  2. Live Bridge HTTPS proxy behavior not yet verified.
  3. Android-to-PC HTTPS connectivity not yet verified.
  4. CORS `ALLOWED_ORIGINS` verification remains pending (`OD-3`).
  5. Cheroot and Tier 5 runtime verification remain deferred (`OD-5`).
- **Audit-Traceability Limitation:** The worktree-history qualification for `core/providers/duckduckgo_provider.py` and `core/providers/searxng_provider.py` (pre-existing modifications combined with additive egress-guard edits without a captured pre-remediation diff baseline) is recorded as an audit-traceability limitation, **not** runtime evidence.
- **Scope Exclusions:** No backend source edits, no Decision B/C implementation, no release/Play-Store APK signing, and no `.env` or canonical datastore access/hashing.
