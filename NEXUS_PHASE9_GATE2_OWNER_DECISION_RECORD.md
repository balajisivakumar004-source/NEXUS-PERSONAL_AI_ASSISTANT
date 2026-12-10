# NEXUS — PHASE 9 GATE 2
# OWNER DECISION RECORD

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Status:** `PHASE 9 — CLOSED WITH DOCUMENTED LIMITATIONS (Owner Closure Decision: 2026-12-06); Gate 1 & Gate 2 Accepted with Limitations; OD-2/OD-3/OD-4/OD-5 & Unverified Items Transferred to Phase 10 / Pre-Release Follow-Up — NO NEW IMPLEMENTATION OR RELEASE AUTHORIZED`

---

## 1. Recorded Owner Decisions (`OD-G2-1` through `OD-G2-3`)

### `OD-G2-1` — Secure Companion Token Storage
- **Historical Owner Design Decision:** **APPROVED** *(initial record covered storage architecture and dependency proposal only; did not by itself authorize package installation or implementation).*
- **Reconciled Implementation & Verification Status:** **IMPLEMENTED — PASS WITH LIMITATIONS** *(subsequent implementation authorized and completed; Flutter unit/widget suite `task-83900` passed `16/16` per `NEXUS_PHASE9_GATE2_FINAL_OWNER_ACCEPTANCE_READINESS_ASSESSMENT.md`; live Android Keystore & migration runtime verification `STO-01`–`STO-07` remains **NOT VERIFIED**).*

Mandatory requirements:
- Store authentication tokens in `flutter_secure_storage` (Android Keystore-backed), not plaintext `SharedPreferences`.
- Define a controlled migration from existing `SharedPreferences` tokens.
- Validate migrated tokens before treating migration as successful.
- If migration fails, fail closed and require re-pairing.
- Do not silently retain plaintext token copies after successful migration.
- Do not expose tokens in logs, diagnostics, exceptions, or UI messages.
- Do not weaken backend token expiry or revocation enforcement.

### `OD-G2-2` — Companion CA Onboarding
- **Historical Owner Design Decision:** **APPROVED WITH SECURITY CONDITIONS** *(initial record covered onboarding design and security contract only; did not by itself authorize implementation).*
- **Reconciled Implementation & Verification Status:** **IMPLEMENTED — PASS WITH LIMITATIONS** *(subsequent implementation authorized and completed; `PairingScreen` & `SecureHttpClient` verified in Flutter unit/widget suite `task-83900` [`16/16`], and Python dual-listener TLSv1.3/SAN/downgrade/HTTP rejection verified in `NEXUS_PHASE9_GATE2_DUAL_LISTENER_RUNTIME_VERIFICATION_REPORT.md`; live Android BoringSSL & CA onboarding runtime verification `TLS-01`–`TLS-15` remains **NOT VERIFIED**).*

Mandatory requirements:
- Accept a PEM Root CA certificate through a clearly defined `PairingScreen` onboarding flow.
- Calculate and display its SHA-256 fingerprint.
- Require the user to compare it against a fingerprint obtained through an independently trusted channel.
- Do not treat a fingerprint displayed from the same imported certificate as independent proof of trust.
- Validate certificate structure, CA `BasicConstraints`, `keyCertSign` usage, and validity period.
- Enforce hostname and IP SAN verification against the actual paired endpoint.
- Reject expired certificates, malformed certificates, invalid CA certificates, fingerprint mismatches, and SAN mismatches.
- Never implement trust-all TLS, hostname-check bypasses, or automatic trust of arbitrary certificates.
- Do not silently replace an already trusted CA.
- Define safe CA replacement and re-pairing behavior.

### `OD-G2-3` — Strict Free-Only Backend Routing
- **Historical Owner Design Decision:** **APPROVED** *(initial record covered routing policy and intended removal only; did not by itself authorize implementation).*
- **Reconciled Implementation & Verification Status:** **IMPLEMENTED — PASS WITH LIMITATIONS** *(subsequent implementation authorized and completed; direct client Gemini/Tavily calls & client-side keys removed, free-only backend routing preserved, and unit-tested in `task-83900` [`16/16`]; live Android `API-01`–`API-05` verification remains **NOT VERIFIED**).*

Mandatory requirements:
- All Gemini/provider requests must go through the NEXUS backend.
- All Tavily search requests must go through the NEXUS backend.
- Remove client-side direct calls to `generativelanguage.googleapis.com`.
- Remove client-side direct calls to `api.tavily.com`.
- Remove reliance on client-side Gemini and Tavily API keys.
- Backend unavailability must produce a typed failure; it must never trigger direct provider access.
- Preserve the existing free-only provider-routing policy.
- Do not introduce alternative commercial-provider fallbacks on the Android client.

### Decision A — X.509 / ASN.1 Dependency (`x509_plus 1.0.0`)
- **Historical Owner Dependency Decision:** **APPROVED WITH MANDATORY CALLER-SIDE SAFEGUARDS** *(initial record covered dependency selection only; did not by itself authorize `pubspec.yaml` modification, dependency installation, or implementation).*
- **Reconciled Implementation & Verification Status:** **IMPLEMENTED — PASS WITH LIMITATIONS** *(subsequent implementation authorized and completed with all caller-side safeguards verified in Flutter unit/widget suite `task-83900` [`16/16`] per `NEXUS_PHASE9_GATE2_FINAL_OWNER_ACCEPTANCE_READINESS_ASSESSMENT.md`; live Android BoringSSL/device runtime verification remains **NOT VERIFIED**).*

Approved artifact identity:
- **Package / Version:** `x509_plus: 1.0.0`
- **Published `pub.dev` Archive SHA-256:** `7ee0fe9516f02ad9541f7731b82477b88c712806b145879bda2cdde9b8254116`
- **Audit Finding Preserved:** `x509_plus 1.0.0` rejects unknown critical extensions by throwing `UnimplementedError` (fail-closed) rather than silently ignoring them.

Mandatory caller-side safeguards:
1. Accept exactly one PEM certificate block. Require the block type to be `CERTIFICATE` and the parsed result to be an `X509Certificate`.
2. Reject duplicate X.509 extension OIDs. Require `BasicConstraints` to be present with `cA == true`. Enforce `keyCertSign == true` when `KeyUsage` is present.
3. Calculate SHA-256 over the original Base64-decoded certificate DER bytes. Do not fingerprint a re-encoded certificate object.
4. Preserve all existing Gate 2 certificate validity, private CA trust, fingerprint confirmation, and server leaf SAN verification requirements.
5. Fail closed on malformed certificates, invalid constraints, expired certificates, fingerprint mismatches, or unsupported critical extensions.

### Recorded Scope & Hardening Decisions (Decisions B, C, OD-3, and OD-5)
- **Decision B — Tavily Endpoint Authentication:**
  - *Historical Owner Decision:* **APPROVED** — require `@require_authenticated_principal` on `/api/tavily/updates` in `server/blueprints/research.py` (`L190-191`); initial record noted backend source modification awaited separate implementation authorization.
  - *Reconciled Current Status:* **`IMPLEMENTED — PASS WITH LIMITATIONS`** *(subsequent bounded 7-path implementation authorization granted; implemented and documented in `NEXUS_PHASE9_GATE2_DECISIONS_B_C_IMPLEMENTATION_REPORT.md`; independently audited in `NEXUS_PHASE9_GATE2_DECISIONS_B_C_INDEPENDENT_AUDIT.md` with `task-85361` `RC=0` confirming unauthenticated `GET`/`POST` `401`, companion Bearer `GET`/`POST` `200`, and web-session `GET` `200`; authenticated web-session `POST` with CSRF is inferred via shared `@require_auth`, with optional direct test retained as a minor gap).*
- **Decision C — Accessibility-Service Removal:**
  - *Historical Owner Decision:* **CONDITIONALLY APPROVED** — remove obsolete `NexusAccessibilityService.kt` and references in `accessibility_service_config.xml`, `MainActivity.kt`, and `AndroidManifest.xml`, subject to confirming zero native Kotlin/Dart feature dependency prior to separate implementation authorization.
  - *Reconciled Current Status:* **`IMPLEMENTED — PASS`** *(dependency condition satisfied by static Dart & Kotlin inspection confirming `NexusAccessibilityService` was an obsolete no-op stub and WhatsApp `ACTION_VIEW`/`ACTION_SEND` intents are independent [`NEXUS_PHASE9_GATE2_REMAINING_OWNER_DECISIONS_READINESS_AUDIT.md`]; subsequent bounded 7-path implementation authorization granted; completed in `NEXUS_PHASE9_GATE2_DECISIONS_B_C_IMPLEMENTATION_REPORT.md`; independently audited in `NEXUS_PHASE9_GATE2_DECISIONS_B_C_INDEPENDENT_AUDIT.md` with `0` static references, `6/6` Android XMLs valid, and WhatsApp channel/intents preserved; Kotlin/Gradle APK build and live Android runtime remain outstanding).*
- **OD-3 — CORS Frontend-Origin Verification (`DEFERRED OUTSIDE PHASE 9 GATE 2`):**
  - Reason: Authoritative production/staging frontend origins are not currently available; do not invent, infer, or substitute origins.
  - `server/server.py` and `ALLOWED_ORIGINS` (`L187-194`) must remain unchanged.
  - Existing localhost HTTP origins (`http://localhost` / `http://127.0.0.1`) are **not** production/staging origin verification.
  - No wildcard CORS configuration (`*`) is authorized.
  - OD-3 remains a tracked security follow-up; future implementation requires authoritative owner-provided origins and separate explicit implementation authorization.
- **OD-5 — Cheroot & Tier 5 Production Runtime (`DEFERRED`):**
  - Cheroot installation and Tier 5 production WSGI runtime verification remain **DEFERRED** (unchanged from Gate 1).

---

## 2. Shared Security and Architecture Requirements
All future Gate 2 specifications and implementations must enforce:
- API traffic uses the backend API port (`3000`).
- Bridge traffic uses the companion bridge port (`3001`).
- API and bridge ports must not be conflated.
- HTTPS is mandatory for both communication paths.
- Redirects must not downgrade transport or bypass endpoint validation.
- Bearer authentication must be applied to protected endpoints, including chat where required by the backend contract.
- Authentication failures must produce typed errors and safe re-pairing behavior.
- No secrets or private key material may be logged.

---

## 3. Historical Authorization Boundaries & Reconciled Governance Lifecycle

### Historical Initial-Decision Boundaries (Preserved)
At the time the initial owner decisions were recorded, they did **NOT** by themselves authorize:
- Android or backend source-code changes.
- Package installation or dependency changes (`pubspec.yaml` / `flutter pub get`).
- Test execution or application builds.
- Accessibility-service deletion or decommissioning without satisfying Decision C's dependency-verification condition and obtaining separate implementation authorization.
- Backend `/api/tavily/updates` or `ALLOWED_ORIGINS` source edits without separate implementation authorization.
- Git staging, commits, pushes, or branch changes.
- Production datastore access or modification.
- Gate 2 implementation commencement, Gate 2 acceptance, or release approval.

### Reconciled Governance Separation
*(Owner approval, implementation authorization, implementation completion, independent verification, and final Gate 2 acceptance are distinct governance events.)*

| Item | Owner Design / Policy Approval | Implementation Authorization | Implementation Completion | Independent Verification | Final Gate 2 Acceptance |
|---|---|---|---|---|---|
| **`OD-G2-1` (Secure Storage)** | Approved | Granted (subsequent Gate 2 authorization) | Complete | `PASS WITH LIMITATIONS` (`task-83900`: `16/16` unit/widget; live `STO-01`–`STO-07` **NOT VERIFIED**) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`OD-G2-2` (CA Onboarding & TLS)** | Approved w/ conditions | Granted (subsequent Gate 2 authorization) | Complete | `PASS WITH LIMITATIONS` (`task-83900` + Python TLSv1.3; live Android `TLS-01`–`TLS-15` **NOT VERIFIED**) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`OD-G2-3` (Free-Only Routing)** | Approved | Granted (subsequent Gate 2 authorization) | Complete | `PASS WITH LIMITATIONS` (`task-83900`: `16/16`; live Android `API-01`–`API-05` **NOT VERIFIED**) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`Decision A` (`x509_plus 1.0.0`)** | Approved w/ safeguards | Granted (subsequent Gate 2 authorization) | Complete | `PASS WITH LIMITATIONS` (`task-83900`: `16/16`; live Android BoringSSL **NOT VERIFIED**) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`Decision B` (`/api/tavily/updates`)** | Approved | Granted (7-path bounded authorization) | Complete | `PASS WITH LIMITATIONS` (`task-85361` `RC=0`; web `POST` CSRF inferred) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`Decision C` (Accessibility Removal)** | Conditionally approved | Condition verified; granted (7-path bounded authorization) | Complete | `PASS` (`0` static refs, `6/6` XML valid; Gradle/live Android **NOT VERIFIED**) | `ACCEPTED WITH LIMITATIONS` (`2026-12-06`) |
| **`OD-3` (CORS Origins)** | Conditionally approved -> **Deferred** | **Not authorized** (`server/server.py` unchanged) | Not implemented | N/A (not implemented, verified, or waived) | `DEFERRED OUTSIDE PHASE 9 GATE 2` |
| **`OD-5` (Cheroot / Tier 5)** | **Deferred** | **Not authorized** | Not implemented | N/A (not implemented, verified, or waived) | `DEFERRED` |

---

## 4. Formal Gate 2 Acceptance Record & Retained Verification Limitations (Not Waived)
- **Formal Gate 2 Acceptance:** **`ACCEPTED WITH LIMITATIONS`** (explicit owner decision recorded on **`2026-12-06`** for the completed Gate 2 scope).
- **Explicit Non-Waiver & Scope Boundary:** This formal acceptance of Gate 2 does **not** waive any outstanding verification requirement below and does **not** authorize additional implementation, production certification, or NEXUS release.

---

## 5. Formal Phase 9 Closure Record (`2026-12-06`)
- **Phase 9 Status:** **`CLOSED WITH DOCUMENTED LIMITATIONS`** (explicit owner closure decision recorded on **`2026-12-06`**).
- **Accepted Phase 9 Scope References:**
  - **Gate 1:** `PHASE 9 GATE 1 — ACCEPTED WITH LIMITATIONS` (`NEXUS_PHASE9_GATE1_OWNER_ACCEPTANCE_RECORD.md`).
  - **Gate 2:** `PHASE 9 GATE 2 — ACCEPTED WITH LIMITATIONS` (`2026-12-06`, recorded in this document and `NEXUS_PHASE9_GATE2_FINAL_OWNER_ACCEPTANCE_READINESS_ASSESSMENT.md`).
- **Carry-Forward Register (Transferred to Phase 10 / Pre-Release Follow-Up — Explicitly Unverified, Not Waived):**
  - Kotlin/Gradle compilation after Decision C.
  - Live Android device/emulator integration (`TLS-01`–`TLS-15`, `API-01`–`API-05`, `BRG-01`–`BRG-05`, `STO-01`–`STO-07`).
  - Android TLS/BoringSSL runtime verification.
  - Android Keystore and secure-storage runtime verification.
  - POSIX `flock` verification (`test_posix_flock_contention`).
  - Windows symlink verification (`test_symlink_rejected` `[WinError 1314]`).
  - Optional direct authenticated web-session `POST` CSRF test for Decision B.
  - **Deferred / Excluded Decisions:** **`OD-2`** (`server/phone_companion.html`, deferred/excluded in Gate 1), **`OD-3`** (`ALLOWED_ORIGINS` CORS, deferred outside Phase 9 Gate 2; `server/server.py` unchanged), **`OD-4`** (Ollama/SearXNG local HTTP, excluded in Gate 1), and **`OD-5`** (Cheroot / Tier 5 production WSGI, deferred).
- **Governance Separation:** Phase 9 closure (`CLOSED WITH DOCUMENTED LIMITATIONS`) applies solely to the defined Phase 9 Gate 1 + Gate 2 scope. It does **not** authorize Phase 10 implementation, does **not** constitute production certification, and does **not** approve final NEXUS product release (each requires separate explicit owner authorization).
