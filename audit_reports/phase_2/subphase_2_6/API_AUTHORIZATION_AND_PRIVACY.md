# NEXUS Shield Sub-Phase 2.6: API Authorization & Privacy Safeguards

## 1. Authentication & Elevated Authorization Architecture
NEXUS Shield endpoints are secured through a multi-layered defense-in-depth model:

### Security Layers
1. **Owner Session Authentication**:
   - Every request is validated by `get_request_session()` against `sessions.db`.
   - Supports HTTP-only Secure session cookie `nexus_session` and `Authorization: Bearer <token>`.
2. **Elevated ADMIN Role Enforcement**:
   - `ADMIN_PREFIXES` in `server/server.py` guards all mutating Shield routes:
     - `/api/shield/policies`
     - `/api/shield/actions`
     - `/api/shield/trust`
     - `/api/shield/devices/enroll`
     - `/api/shield/devices/revoke`
     - `/api/shield/mode`
   - Requests from non-ADMIN sessions or unauthenticated callers immediately return `403 Forbidden` (`code: 403`).
3. **Anti-CSRF Verification**:
   - All state-mutating requests (`POST`, `PUT`, `DELETE`) require `X-CSRF-Token` matching the session's cryptographically derived CSRF token.
4. **Session Isolation**:
   - Challenge tokens and defensive actions are strictly isolated per session. Attempts to verify a challenge with a different active session fail with `CHALLENGE_SESSION_MISMATCH`.

---

## 2. Privacy & Redaction Standards
To safeguard owner confidentiality and system telemetry:
- **USB Serial Redaction**: Hardware serial numbers are hashed to non-reversible SHA-256 digests (`id_hash`).
- **Path Sanitization**: User-identifiable home directory paths (`C:\Users\<username>\...`) are preserved for local inspection only and never transmitted to external AI endpoints.
- **Credential & Secret Protection**: Challenge tokens, API keys, and session secrets are NEVER logged in console logs, audit logs, or error responses.
- **Decommissioned PC Control**: Endpoints under `/api/pc/*` remain permanently contained and disabled.

---

## 3. Automated & Browser Verification
- **Unit Test 13 (`test_13_csrf_enforcement_on_mutations`)**: Confirms mutating requests without valid CSRF headers are rejected.
- **Unit Test 18 (`test_18_session_isolation_and_cross_session_protection`)**: Confirms session cross-talk is prevented.
- **Unit Test 20 (`test_20_generic_pc_control_remains_retired`)**: Confirms all legacy PC control endpoints return 403 Forbidden.
- **Playwright Test 6 (`test_06_generic_pc_control_permanently_retired`)**: Dispatches browser `fetch` to `/api/pc/action` and asserts immediate 403 Forbidden with containment metadata.
