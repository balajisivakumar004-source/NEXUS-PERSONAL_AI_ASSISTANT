# NEXUS — SECURE FIRST-RUN OWNER RECOVERY REPORT
## Phase 1.4 Authentication Controlled Remediation

---

### 1. Root Cause Confirmation
- During Sub-Phase 1.4 automated verification at `2026-10-21T06:46:44.764719+00:00` (`12:16:44 IST`), test `test_07_live_authentication_and_session` in `scratch/test_subphase_1_4_auth_security.py` issued a live HTTP request to `POST /api/auth/setup` on `http://127.0.0.1:3000`.
- Because test storage lacked directory isolation from production storage, this test initialized `data/auth/user_credentials.json` with test owner `nexus_admin` and test credentials, permanently consuming the initial bootstrap token.
- Additionally, a race condition in `ultron_hud.html` caused early 401 responses from background telemetry polling to render the login modal before `/api/auth/status` resolved, while `<input id="nexus-auth-user">` hardcoded `value="nexus_admin"`.
- When the legitimate owner attempted to access NEXUS, their passkey attempts failed, triggering the 5-minute sliding-window rate limit lockout.

---

### 2. Test-Created Owner Verification
- **Audit Timestamp**: `2026-10-21T06:46:44.764719+00:00`
- **Audit Event**: `AUTH_SETUP_SUCCESS` (recorded from `127.0.0.1`)
- **Metadata**: Created file size `274 bytes`, PBKDF2-HMAC-SHA256 password record with 600,000 iterations, role `ADMIN`.
- **Test File Source**: `scratch/test_subphase_1_4_auth_security.py` lines 228-235.
- **User Confirmation**: The project owner confirmed they had never enrolled or set a master passkey.
- **Conclusion**: The account was 100% verified as an unintended artifact of automated test execution.

---

### 3. Active Authentication Storage Path
- **Resolved Directory**: `C:\Users\balaj\Downloads\NEXUS_project\data\auth`
- **Environment Override**: `NEXUS_AUTH_DIR` (currently unset; defaults safely to canonical `data/auth`).

---

### 4. Backup Verification
Prior to state modification, a verified backup was created outside git tracking under:
`data/auth/backups/pre_recovery_20261022_155600/`

**Backup Integrity Check (SHA-256 Verified)**:
- `user_credentials.json`: 274 bytes — Hash Match: Confirmed (100%)
- `sessions.db`: 24,576 bytes — Hash Match: Confirmed (100%)
- `auth_audit.log`: 137,493 bytes — Hash Match: Confirmed (100%)

---

### 5. Files Changed
1. `core/auth/credential_store.py`:
   - Added `NEXUS_AUTH_DIR` environment support and in-place `reconfigure()`.
   - Added non-sensitive metadata accessor `get_setup_state()`.
2. `core/auth/session_manager.py`:
   - Added `NEXUS_AUTH_DIR` environment support and in-place `reconfigure()`.
3. `core/auth/auth_audit.py`:
   - Added `NEXUS_AUTH_DIR` environment support and in-place `reconfigure()`.
4. `core/auth/decorators.py`:
   - Added `reset_auth_singletons()` for dynamic in-place test sandboxing.
5. `server/server.py`:
   - Blocked static file routes from serving sensitive paths (`data/auth/*`, `bootstrap_token`, `user_credentials`, `.env`, `.git`, `data/vault`).
6. `ultron_hud.html`:
   - Replaced uncoordinated auth status state with race-free `fetchNexusAuthStatus()` promise caching.
   - Removed hardcoded `value="nexus_admin"` from operator input field.
   - Modal now dynamically adapts between `// FIRST-RUN OWNER BOOTSTRAP //` and `// NEXUS SECURITY GATE //`.
7. `scratch/test_subphase_1_4_auth_security.py`:
   - Removed live production `POST /api/auth/setup` mutation.
8. `tests/test_auth_first_run.py`:
   - Created dedicated 8-test verification suite with temporary directory sandboxing.

---

### 6. Session Revocation Outcome
- **Test Sessions Deleted**: 4 active/stale test sessions purged from `data/auth/sessions.db`.
- **Active Sessions**: 0 remaining.
- **Revocation Status**: All previous test cookies, session tokens, and Bearer tokens are permanently invalidated.

---

### 7. Bootstrap Readiness
- Test account was moved to `data/auth/user_credentials.json.archived_test_account`.
- Brand new cryptographically secure 32-byte (64 hex character) one-time token generated via `secrets.token_hex(32)`.
- Token persisted to `data/auth/bootstrap_token`.
- Live endpoint `GET /api/auth/status` verifies:
  `{"authenticated": false, "bootstrap_pending": true, "configured": false, "success": true}`

---

### 8. Windows ACL Verification
File permissions on `data/auth/` and `data/auth/bootstrap_token` inspected via `icacls`:
- `NT AUTHORITY\SYSTEM`: Full Control `(F)`
- `BUILTIN\Administrators`: Full Control `(F)`
- `LAPTOP-V3U20HUC\balaj`: Full Control `(F)`
- Broad user groups (`Users`, `Everyone`) have NO permissions.
- Direct web access via `http://127.0.0.1:3000/data/auth/bootstrap_token` returns `HTTP 403 Forbidden`.

---

### 9. Frontend First-Run Behavior
- Upon opening the NEXUS HUD (`http://127.0.0.1:3000/`), `fetchNexusAuthStatus()` evaluates `configured: false`.
- The modal automatically displays:
  - Header: `// FIRST-RUN OWNER BOOTSTRAP //`
  - Subtitle: `Enrolling master owner credentials. Retrieve the one-time token from data/auth/bootstrap_token.`
  - Inputs: One-Time Bootstrap Token, Operator ID / Username, Create Master Passkey (Min 8 chars).
  - Button: `Enroll Owner Credentials`.

---

### 10. Tests Executed & Results
```
Test Suite                                         Passed / Total    Result
---------------------------------------------------------------------------
tests/test_auth_first_run.py                            8 / 8         PASS
scratch/test_subphase_1_4_auth_security.py            13 / 13         PASS
scripts/test_subphase_1_5_decommissioning.py           17 / 17         PASS
---------------------------------------------------------------------------
Total Verification:                                    38 / 38 (100%) PASS
```

---

### 11. Preserved Project Data
- AI Brain and Multi-Provider Routing (Gemini, Groq, NVIDIA, DeepSeek)
- Conversation history and long-term memory (`data/conversations.json`, `data/nexus_memory.json`)
- NEXUS Shield incident databases and threat models (Phases 1–5)
- Vault service encrypted files (`data/vault/`)
- Web HUD layouts, CSS, Three.js Plasma Orb shaders and animations
- Calendar and scheduler data (`data/calendar_events.json`, `data/reminders.json`)
- Generic PC Control remains strictly decommissioned (HTTP 410 / 403)
- Android ADB companion and Voice Chat remain strictly deferred

---

### 12. Known Limitations
- The one-time bootstrap token is valid for a single enrollment operation only.
- Once enrollment is completed, `data/auth/bootstrap_token` is unlinked and destroyed immediately. Subsequent requests to `/api/auth/setup` return `HTTP 403 Forbidden`.

---

### 13. Rollback Procedure
If rollback to the test-created state is ever required:
1. Stop the backend server: `Get-Process python* | Stop-Process`
2. Remove the fresh bootstrap token: `Remove-Item data\auth\bootstrap_token -Force`
3. Restore the backup record:
   `Copy-Item data\auth\backups\pre_recovery_20261022_155600\user_credentials.json data\auth\user_credentials.json -Force`
   `Copy-Item data\auth\backups\pre_recovery_20261022_155600\sessions.db data\auth\sessions.db -Force`
4. Restart the server: `python -u server/server.py`

---

### 14. Owner Enrollment Instructions
1. Open the local terminal or file explorer on your Windows PC.
2. Read the one-time bootstrap token from:
   `data/auth/bootstrap_token`
   *(In PowerShell: `Get-Content data\auth\bootstrap_token`)*
3. Navigate to the NEXUS HUD in your web browser:
   `http://127.0.0.1:3000/`
4. In the **`// FIRST-RUN OWNER BOOTSTRAP //`** modal:
   - Paste the **One-Time Bootstrap Token**.
   - Enter your desired **Operator ID / Username**.
   - Create your secure **Master Passkey** (minimum 8 characters).
5. Click **Enroll Owner Credentials**.
6. Enrollment will complete instantly, store your salted PBKDF2 passkey record, issue your secure session cookie, and unlock the NEXUS HUD.

---

### 15. Final Recovery Status

```
================================================================================
STATUS: AWAITING OWNER ENROLLMENT
================================================================================
The environment has been safely prepared, test accounts archived, sessions 
revoked, and a fresh bootstrap token issued. Execution is paused to allow the 
real owner to complete first-run enrollment directly in the local interface.
================================================================================
```
