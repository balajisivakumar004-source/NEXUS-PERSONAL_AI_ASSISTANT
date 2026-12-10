# NEXUS — PHASE 9 GATE 2
# FINAL ANDROID COMPANION IMPLEMENTATION SPECIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Gate 1 Status:** `PHASE 9 GATE 1 — ACCEPTED WITH LIMITATIONS` (`NEXUS_PHASE9_GATE1_OWNER_ACCEPTANCE_RECORD.md`)  
**Gate 2 Decisions:** `NEXUS_PHASE9_GATE2_OWNER_DECISION_RECORD.md`  
**Specification Status:** `PHASE 9 GATE 2 — DECISION A APPROVED AND RECORDED — IMPLEMENTATION AUTHORIZATION STILL PENDING` (**No Implementation, Dependency Installation, or Test Execution Authorized**)

---

## 1. Executive Scope Definition

Phase 9 Gate 2 secures the Flutter Android Companion (`ultron_companion/`) against the Gate 1 HTTPS-only NEXUS backend:
- Enforce mandatory HTTPS (`TLS >= 1.2`) for both NEXUS API (`3000`) and Companion Bridge (`3001`) traffic via Dart's `dart:io` `HttpClient` + `SecurityContext(withTrustedRoots: false)`, and prohibit cleartext traffic on Android platform stacks (`android:usesCleartextTraffic="false"` + `network_security_config.xml`) as defense in depth.
- Implement `OD-G2-1` (`flutter_secure_storage` Android Keystore-backed storage for both companion tokens and CA trust configuration, plus controlled migration from `SharedPreferences`).
- Implement `OD-G2-2` (PEM Root CA import/paste, SHA-256 fingerprint calculation over original Base64-decoded DER bytes and independent out-of-band confirmation, X.509 CA `BasicConstraints`/`keyCertSign`/validity checks using approved `x509_plus: 1.0.0` with mandatory caller-side safeguards, server leaf SAN validation, no trust-all or silent CA replacement).
- Implement `OD-G2-3` (remove direct `generativelanguage.googleapis.com` and `api.tavily.com` client calls and client API keys; route strictly through the NEXUS backend with typed errors).
- Separate `api_port` (`3000`) and `bridge_port` (`3001`), attach Bearer auth on backend-enforced protected endpoints (`/api/chat`, `/api/sync/*`, `/status`, etc.), and enforce redirect rejection and typed errors with safe re-pairing. On `/api/tavily/updates`, the Android client sends a Bearer token, but the current backend endpoint (`server/blueprints/research.py:190-191`) does not enforce Companion authentication; sending a Bearer token does not mean the backend authenticates or authorizes that request, and backend authentication remediation remains **Decision B** (pending and outside Gate 2 scope; `server/blueprints/research.py` is excluded from the implementation allowlist).

---

## 2. Verified Architecture and Endpoint Ownership

| Service | Default Port | Backend Owner | Owned Companion Endpoints | Backend Auth Status |
|---|---|---|---|---|
| **NEXUS API** | `3000` | `server/server.py` (`chat_bp`, `sync_bp`) | `/api/chat`, `/api/chat/cancel`, `/api/sync/history`, `/api/sync/message`, `/api/sync/conversations`, `/api/sync/conversation`, `/api/sync/batch`, `/api/sync/new-session`, `/api/sync/revoke-token` | **Enforced by backend** (`@require_authenticated_principal` / `check_companion_auth()`) |
| **NEXUS API** | `3000` | `server/server.py` (`research_bp`) | `/api/tavily/updates` (`server/blueprints/research.py:190-191`) | **Client sends Bearer; NOT enforced by backend** *(lacks `@require_authenticated_principal`; documented backend limitation)* |
| **Companion Bridge** | `3001` | `server/pc_bridge.py` (`BridgeHTTPHandler`) | `/status`, `/scheduler/*`, `/api/scheduler/*`, `/start` (`410`), `/stop` (`410`) | **Enforced by backend** (`check_auth()`) |
| **Companion Bridge** | `3001` | `server/pc_bridge.py` (`BridgeHTTPHandler`) | `/pair`, `/bridge-status`, `/pairing-code` | Pairing-code + rate-limit (`/pair`); unauthenticated status (`/bridge-status`) |

- Every `ApiService` and `TavilySearchService` method MUST route to its owning port (`api_port` or `bridge_port`), never reusing a single `paired_port` for both services.
- Sending `Authorization: Bearer <token>` on `/api/tavily/updates` from Android does **not** establish backend enforcement; any backend remediation on `server/blueprints/research.py` requires a separate owner decision and authorization.

---

## 3. Frozen Owner Decisions

- **Gate 1 (`OD-1`–`OD-6`):** Preserved (`NEXUS_TLS_ADVERTISED_HOST`, `server/phone_companion.html` deferred under Phase 8 Scope B, `ALLOWED_ORIGINS` pending, Ollama/SearXNG excluded, Cheroot/Tier 5 deferred, `companion_token.py` test-mode containment).
- **`OD-G2-1` (APPROVED):** `flutter_secure_storage` Android Keystore-backed token storage + deterministic migration + zero plaintext token retention + zero secret logging.
- **`OD-G2-2` (APPROVED WITH SECURITY CONDITIONS):** PEM Root CA onboarding on `PairingScreen` + SHA-256 fingerprint out-of-band confirmation + CA constraints/validity/leaf SAN checks + no silent replacement.
- **`OD-G2-3` (APPROVED):** Removal of direct Gemini and Tavily client calls and client API keys; strict backend-only free-only routing with typed errors.
- **Decision A (`x509_plus: 1.0.0`) (APPROVED WITH MANDATORY CALLER-SIDE SAFEGUARDS):** Published `pub.dev` archive SHA-256 `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`; unknown critical extensions fail closed (`UnimplementedError`).
- **Decisions B & C (SEPARATE / PENDING):** Backend `/api/tavily/updates` `@require_authenticated_principal` authentication in `server/blueprints/research.py` (**Decision B**) and obsolete accessibility-service removal (**Decision C**) remain separate **PENDING** owner decisions.

---

## 4. Gate 1 Dependency Matrix

| Gate 1 Dependency | Classification | Notes & Required Pre-Acceptance Verification |
|---|---|---|
| TLS config & CA-only trust (`core/config/tls_config.py`) | **VERIFIED** | Unit-tested (10/10 passed). |
| SAN & `NEXUS_TLS_ADVERTISED_HOST` validation | **VERIFIED** | Unit-tested (`test_02`, `test_03` MemoryBIO, `test_09`). |
| Companion-token expiry & revocation (`companion_token.py`, `sync.py`) | **VERIFIED** | Unit-tested (`test_04`, `test_05`). |
| Live TCP/HTTPS listener & `startup_validator.py` | **VERIFIED WITH LIMITATIONS** | `test_10` passed; `test_11` skipped in Windows sandbox on `WinError 10013` (not passed). |
| Bridge HTTPS behavior (`server/pc_bridge.py`) & LAN bind | **NOT VERIFIED (Runtime)** | Statically HTTPS-only; `NEXUS_BRIDGE_HOST` defaults to `127.0.0.1` and live bridge-to-API HTTPS proxy has not been runtime-verified. |
| Android-to-PC TCP/HTTPS & CORS `ALLOWED_ORIGINS` / Cheroot Tier 5 | **NOT VERIFIED / DEFERRED** | Live Android-to-PC TCP/HTTPS unverified; `ALLOWED_ORIGINS` pending (`OD-3`); Cheroot/Tier 5 deferred (`OD-5`); Gate 1 source files remain outside Gate 2 scope. |

**Required Pre-Gate-2-Acceptance Verification:** Before Gate 2 can be accepted, live HTTPS connectivity between Android (emulator/device on LAN or ADB reverse) and both PC listeners (`server.py` on `3000` and `pc_bridge.py` on `3001` with `NEXUS_TLS_ADVERTISED_HOST` and `NEXUS_TLS_CA_CERT`) must be executed in an unrestricted environment.

---

## 5. Token Migration and CA Persistence Contract (`OD-G2-1`)

`AuthService` stores `auth_token`, `trusted_ca_pem`, and `ca_sha256_fingerprint` in `flutter_secure_storage` (Android Keystore-backed). Non-secret host routing metadata (`paired_ip`, `api_port`, `bridge_port`) may reside in `SharedPreferences` or secure storage.

### CA Trust Material Persistence & Integrity Rules
1. Persist `trusted_ca_pem` (validated as a single-certificate PEM) and its canonical `ca_sha256_fingerprint` (64 lowercase hexadecimal characters, no colons/spaces/separators) together in `flutter_secure_storage` as one logical trust configuration.
2. On every load, enforce the single-certificate PEM rule (rejecting 0 or >1 certificate blocks, malformed delimiters, invalid Base64/DER, or trailing/embedded certificate material), decode the Base64 certificate body into DER bytes, recompute SHA-256 over those DER bytes as 64 lowercase hex characters, and compare against the stored `ca_sha256_fingerprint` (using constant-time comparison where supported).
3. Reject missing, malformed, mismatched, or corrupted trust configuration (fail closed to re-onboarding/re-pairing).
4. Never silently replace a previously trusted CA and never automatically accept a newly presented CA; CA replacement requires explicit re-pairing and independent out-of-band fingerprint confirmation using the same canonical 64-hex representation.
5. Never log PEM contents, private material, tokens, or other secrets; diagnostic-safe fingerprint display uses the canonical 64 lowercase hex representation.
6. *Security boundary:* `flutter_secure_storage` protects persisted trust configuration at rest, **not** initial trust; a fingerprint stored beside a PEM does not by itself provide independent trust.

### Deterministic Token Migration State Machine
1. **No Existing Token:** Both secure storage and legacy `SharedPreferences['auth_token']` are empty -> `isPaired() == false`; user must complete pairing.
2. **Existing Plaintext Token (`SharedPreferences['auth_token']` present, secure storage empty):**
   - Acquire an in-memory `Completer<void>? _migrationLock` so concurrent `getAuthToken()` / API calls await the single migration attempt.
   - Validate legacy token format (non-empty, printable ASCII, no whitespace) and verify `paired_ip`, `api_port`, `bridge_port`, and valid `trusted_ca_pem` + `ca_sha256_fingerprint` exist.
   - Write token to `flutter_secure_storage` and immediately read it back to verify equality (`written == readBack`).
   - Only after verified read-back: delete `SharedPreferences['auth_token']` (`prefs.remove('auth_token')`).
3. **Successful Secure-Storage Migration:** Secure storage holds token, legacy `SharedPreferences['auth_token']` is removed.
4. **Failed Secure-Storage Write / Read-Back Mismatch:** Do **not** fall back to plaintext `SharedPreferences`; clear both secure storage and legacy token (`clearPairingData()`), emit typed `TokenMigrationException`, and force re-pairing.
5. **Corrupted Secure-Storage Value (Keystore decryption error / malformed token):** Catch platform storage exception, wipe corrupted secure-storage key + legacy key, and fail closed to re-pairing.
6. **Expired or Revoked Token (HTTP `401` from API or Bridge):** Clear `auth_token` locally (`clearAuthToken()`), raise `AuthUnauthorizedException`, and route user to `PairingScreen` while preserving or confirming the trusted CA.
7. **User-Requested Unpairing (`SettingsScreen._handleUnpair`):** Attempt best-effort `POST https://<ip>:<api_port>/api/sync/revoke-token` with `Authorization: Bearer <token>` (ignoring offline/transport errors only after attempting revocation), then unconditionally delete `auth_token` from `flutter_secure_storage`, remove legacy `SharedPreferences['auth_token']`, and clear pairing host metadata.
8. **Interrupted Migration (Crash after secure write, before legacy delete):** On next startup, both secure storage and legacy key exist -> validate secure-storage token is non-empty/well-formed, delete legacy `SharedPreferences['auth_token']`, and proceed.

---

## 6. CA Onboarding, X.509 Parsing, and Dual-Stack TLS Contract (`OD-G2-2`)

### Trust and Identity Validation Distinction
1. **Root CA Validation:** Establishes whether the issuer is an accepted trust anchor (`BasicConstraints` present with `cA == true`, `KeyUsage.keyCertSign == true` when `KeyUsage` is present, no duplicate extension OIDs, no unsupported critical extensions, `notBefore <= now < notAfter`, and independent out-of-band SHA-256 fingerprint confirmation by the user over the original Base64-decoded DER bytes).
2. **Certificate-Chain Validation:** Establishes whether the presented server certificate chains to that trusted Root CA.
3. **Server Leaf Certificate Identity Validation:** Establishes whether the **server leaf certificate SAN** (not the Root CA SAN) matches the hostname or IP address actually used by the Android client:
   - DNS connections require a matching DNS SAN; IP-address connections require a matching IP SAN.
   - A DNS SAN must not be treated as an IP SAN; Common Name (CN) fallback must not replace SAN validation; hostname verification must never be bypassed.

### Approved X.509 PEM Parsing Dependency (Decision A: `x509_plus 1.0.0`)
- CA onboarding MUST parse and validate X.509 `BasicConstraints.cA == true`, `KeyUsage.keyCertSign == true` (when `KeyUsage` is present), validity dates, and certificate fields.
- **Approved Dependency:** **`x509_plus: 1.0.0`** (published `pub.dev` archive SHA-256: `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`) is approved by the owner as the X.509/ASN.1 parsing dependency for Phase 9 Gate 2.
- **Preserved Audit Finding (Unknown Critical Extensions):** Source inspection of the published `x509_plus 1.0.0` archive confirms that `Extension.fromAsn1` rejects unrecognized critical extensions by throwing `UnimplementedError` rather than silently ignoring them.
- **Mandatory Caller-Side Safeguards (Condition of Approval):**
  1. Accept exactly one PEM certificate block. Require the block type to be `CERTIFICATE` and the parsed result to be an `X509Certificate`.
  2. Reject duplicate X.509 extension OIDs. Require `BasicConstraints` to be present with `cA == true`. Enforce `keyCertSign == true` when `KeyUsage` is present.
  3. Calculate SHA-256 over the original Base64-decoded certificate DER bytes. Do not fingerprint a re-encoded certificate object.
  4. Preserve all existing Gate 2 certificate validity, private CA trust, fingerprint confirmation, and server leaf SAN verification requirements.
  5. Fail closed on malformed certificates, invalid constraints, expired certificates, fingerprint mismatches, or unsupported critical extensions.
- No implementation may substitute incomplete PEM string checks, trust-on-first-use (TOFU), or a custom DER/X.509 parser. `pubspec.yaml` editing and `flutter pub get` remain unauthorized until Gate 2 implementation authorization is granted.

### Flutter Dart Networking vs. Android Platform Networking
- **Flutter Dart Networking (`dart:io` `HttpClient`):** Uses BoringSSL directly and **does not** read Android `network_security_config.xml`. `SecureHttpClient` MUST construct `SecurityContext(withTrustedRoots: false)` loading only the verified NEXUS Root CA PEM, wrap `HttpClient(context: ctx)` with hostname verification enabled, never accept invalid certificates in `badCertificateCallback`, reject `http://` URLs, and enforce `followRedirects = false` (`301`/`302`/`303`/`307`/`308` -> `RedirectBlockedException`), with zero fallback to unverified connections or system trust.
- **Android Platform Networking (`AndroidManifest.xml` + `network_security_config.xml`):** Governs Android Java/Kotlin/WebView platform networking stacks as defense in depth (`android:usesCleartextTraffic="false"`, `cleartextTrafficPermitted="false"`). It does **not** configure Flutter Dart `HttpClient` trust or cleartext enforcement.

### Imported CA PEM & Canonical SHA-256 Fingerprint Contract
- **Exactly-One-Certificate PEM Rule (Imported CA Trust Input Only):**
  - Leading and trailing whitespace and blank lines outside the single PEM certificate block are permitted and MUST be trimmed before parsing.
  - After trimming, the imported Root CA PEM input MUST contain **exactly one** complete `-----BEGIN CERTIFICATE-----` ... `-----END CERTIFICATE-----` X.509 certificate block, with **no non-whitespace content** permitted before or after that block.
  - Reject 0 certificate blocks, more than 1 certificate block, malformed PEM delimiters, invalid Base64 or DER encoding, trailing/embedded unexpected certificate material, or any certificate failing required X.509 CA constraints and validity checks.
  - Never silently select the first certificate from a multi-certificate bundle or select by ordering/UI convenience.
  - *Scope note:* This single-certificate restriction applies strictly to the imported Root CA trust input and makes no unsupported assumption about the server's TLS certificate-chain presentation.
- **Canonical SHA-256 Fingerprint Representation (Compatibility Reference: `scripts/provision_local_tls.py:70`):**
  - *Internal calculation:* Decode the single PEM certificate block's Base64 body into DER bytes, compute SHA-256 over those DER bytes, and format the digest as **exactly 64 lowercase hexadecimal characters without colons, spaces, or separators** (matching `hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest()`).
  - *User-entered out-of-band fingerprint normalization (user input only, never applied to DER bytes):* Strip permitted whitespace and colon separators, convert hex letters to lowercase, require exactly 64 valid hex characters (`[0-9a-f]{64}`), reject any other characters or incomplete/malformed strings, and compare against the computed canonical 64-hex fingerprint using constant-time comparison where supported.
  - *Consistency:* Use this exact canonical 64-hex representation for initial out-of-band confirmation, secure persistence, load-time re-verification, CA replacement/re-pairing, and diagnostic-safe display.
  - *Direct SHA-256 dependency ownership:* Because `crypto` is currently present only transitively in `pubspec.lock` (not as a direct dependency in `pubspec.yaml`), if the implementation uses `package:crypto/crypto.dart`, `crypto` MUST be declared as a direct dependency in `ultron_companion/pubspec.yaml` using a version compatible with the existing Flutter/Dart SDK constraints (`^3.12.2`) and resolving consistently with the existing dependency graph. Do not rely on a transitive dependency such as `pointycastle` as an implicit application dependency. No dependency installation or resolution is authorized by this specification.

### Onboarding Sequence
1. User enters PC IP/hostname, `api_port` (`3000`), `bridge_port` (`3001`), and pairing code on `PairingScreen`.
2. User imports/pastes the NEXUS Root CA PEM (`nexus-ca.crt`).
3. App enforces the exactly-one-certificate PEM rule (`CERTIFICATE` block type only), parses the DER-encoded X.509 CA using `x509_plus: 1.0.0` as an `X509Certificate`, rejects duplicate extension OIDs and unsupported critical extensions, and validates `BasicConstraints` present with `cA == true`, `KeyUsage.keyCertSign == true` when `KeyUsage` is present, and validity dates; fails closed on malformed/expired/non-CA/bundle inputs.
4. App computes the canonical 64-lowercase-hex SHA-256 fingerprint over the original Base64-decoded certificate DER bytes (never over a re-encoded certificate object) and requires explicit user confirmation against an independently obtained PC CA fingerprint (normalized for user-entered whitespace/colons/case).
5. **No Silent Replacement:** If a different CA fingerprint is already trusted, prompt explicitly before replacing it and clear any existing pairing token.
6. Persist verified `trusted_ca_pem` + canonical `ca_sha256_fingerprint` in `flutter_secure_storage`, construct `SecureHttpClient` with `SecurityContext(withTrustedRoots: false)`, and verify server leaf chain + leaf SAN against the paired host/IP.
7. Perform `POST https://<host>:<bridge_port>/pair` -> persist dual ports + `auth_token` in `flutter_secure_storage` only after `200 OK` returns a valid non-empty token.

---

## 7. Dual-Port, Auth, and Typed Error Contract
- `AuthService` stores `paired_ip`, `api_port` (default `'3000'`), `bridge_port` (default `'3001'`). Legacy `paired_port` migrates deterministically: `'3001'` -> `bridge_port='3001', api_port='3000'`; `'3000'` -> `api_port='3000', bridge_port='3001'`.
- Endpoints with backend-enforced auth (`/api/chat`, `/api/chat/cancel`, `/api/sync/*`, `/status`, `/scheduler/*`, `/api/scheduler/*`) and `/api/tavily/updates` (client-supplied Bearer; backend lacks `@require_authenticated_principal`) attach `Authorization: Bearer <token>`.
- Typed error hierarchy (`NexusClientException`): `TlsVerificationException`, `InsecureTransportException`, `RedirectBlockedException`, `AuthUnauthorizedException` (`401`), `BackendUnavailableException` (timeout/socket), `ServerErrorException` (`5xx`/`4xx`). Never include tokens, PEMs, or raw headers in exception text or logs.

---

## 8. Free-Only Routing Contract (`OD-G2-3`)
- Remove direct `generativelanguage.googleapis.com` calls, `gemini_api_key` fallback, and the inline `AIzaSy` / `tvly-` chat key auto-save behavior from `api_service.dart:177-235, 283-300` and `settings_screen.dart`.
- Remove direct `api.tavily.com` calls and `tavily_api_key` fallback from `tavily_search_service.dart:38-53, 148-216` and `settings_screen.dart`.
- Route strictly to `https://<host>:<api_port>/api/chat` and `https://<host>:<api_port>/api/tavily/updates`. Backend unavailability throws `BackendUnavailableException` (no commercial fallback).

---

## 9. Exact Proposed File Allowlist

| File | Category | Role / Proposed Change |
|---|---|---|
| `ultron_companion/pubspec.yaml` | **Configuration/Resource** | Add `flutter_secure_storage` (approved under `OD-G2-1`), `x509_plus: 1.0.0` (approved under Decision A; published archive SHA-256: `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`), and—if `package:crypto/crypto.dart` is used for DER SHA-256 calculation—declare `crypto` as a direct dependency compatible with SDK `^3.12.2` and the existing dependency graph (do not rely on transitive `pointycastle`). *Dependency installation/resolution remains unauthorized until Gate 2 implementation authorization.* |
| `ultron_companion/pubspec.lock` | **Configuration/Resource (Dependency Lockfile)** | Permitted to update **only** as a direct consequence of resolving the dependencies explicitly authorized in `pubspec.yaml` (`flutter_secure_storage`, `x509_plus: 1.0.0`, and optional direct `crypto` only if `package:crypto/crypto.dart` is used). Preserve existing locked versions wherever compatible; no unrelated dependency upgrades or broad lockfile refreshes; verify resolved `x509_plus` is exactly `1.0.0` matching published archive SHA-256 `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`. *Lockfile updates remain unauthorized until Gate 2 implementation authorization.* |
| `ultron_companion/android/app/src/main/AndroidManifest.xml` | **Configuration/Resource** | Set `android:usesCleartextTraffic="false"` and `android:networkSecurityConfig="@xml/network_security_config"`. |
| `ultron_companion/android/app/src/main/res/xml/network_security_config.xml` | **Configuration/Resource (New)** | Android OS-level `cleartextTrafficPermitted="false"` defense in depth for platform stacks. |
| `ultron_companion/lib/services/auth_service.dart` | **Implementation** | `flutter_secure_storage` token & CA trust persistence/integrity check, migration state machine, dual ports (`api_port`, `bridge_port`). |
| `ultron_companion/lib/services/secure_http_client.dart` | **Implementation (New)** | Dedicated `SecurityContext(withTrustedRoots: false)` + `HttpClient` wrapper enforcing HTTPS-only, CA-only trust, leaf SAN/hostname check, redirect rejection, and typed exceptions. |
| `ultron_companion/lib/services/api_service.dart` | **Implementation** | Dual-port routing, `SecureHttpClient`, Bearer auth on `/api/chat`, remove direct Gemini fallback and inline `AIzaSy`/`tvly-` key auto-save (`L177-235, 283-300`), typed errors. |
| `ultron_companion/lib/services/tavily_search_service.dart` | **Implementation** | Route `/api/tavily/updates` via `api_port` + `SecureHttpClient` + Bearer auth; remove direct `api.tavily.com` fallback & key storage. |
| `ultron_companion/lib/services/system_health_service.dart` | **Implementation** | Report distinct API/Bridge pairing & TLS state; remove Gemini/Tavily client key health checks. |
| `ultron_companion/lib/screens/pairing_screen.dart` | **Implementation** | Dual-port fields (`3000`/`3001`), Root CA PEM import/paste, SHA-256 fingerprint out-of-band confirmation. |
| `ultron_companion/lib/screens/settings_screen.dart` | **Implementation** | Dual-port display, CA fingerprint display/replacement, `revokeToken()` on unpair, remove client API-key dialogs. |
| `ultron_companion/lib/screens/home_screen.dart` | **Implementation** | Handle `AuthUnauthorizedException` / `TlsVerificationException` / `BackendUnavailableException` safely. |
| `ultron_companion/lib/screens/chat_screen.dart` | **Implementation** | Surface typed TLS/auth/backend errors and re-pairing navigation safely. |
| `ultron_companion/test/widget_test.dart` | **Test-only** | Update widget smoke test for updated `PairingScreen` UI. |
| `ultron_companion/test/auth_api_service_test.dart` | **Test-only (New)** | Unit/service tests for token migration, CA persistence/validation, leaf SAN check, redirect rejection, dual-port routing, and free-only enforcement. |
| `ultron_companion/android/app/src/main/kotlin/.../MainActivity.kt` | **Pending Owner Decision** | Accessibility-service references (`L102-104, 343-344`). *(Not approved for Gate 2 implementation or platform channels.)* |
| `ultron_companion/android/app/src/main/kotlin/.../NexusAccessibilityService.kt` | **Pending Owner Decision** | Obsolete no-op `AccessibilityService` stub. |
| `ultron_companion/android/app/src/main/res/xml/accessibility_service_config.xml` | **Pending Owner Decision** | Accessibility XML config. |

---

## 10. Verification-Only and Excluded File Lists
- **Verification-Only:** `core/config/tls_config.py`, `scripts/provision_local_tls.py`, `server/server.py`, `server/pc_bridge.py`, `server/blueprints/sync.py`, `server/blueprints/chat.py`, `server/blueprints/research.py`, `core/auth/companion_token.py`, `core/utils/startup_validator.py`.
- **Excluded:** `server/phone_companion.html` (Phase 8 Scope B), `tests/datastore_guard.py`, Ollama/SearXNG local HTTP integrations, Cheroot installation / Tier 5 runtime, legacy root `android/`, and accessibility-service deletion without separate approval.

---

## 11. Accessibility-Service Pending Decision (Decision C)
- `NexusAccessibilityService.kt` (`L17-25`) is a disabled no-op stub, while `AndroidManifest.xml:43-53`, `accessibility_service_config.xml`, and `MainActivity.kt:102-104, 343-344` still register/check it. Removal (**Decision C**) remains **PENDING** separate owner scope approval.

---

## 12. Linear Implementation Order
1. `pubspec.yaml` + `pubspec.lock` *(bounded resolution via `flutter pub get` for `flutter_secure_storage`, `x509_plus: 1.0.0`, and optional direct `crypto` only if `package:crypto/crypto.dart` is used; preserve compatible locked versions and verify `x509_plus == 1.0.0`)* + `AndroidManifest.xml` + `network_security_config.xml` *(Decision A approved for `x509_plus: 1.0.0`; execution awaits Gate 2 implementation authorization)*.
2. `auth_service.dart` (secure token & CA trust persistence/integrity check, migration state machine, dual ports).
3. `secure_http_client.dart` (Dart `HttpClient` + `SecurityContext(withTrustedRoots: false)`, leaf SAN/hostname check, redirect rejection, typed errors).
4. `api_service.dart` + `tavily_search_service.dart` (dual-port routing, Bearer auth, free-only backend-only routing).
5. `system_health_service.dart`, `pairing_screen.dart`, `settings_screen.dart`, `home_screen.dart`, `chat_screen.dart`.
6. `widget_test.dart` + `auth_api_service_test.dart` + static manifest/lint checks.

---

## 13. Test and Acceptance Matrix (Not Executed)
- **Transport and TLS:** HTTP URLs rejected (`InsecureTransportException`); valid single-cert `CERTIFICATE` PEM (`X509Certificate`) + leaf SAN accepted; 0-cert or multi-cert PEM bundles, non-`CERTIFICATE` PEM block types, malformed PEM delimiters, invalid Base64/DER, duplicate X.509 extension OIDs, unsupported critical extensions (`UnimplementedError` fail-closed), wrong CA, expired CA, missing `BasicConstraints` or `cA == false`, `KeyUsage` present with `keyCertSign == false`, leaf SAN mismatch, DNS-vs-IP SAN confusion, and CN-only certs rejected; redirects (`301`/`302`/`307`/`308`) rejected; API (`3000`) and Bridge (`3001`) never conflated; Dart `HttpClient` uses `SecurityContext(withTrustedRoots: false)` independently of `network_security_config.xml`.
- **Authentication, CA Persistence & Fingerprint Canonicalization:** `Authorization: Bearer` sent on backend-enforced endpoints and `/api/tavily/updates` (noting backend does not yet enforce auth on `/api/tavily/updates`); `401` clears token and prompts re-pairing; migration succeeds with verified read-back and deletes plaintext; interrupted/failed migration never retains plaintext; canonical 64-lowercase-hex SHA-256 fingerprint computed over the original Base64-decoded certificate DER bytes (never over a re-encoded certificate object) and verified on initial confirmation, load, and CA replacement (with user-input colon/whitespace/case normalization rejecting invalid characters or non-64-hex lengths); unpair calls `revokeToken()` and wipes secure storage.
- **Free-Only Policy:** Zero requests to `generativelanguage.googleapis.com` or `api.tavily.com`; backend outage/timeout/`401` throws typed error with zero commercial fallback.
- **UI & Regression:** `PairingScreen` & `SettingsScreen` show dual ports and CA fingerprint; `SystemHealthService` distinguishes API vs Bridge; zero secret leakage; `flutter test` passes `widget_test.dart` and `auth_api_service_test.dart`.

---

## 14. Risks, Limitations, and Pending Owner Decisions
1. **Decision A — X.509 PEM Parsing Dependency (`x509_plus: 1.0.0`):** **APPROVED** with mandatory caller-side safeguards (published archive SHA-256: `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`; unknown critical extensions fail closed with `UnimplementedError`). *Implementation, `pubspec.yaml`, and bounded `pubspec.lock` updates remain unauthorized until Gate 2 implementation authorization.*
2. **Decision B — Tavily Endpoint Authentication (Pending Decision):** Whether to add `@require_authenticated_principal` to `/api/tavily/updates` in `server/blueprints/research.py` (`L190-191`) remains **PENDING** (separate from Android Companion Gate 2 scope).
3. **Decision C — Accessibility-Service Removal (Pending Scope Decision):** Whether to remove the obsolete `NexusAccessibilityService.kt` and its associated references (`accessibility_service_config.xml`, `MainActivity.kt:102-104, 343-344`, `AndroidManifest.xml:43-53`) remains **PENDING** (separate owner scope decision).
4. **Unverified Live Runtime:** Live Android-to-PC TCP/HTTPS connectivity and live `pc_bridge.py` HTTPS proxy behavior must be verified outside the Windows sandbox before Gate 2 acceptance (`test_11` skipped on `WinError 10013`).
5. **Other Deferred/Pending Scope:** `ALLOWED_ORIGINS` (`OD-3`) and Cheroot/Tier 5 (`OD-5`) remain pending/deferred.

---

## 15. Explicit Authorization Boundary
This specification records owner approval of Decision A (`x509_plus: 1.0.0` with mandatory caller-side safeguards), but does **not** authorize dependency installation/resolution (`pubspec.yaml` / `pubspec.lock` / `flutter pub get`), Android/backend source edits, test/build execution, `.env`/canonical datastore access, or Git mutations. Upon separate explicit owner implementation authorization, `pubspec.lock` may change **only** within the bounded dependency-resolution scope for `flutter_secure_storage`, `x509_plus: 1.0.0`, and optional direct `crypto` (only if `package:crypto/crypto.dart` is used), preserving existing compatible locked versions without unrelated upgrades.
