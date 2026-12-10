# NEXUS — PHASE 2, STEP 2.4
# DATABASE INTEGRITY INCIDENT — READ-ONLY FORENSIC INVESTIGATION
## SHIELD & AUTH TEST-INDUCED DATASTORE CHANGES
### STRICT READ-ONLY FORENSIC REPORT — OWNER DATA PROTECTION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**Authoritative Baseline HEAD:** `3dc170d0f522e4af6116ad860e25968254f1eaf5`  
**Investigation Timestamp:** 2026-11-22T15:05:00+05:30  
**Investigation Mode:** Strictly Read-Only (Zero Mutations, Zero Rollbacks, Zero Test Executions)

---

## 1. INVESTIGATION SCOPE AND READ-ONLY METHODS

### 1.1 Objective and Scope
This investigation was initiated following the observation that two production datastore files:
1. `data/nexus_shield.db` (NEXUS Shield trusted devices and device trust audit)
2. `data/auth/sessions.db` (NEXUS user session storage)

experienced SHA-256 hash mutations during the test execution phase of **Phase 2, Step 2.4: Shield & Auth Flask Blueprint Migration**.

The objective of this investigation is to:
- Establish conclusively what data was modified, added, or deleted.
- Trace the exact test operation and causal path responsible.
- Determine whether any legitimate owner or pre-existing production records were compromised.
- Assess the operational and security impact of the mutations.
- Evaluate safe recovery options without performing any unauthorized modification.
- Formulate architectural test-isolation recommendations to prevent recurrence.

### 1.2 Read-Only Methodology & Safety Safeguards
In accordance with strict safety mandates:
- **Zero Database Writes:** No `INSERT`, `UPDATE`, `DELETE`, `REPLACE`, `DROP`, `ALTER`, or `VACUUM` statements were executed against any database.
- **URI Read-Only Mode:** All SQLite queries were executed using Python's `sqlite3` driver with explicit read-only URI connections (`file:<path>?mode=ro`).
- **No Checkpointing / WAL Modification:** No operations modified journal, WAL, or SHM files.
- **Zero Test Runs:** No tests were executed during this investigation.
- **No Git State Alteration:** No Git checkouts, restores, resets, stages, or commits were performed.
- **Redaction of Sensitive Secrets:** All session token hashes and CSRF tokens have been safely redacted in this report.

---

## 2. INITIAL GIT AND WORKSPACE STATE

```
Repository Root:      C:\Users\balaj\Downloads\NEXUS_project
Current Branch:       rc1-readiness-assessment
Current Commit HEAD:  3dc170d0f522e4af6116ad860e25968254f1eaf5
Git Index Status:     0 staged changes
Git Tracked Status:   3 modified tracked files (server/server.py, core/providers/search_router.py, core/location_service.py)
Git Untracked Status: Step 2.4 Blueprint files (server/blueprints/*, tests/test_flask_blueprint_migration.py)
Datastore Git Status: data/*.db and data/auth/ are explicitly ignored by .gitignore (lines 32-45)
```

Other persistent datastores were verified for invariance:
- `data/auth/user_credentials.json`: `9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047` — **100% INVARIANT**
- `data/nexus_memory.json`: `d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a` — **100% INVARIANT**
- `data/conversations.json`: `13637e3d748765371aa4915546b4ed87601970d1b51031a1b87e39d114a7c3c0` — **100% INVARIANT**

---

## 3. CURRENT DATABASE AND SIDECAR HASHES

### 3.1 Shield Database (`data/nexus_shield.db`)
- **Reported Pre-Test Baseline SHA-256:** `0842ba93f8e66fb4c95c52c04a1baa12b24bf160933766966a058b9c79f251ab`
- **Current SHA-256:** `ecd3b3e90be05e5a2dcd8383a6c9de1b933d9e965b79e0ee3018cccb63358c7e`
- **Status:** **MUTATED** (Hash mismatch detected)
- **File Size:** 28,672 bytes (28 KB)
- **SQLite Pages:** 7 pages @ 4096 bytes/page
- **Freelist Count:** 0
- **Journal Mode:** `delete`
- **Filesystem Timestamps:**
  - `mtime`: `2026-11-22T08:34:47.744298Z` (14:04:47 IST)
  - `ctime`: `2026-10-25T14:12:22.125344Z`
- **Sidecar Status:**
  - `data/nexus_shield.db-wal`: **DOES NOT EXIST**
  - `data/nexus_shield.db-shm`: **DOES NOT EXIST**
  - `data/nexus_shield.db-journal`: **DOES NOT EXIST**

### 3.2 Authentication Sessions Database (`data/auth/sessions.db`)
- **Reported Pre-Test Baseline SHA-256:** `c95d3511702e9b58015774336d32f04bff9f3127008b1822102900c5dd7833c2`
- **Current SHA-256:** `e740647a2d544267ca420600dec5dbda538adf925209099a1e376c3089090df1`
- **Status:** **MUTATED** (Hash mismatch detected)
- **File Size:** 24,576 bytes (24 KB)
- **SQLite Pages:** 6 pages @ 4096 bytes/page
- **Freelist Count:** 3 (indicating previous deletions / reclaimed pages)
- **Journal Mode:** `delete`
- **Filesystem Timestamps:**
  - `mtime`: `2026-11-22T08:34:47.731272Z` (14:04:47 IST)
  - `ctime`: `2026-10-21T06:50:28.476956Z`
- **Sidecar Status:**
  - `data/auth/sessions.db-wal`: **DOES NOT EXIST**
  - `data/auth/sessions.db-shm`: **DOES NOT EXIST**
  - `data/auth/sessions.db-journal`: **DOES NOT EXIST**

---

## 4. SHIELD DATABASE FINDINGS (`data/nexus_shield.db`)

### 4.1 Schema Definition
The database contains two tables:
1. `shield_trusted_devices`:
   ```sql
   CREATE TABLE shield_trusted_devices (
       device_id TEXT PRIMARY KEY,
       name TEXT NOT NULL,
       vendor_id TEXT,
       product_id TEXT,
       trust_level TEXT NOT NULL,
       enrolled_at TEXT NOT NULL,
       enrolled_by TEXT NOT NULL,
       label TEXT,
       notes TEXT,
       updated_at TEXT NOT NULL
   );
   ```
2. `shield_device_trust_audit`:
   ```sql
   CREATE TABLE shield_device_trust_audit (
       id TEXT PRIMARY KEY,
       device_id TEXT NOT NULL,
       actor TEXT NOT NULL,
       action TEXT NOT NULL,
       previous_level TEXT,
       new_level TEXT,
       timestamp_utc TEXT NOT NULL,
       reason TEXT
   );
   ```

### 4.2 Complete Table Inventory
#### Table `shield_trusted_devices` (3 rows total):
| device_id | name | vendor_id | product_id | trust_level | enrolled_at | enrolled_by | label | notes | updated_at |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `USB_XYZ` | Device | *NULL* | *NULL* | **REVOKED** | 2026-10-25T14:16:18Z | admin | Device | *NULL* | **2026-11-22T08:34:47Z** |
| `USB_0781_5583_396A8FB2932E` | Audited SanDisk Ultra | 0781 | 5583 | **REVOKED** | 2026-10-25T14:24:30Z | security_admin | Audited SanDisk Ultra | Automated test validation device | 2026-10-25T14:29:15Z |
| `DEV-HTTP-TEST-01` | Secure USB Key | *NULL* | *NULL* | **REVOKED** | 2026-10-25T14:29:28Z | admin_user | Secure USB Key | *NULL* | 2026-10-25T14:29:28Z |

#### Table `shield_device_trust_audit` (56 rows total):
- Rows 1–54: Historical test audit entries created between 2026-10-25 and 2026-11-03.
- Rows 55–56: Appended during the Step 2.4 test run at `2026-11-22T08:34:47Z`:
  - **Row 55:** `id='aud_57b34c24fec4'`, `device_id='USB_XYZ'`, `actor='admin'`, `action='ENROLL_TRUSTED'`, `previous_level='REVOKED'`, `new_level='TRUSTED'`, `timestamp_utc='2026-11-22T08:34:47Z'`, `reason='Owner enrollment'`
  - **Row 56:** `id='aud_7cd9b3d42782'`, `device_id='USB_XYZ'`, `actor='admin'`, `action='REVOKE_TRUST'`, `previous_level='TRUSTED'`, `new_level='REVOKED'`, `timestamp_utc='2026-11-22T08:34:47Z'`, `reason='Owner revocation'`

### 4.3 Provenance of `USB_XYZ`
Forensic analysis reveals that `USB_XYZ` is **not a physical owner hardware device**. It is an automated test device ID created during Sub-Phase 2.3 development on `2026-10-25T14:16:18Z`. The audit log demonstrates 26 previous enroll-and-revoke cycles for `USB_XYZ` during earlier development runs (e.g. 2026-10-25, 2026-10-26, 2026-10-27, 2026-10-28, and 2026-11-03).
- **Pre-Test State:** `trust_level='REVOKED'`, `updated_at='2026-11-03T05:20:17Z'`.
- **Post-Test State:** `trust_level='REVOKED'`, `updated_at='2026-11-22T08:34:47Z'`.
- **Net Schema/Data Change:** `trust_level` is identical (`REVOKED`). Only `updated_at` was bumped, and 2 audit records were appended.

---

## 5. SESSIONS DATABASE FINDINGS (`data/auth/sessions.db`)

### 5.1 Schema Definition
```sql
CREATE TABLE sessions (
    session_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    role TEXT NOT NULL,
    csrf_token TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_activity REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);
```

### 5.2 Table Inventory (2 rows total)
*(Hashes and CSRF tokens partially redacted for security)*

| Column | Session Row 1 | Session Row 2 |
| :--- | :--- | :--- |
| `session_hash` (redacted) | `ba8188c599...ceeb98` | `38bd2e6a91...b23345` |
| `username` | `admin` | `admin` |
| `role` | `ADMIN` | `ADMIN` |
| `csrf_token` (redacted) | `-Gl_Jl...` | `_t6t1q...` |
| `created_at` (epoch) | `1795336444.6769853` | `1795336487.4347300` |
| `created_at` (UTC) | `2026-11-22 08:34:04.67 UTC` | `2026-11-22 08:34:47.43 UTC` |
| `last_activity` (UTC) | `2026-11-22 08:34:04.67 UTC` | `2026-11-22 08:34:47.72 UTC` |
| `expires_at` (UTC) | `2026-11-23 08:34:04.67 UTC` | `2026-11-23 08:34:47.43 UTC` |
| `revoked` | `0` (Active) | `0` (Active) |

Prior to these two insertions, `data/auth/sessions.db` had **0 active sessions**.

---

## 6. EXACT RECORDS AFFECTED (WITH SECRETS REDACTED)

1. **`data/nexus_shield.db`:**
   - Table `shield_trusted_devices`: Record with `device_id='USB_XYZ'`. Field `updated_at` changed from `'2026-11-03T05:20:17Z'` to `'2026-11-22T08:34:47Z'`. All other fields (`device_id`, `name`, `vendor_id`, `product_id`, `trust_level`, `enrolled_at`, `enrolled_by`, `label`, `notes`) remained completely identical.
   - Table `shield_device_trust_audit`: Two records inserted:
     - `aud_57b34c24fec4` (`2026-11-22T08:34:47Z`, action: `ENROLL_TRUSTED`, device: `USB_XYZ`)
     - `aud_7cd9b3d42782` (`2026-11-22T08:34:47Z`, action: `REVOKE_TRUST`, device: `USB_XYZ`)

2. **`data/auth/sessions.db`:**
   - Table `sessions`: Two records inserted:
     - Session 1: `session_hash='ba8188c5...ceeb98'`, `username='admin'`, `role='ADMIN'`, created at `2026-11-22 08:34:04 UTC`.
     - Session 2: `session_hash='38bd2e6a...b23345'`, `username='admin'`, `role='ADMIN'`, created at `2026-11-22 08:34:47 UTC`.

---

## 7. TEST CAUSALITY EVIDENCE

### 7.1 Direct Code Causality Trace
Forensic analysis traced the exact test suite execution to:
`tests/test_shield_endpoint_access_hardening.py`

Specifically:
- **Clarification on `test_12_owner_trust_enrollment_and_revocation`:**  
  While the incident briefing hypothesized `test_12` as the originating test, source inspection proves that `test_12` operates strictly against `self.trust_mgr`, which is initialized in `setUp()` to an isolated temporary file: `os.path.join(self.test_dir, "test_shield.db")`. `test_12` **did not mutate** `data/nexus_shield.db`.
- **The True Originating Test: `test_20_api_endpoints_role_and_contract`:**  
  In lines 429–480 of `tests/test_shield_endpoint_access_hardening.py`, `test_20_api_endpoints_role_and_contract` tests the live Flask routes via `app.test_client()`:
  ```python
  def test_20_api_endpoints_role_and_contract(self):
      from server.server import app
      from core.auth import session_manager
      auth_token, csrf_token = session_manager.create_session("admin", role="ADMIN")
      ...
      res = client.post(
          "/api/shield/devices/enroll",
          json={"device_id": "USB_XYZ", "name": "Device"},
          headers=auth_headers
      )
      ...
      res = client.post(
          "/api/shield/devices/revoke",
          json={"device_id": "USB_XYZ"},
          headers=auth_headers
      )
  ```

### 7.2 Why Production Datastores Were Hit
1. **Un-mocked Global Singletons in Test:**
   - In `test_20_api_endpoints_role_and_contract`, `from core.auth import session_manager` imports the global singleton instance.
   - `core/auth/session_manager.py` defines the default path as:
     `db_path = PROJECT_ROOT / "data" / "auth" / "sessions.db"`.
   - Calling `session_manager.create_session("admin", role="ADMIN")` directly executed an `INSERT` into the production `data/auth/sessions.db`.
2. **Flask Route Handlers Use Production Singletons:**
   - When `client.post("/api/shield/devices/enroll")` and `client.post("/api/shield/devices/revoke")` were invoked, the route handlers in `server/blueprints/shield.py` (and previously `server/server.py`) invoked:
     `shield_monitor_service.trust_manager.enroll_device(...)` and `shield_monitor_service.trust_manager.revoke_device(...)`.
   - `shield_monitor_service` is a module-level singleton in `core/shield_monitor_service.py` whose `trust_manager` defaults to:
     `PROJECT_ROOT / "data" / "nexus_shield.db"`.
3. **Execution Timeline Correlation:**
   - Run 1 at `08:34:04 UTC`: Created Session 1 in `sessions.db`.
   - Run 2 at `08:34:47 UTC`: Created Session 2 in `sessions.db`, enrolled `USB_XYZ` (audit row 55), and revoked `USB_XYZ` (audit row 56) in `nexus_shield.db`.
   - Filesystem mtimes match `08:34:47Z` down to the sub-second.

---

## 8. LEGITIMATE-DATA IMPACT ASSESSMENT

### 8.1 Shield Database (`data/nexus_shield.db`)
- **Legitimate Owner Hardware Integrity:** **UNTOUCHED (0 impact).**
- There are no personal owner devices registered in `nexus_shield.db`. All three devices in the table (`USB_XYZ`, `USB_0781_5583_396A8FB2932E`, and `DEV-HTTP-TEST-01`) are legacy synthetic test artifacts from October 2026 development.
- `USB_XYZ` was enrolled and immediately revoked in the same test function. Its pre-test trust status was `REVOKED`, and its post-test trust status remains `REVOKED`.
- No user policies, security configurations, or owner records were deleted or altered.

### 8.2 Sessions Database (`data/auth/sessions.db`)
- **Legitimate User Sessions Integrity:** **UNTOUCHED (0 impact).**
- Prior to the test run, there were 0 active sessions in the database.
- No existing owner session tokens, credentials, or sessions were deleted, invalidated, or overwritten.

---

## 9. SECURITY IMPACT ASSESSMENT

### 9.1 Shield Security State
- `USB_XYZ` has `trust_level='REVOKED'`.
- NEXUS Shield policy blocks and raises security alerts on any device with status `REVOKED`.
- The device has zero authorization privileges and bypasses zero security controls.
- **Risk Level: NONE.**

### 9.2 Session Security State
- The two records in `data/auth/sessions.db` possess `role='ADMIN'` and `revoked=0`, expiring on `2026-11-23T08:34:47Z`.
- **Exploitability Analysis:**
  1. The database table stores only the **one-way SHA-256 hash** (`session_hash`) of the bearer token (`secrets.token_urlsafe(32)`).
  2. The raw bearer token (256 bits of cryptographic entropy) was generated in RAM inside the Python `unittest` process.
  3. The token was neither printed, written to disk, nor logged.
  4. The test process terminated immediately upon test completion, causing the raw bearer token in memory to evaporate.
  5. Without the raw bearer token, an attacker cannot authenticate using these sessions. Reversing the SHA-256 hash or brute-forcing 256 bits of entropy is computationally infeasible.
- **Risk Level: NEGLIGIBLE (Non-exploitable), but represents test leakage in a production datastore.**

---

## 10. BACKUP AND RECOVERY EVIDENCE

1. **Git Tracking Status:**
   - Neither `data/nexus_shield.db` nor `data/auth/sessions.db` is tracked by Git.
   - Both are explicitly excluded by `.gitignore` lines 32–45. Therefore, Git HEAD contains no database blob to revert to.
2. **Disk Backup Search:**
   - An old backup exists at `data/auth/backups/pre_recovery_20261022_155600/sessions.db` (SHA-256: `49ae9d551b54a066c6742f2a4f0147d70798f5c7c8af2df85da29b56e7556af4`), dated October 2026.
   - No automated pre-test backup matching baseline hash `0842ba93...` or `c95d3511...` was stored on disk.
3. **Determinism of Current State:**
   - Because the exact SQL operations performed during the test are 100% known and documented, surgical recovery of the logical data is straightforward and deterministic.

---

## 11. RECOVERY OPTIONS AND RISKS (ANALYSIS ONLY)

> [!NOTE]
> In accordance with investigation mandates, **none** of the following options have been executed. They are presented solely for owner evaluation and decision.

### Option 1: Preserve Current State Unchanged (Recommended for Lowest Operational Risk)
- **Description:** Leave both databases in their current state without running any write operations.
- **Actions Required:** None.
- **Consequences:**
  - `USB_XYZ` remains `REVOKED` (identical to pre-test security posture).
  - The 2 test sessions in `sessions.db` will expire automatically within 24 hours (by `2026-11-23 08:34:47 UTC`) and will be purged during normal session cleanup.
- **Pros:** 100% zero risk of database corruption or unintended side-effects.
- **Cons:** SHA-256 hashes remain different from pre-test baseline hashes.
- **Owner Approval:** Required to accept the mutated baseline hash.

### Option 2: Surgical Database Rollback via SQL
- **Description:** Execute focused SQL commands to revert the test mutations back to their exact pre-test logical values.
- **Actions Required:**
  1. `data/auth/sessions.db`:
     ```sql
     DELETE FROM sessions WHERE username = 'admin' AND created_at >= 1795336444;
     ```
  2. `data/nexus_shield.db`:
     ```sql
     DELETE FROM shield_device_trust_audit WHERE id IN ('aud_57b34c24fec4', 'aud_7cd9b3d42782');
     UPDATE shield_trusted_devices SET updated_at = '2026-11-03T05:20:17Z' WHERE device_id = 'USB_XYZ';
     ```
- **Pros:** Restores exact pre-test logical table contents and removes unneeded test sessions.
- **Cons:** Due to SQLite freelist/page allocation, the physical file SHA-256 hash may still differ from `0842ba93...` / `c95d3511...` unless page allocation matches the exact previous physical state.
- **Prerequisites:** Physical byte backup of current databases must be taken prior to execution.
- **Owner Approval:** Required.

### Option 3: Immediate Invalidation of Test Sessions Only
- **Description:** Update `revoked = 1` for the two test sessions in `data/auth/sessions.db`, leaving `data/nexus_shield.db` unchanged.
- **Actions Required:**
  ```sql
  UPDATE sessions SET revoked = 1 WHERE username = 'admin' AND created_at >= 1795336444;
  ```
- **Pros:** Guarantees formal session revocation in the database without deleting records or touching Shield audit logs.
- **Cons:** Leaves Shield DB unchanged and modifies `sessions.db` hash further.
- **Owner Approval:** Required.

---

## 12. TEST-ISOLATION PREVENTION RECOMMENDATIONS

To ensure future test runs never touch production datastores, the following architectural controls should be implemented:

1. **Environment-Based Database Routing:**
   Update `core/auth/session_manager.py` and `core/shield_monitor_service.py` to respect explicit environment variables for datastore paths:
   ```python
   def get_shield_db_path() -> Path:
       override = os.getenv("NEXUS_SHIELD_DB_PATH")
       if override:
           return Path(override)
       return PROJECT_ROOT / "data" / "nexus_shield.db"
   ```
2. **Production Datastore Guard in Test Mode:**
   Add an assertion in base managers preventing connection to production paths when running under `pytest` or `unittest`:
   ```python
   if os.getenv("NEXUS_TEST_MODE") == "true" or "pytest" in sys.modules or "unittest" in sys.modules:
       if self.db_path.resolve() == (PROJECT_ROOT / "data" / "nexus_shield.db").resolve():
           raise RuntimeError("CRITICAL: Test execution attempted against production database path!")
   ```
3. **Test Fixture Isolation in `test_shield_endpoint_access_hardening.py`:**
   Refactor `test_20_api_endpoints_role_and_contract` to:
   - Monkeypatch `session_manager` to use a temporary in-memory or `tempfile` database.
   - Patch `shield_monitor_service.trust_manager` with `self.trust_mgr` (which already uses `self.test_dir`).
4. **Pre/Post Test Hash Invariance Assertions:**
   In CI and local test harnesses, calculate SHA-256 hashes of `data/` before running tests and assert that no production database was touched.

---

## 13. UNKNOWNS OR LIMITATIONS

- **Binary Hash Reconstruction:** Because SQLite writes pages dynamically, executing SQL `DELETE` operations does not guarantee that the binary byte stream will revert to the exact pre-test SHA-256 hash, because deleted pages are moved to the freelist rather than zeroed out or reorganized unless VACUUMed.
- **Logical State:** There are **zero unknowns** regarding the logical data state. Every affected row, column, timestamp, and originating function has been identified with 100% precision.

---

## 14. FINAL GIT STATUS

```
On branch rc1-readiness-assessment
Changes not staged for commit:
  modified:   core/location_service.py
  modified:   core/providers/search_router.py
  modified:   server/server.py

Untracked files:
  NEXUS_PHASE2_STEP2_4_DATASTORE_FORENSIC_REPORT.md
  server/blueprints/
  tests/test_flask_blueprint_migration.py

no changes added to commit (use "git add" to track)
```

---

## 15. FINAL VERDICT

`FORENSIC INVESTIGATION COMPLETE — RECOVERY OPTIONS READY FOR OWNER REVIEW`
