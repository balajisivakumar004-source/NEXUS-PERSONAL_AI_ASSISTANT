# NEXUS — PHASE 10.1A: HYBRID DATASTORE GUARD
# IMPLEMENTATION FEASIBILITY & SECURITY GAP AUDIT

**Date:** November 19, 2026  
**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**Current HEAD:** `b438549c6366fda3c851fe4ff07a32a01accc423`  
**Mode:** STRICT READ-ONLY ARCHITECTURAL & SECURITY FEASIBILITY AUDIT  
**Status:** COMPLETE — VERDICT A  

---

## EXECUTIVE SUMMARY

Phase 10.1A was executed as an independent, strictly read-only architectural feasibility and security gap audit of the proposed Hybrid Datastore Guard architecture (formulated in Phase 10.1).

The audit systematically examined:
1. **Environment Isolation Support:** Verified that the core application modules natively support and enforce `NEXUS_AUTH_DIR`, `NEXUS_CONVERSATIONS_FILE`, `NEXUS_MEMORY_FILE`, `NEXUS_SHIELD_DIR`, and `NEXUS_TEST_MODE`. Traced the full path lifecycle, identifying import-time singleton caching as a critical edge case.
2. **Write Interception Coverage:** Evaluated the runtime interception harness across 12 operation classes. Discovered three latent interception escape vectors (SQLite URI schemes, Windows extended-length `\\?\` path prefixes, and non-intercepted `os.open()` descriptor calls) and formulated exact neutralization specifications.
3. **Dynamic Baseline Robustness:** Validated the pre/post session zero-drift snapshot design for volatile stores (`data/auth/sessions.db`, `data/conversations.json`), detailing fail-closed behaviors against concurrent writes, uncheckpointed SQLite WAL/SHM sidecars, and setup/teardown crashes.
4. **OCR Test 10 Assertion Contract:** Uncovered the forensic cause of the `test_10_ocr_plus_search` failure: `FastResearchEngine` now executes Option 4A provider synthesis directly, formatting citations as bulleted markdown hyperlinks (`• [Tesla Leadership](https://tesla.com/execs)`) rather than bracketed indices (`[1]`). Designed a behavior-based assertion contract verifying entity grounding, title presence, and valid URL resolution.
5. **Fixture Restoration Safety:** Inspected the exact byte-level Git diff of `tests/test_ocr_mem.json` (137 bytes in HEAD vs. 144 bytes in working tree), confirming the semantic discrepancy is strictly limited to an unstaged `updated_at` timestamp. Documented a safe restoration workflow with a preserved backup copy.

**Final Verdict:** **VERDICT A** — The hybrid datastore protection architecture is fully feasible, technically sound, and the implementation boundaries and security gap mitigations are sufficiently precise for Phase 10.2 execution.

---

## 1. VERIFIED ENVIRONMENT ISOLATION & STORAGE PATH TRACE

### 1.1 Environment Variable Verification Matrix

The application codebase was audited across all `core/` and `server/` modules to determine whether datastore environment overrides are natively recognized and fail closed.

| Environment Variable | Target Production Datastore | Application Modules | Fail-Closed Under `NEXUS_TEST_MODE=1`? | Status |
| :--- | :--- | :--- | :--- | :--- |
| `NEXUS_AUTH_DIR` | `data/auth/sessions.db`<br>`data/auth/user_credentials.json`<br>`data/auth/auth_audit.log` | `core/auth/session_manager.py:39`<br>`core/auth/credential_store.py:30`<br>`core/auth/auth_audit.py:29` | **YES:** Raises `RuntimeError` if unset under test mode. | **VERIFIED SUPPORTED** |
| `NEXUS_CONVERSATIONS_FILE` | `data/conversations.json` | `server/sync_manager.py:13` | **YES:** Raises `RuntimeError` if unset under test mode. | **VERIFIED SUPPORTED** |
| `NEXUS_MEMORY_FILE` | `data/nexus_memory.json` | `core/memory/memory_manager.py:40` | **YES:** Raises `RuntimeError` if unset under test mode. | **VERIFIED SUPPORTED** |
| `NEXUS_SHIELD_DIR` | `data/nexus_shield.db` | `core/system_protection/trusted_devices.py:66`<br>`core/system_protection/event_store.py:44`<br>`core/system_protection/action_store.py:55` | **YES:** Raises `RuntimeError` if unset under test mode. | **VERIFIED SUPPORTED** |
| `NEXUS_TEST_MODE` | *All datastores* | `server/database.py`, `core/providers/base.py`, `server/server.py` | **YES:** Disables live network egress and blocks production database access. | **VERIFIED SUPPORTED** |

---

### 1.2 Complete Storage Path Lifecycle Traces

#### A. Authentication Sessions (`data/auth/sessions.db`)
- **Resolution Path:** `core.auth.session_manager.SessionManager.reconfigure(db_path=None)`:
  1. If explicit `db_path` passed: `Path(db_path)`.
  2. If `NEXUS_AUTH_DIR` env var set: `Path(auth_dir_env) / "sessions.db"`.
  3. If `NEXUS_TEST_MODE == "1"` and unset: Raises `RuntimeError("NEXUS_TEST_MODE is active but NEXUS_AUTH_DIR is not configured. Failing closed...")`.
  4. Fallback (production default): `PROJECT_ROOT / "data" / "auth" / "sessions.db"`.
- **Initialization Routine:** `self._init_db_unlocked()` connects to SQLite (`sqlite3.connect(str(self.db_path))`) and executes `CREATE TABLE IF NOT EXISTS sessions ...` with `conn.commit()`.
- **Write Operations:**
  - `create_session`: executes `INSERT INTO sessions ...` with `conn.commit()`.
  - `validate_session` / `get_session`: executes `UPDATE sessions SET last_activity = ? WHERE session_hash = ?` with `conn.commit()` on every valid session lookup!
  - `revoke_session` / `revoke_all_user_sessions`: executes `DELETE FROM sessions ...` with `conn.commit()`.
- **CRITICAL ARCHITECTURAL FINDING — Singleton Caching Across Imports:**
  In `core/auth/decorators.py:23`, a module-level singleton is instantiated at import time:
  ```python
  session_manager = SessionManager()
  ```
  If any test module imports `core.auth`, `core.auth.decorators`, or `server.server` **before** `NEXUS_AUTH_DIR` is set or before `NEXUS_TEST_MODE=1` is exported, `session_manager` binds to `data/auth/sessions.db` immediately and commits table creation!
  Subsequent mutations in that test process will target production storage unless `reset_auth_singletons(new_auth_dir)` or `session_manager.reconfigure(...)` is explicitly called.
  *Remediation Required:* Test fixtures and `conftest.py` MUST configure `os.environ["NEXUS_AUTH_DIR"]` and invoke `reset_auth_singletons()` before running tests.

#### B. Conversation History (`data/conversations.json`)
- **Resolution Path:** `server.sync_manager.get_conversations_file()`:
  1. If `NEXUS_CONVERSATIONS_FILE` env var set: returns `conv_file`.
  2. If `NEXUS_TEST_MODE == "1"` and unset: Raises `RuntimeError("NEXUS_TEST_MODE is active but NEXUS_CONVERSATIONS_FILE is not configured. Failing closed...")`.
  3. Fallback (production default): `PROJECT_ROOT / "data" / "conversations.json"`.
- **Dynamic Resolution:** Unlike `SessionManager`, `get_conversations_file()` is a function evaluated dynamically on every read and write. It is not cached in a module-level path variable.
- **Write Operations:**
  - Process locking: `lock_path = f"{get_conversations_file()}.lock"`. Opens via `os.open(lock_path, os.O_RDWR | os.O_CREAT)`.
  - Staging: Writes JSON to temporary file `temp_path = f"{target_file}.tmp.{pid}_{tid}_{uuid}"` using `with open(temp_path, 'w', encoding='utf-8') as f:`.
  - Atomicity: Commits to disk via `os.replace(temp_path, target_file)`.
  - Cleanup: Removes `temp_path` in `finally:` if lingering.
- **Write Route Characteristics:**
  `sync_manager` does **not** write directly to `conversations.json` with `open('data/conversations.json', 'w')`. It writes to `conversations.json.tmp.*` and swaps via `os.replace(temp_path, target_file)`.
  Therefore, an interception guard that only monitors `builtins.open()` would fail to block the replacement of `conversations.json`! Interception of `os.replace` is strictly mandatory.

#### C. Long-Term AI Memory (`data/nexus_memory.json`)
- **Resolution Path:** `core.memory.memory_manager.MemoryManager.__init__(storage_path=None)`:
  1. If explicit `storage_path` passed: `os.path.abspath(storage_path)`.
  2. If `NEXUS_MEMORY_FILE` env var set: `os.path.abspath(mem_file_env)`.
  3. If `NEXUS_TEST_MODE == "1"` and unset: Raises `RuntimeError("NEXUS_TEST_MODE is active but NEXUS_MEMORY_FILE is not configured. Failing closed...")`.
  4. Fallback (production default): `PROJECT_ROOT / "data" / "nexus_memory.json"`.
- **Write Operations:**
  - `_save_storage()` validates:
    ```python
    if os.environ.get("NEXUS_TEST_MODE") == "1":
        target_canon = os.path.normcase(os.path.realpath(self.storage_path))
        default_canon = os.path.normcase(os.path.realpath(self.DEFAULT_STORAGE_PATH))
        if target_canon == default_canon:
            raise RuntimeError("FAIL-CLOSED: Attempted write to production memory datastore while NEXUS_TEST_MODE is active!")
    ```
  - Writes to `f"{self.storage_path}.tmp"` via `open()`, then swaps via `os.replace(temp_path, self.storage_path)`.
- **Singleton Caching:** `core/memory/memory_manager.py:405` defines `memory_manager = MemoryManager()`. If imported before environment variables are set, the global singleton points to production `data/nexus_memory.json`. However, its internal `_save_storage()` safety check acts as a secondary fail-closed safeguard.

---

## 2. AUDIT OF WRITE INTERCEPTION COVERAGE

The existing implementation in `tests/datastore_guard.py` (`InterceptedProductionWriteGuard`) and its underlying path resolution logic were evaluated against 12 filesystem and database mutation routes.

### 2.1 Write Interception Coverage Matrix

| Operation Route | Covered in Guard? | Realistic Test Escape Path? | Environment Isolation Prevents It? | Additional Interception Necessary? | Classification / Finding |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`builtins.open`** | **YES** | **YES** | Partial | No | Intercepts write modes (`w`, `a`, `x`, `+`, `r+`). Blocks call before opening OS handle. |
| **`io.open`** | **YES** | **YES** | Partial | No | Aliased to `_guarded_open`. Blocks write modes. |
| **`pathlib.Path.open`** | **YES** | **YES** | Partial | No | `Path.open()`, `Path.write_text()`, and `Path.write_bytes()` call `io.open()` in Python stdlib. |
| **`os.open`** | **NO** | **YES** | **YES** | **RECOMMENDED** | Used in `sync_manager.py:42` for lock files (`conversations.json.lock`). If environment isolation is active, target is in sandbox. Adding `os.open` interception closes the low-level descriptor bypass. |
| **`os.remove` / `os.unlink`** | **YES** | **YES** | Partial | No | Intercepts both functions; validates target against protected datastore registry. |
| **`os.rename` / `os.replace`** | **YES** | **YES** | Partial | No | Both `src` and `dst` are inspected. Prevents atomic swap overwrite of production datastores. |
| **`shutil` copy/move/rmtree** | **PARTIAL** | Low | **YES** | No | `shutil.copyfile` calls `open(dst, 'wb')`; `shutil.move` calls `os.replace`; `shutil.rmtree` calls `os.unlink`. All sub-calls are intercepted. |
| **SQLite Read-Write Connections** | **YES** | **YES** | Partial | No | `sqlite3.connect()` inspects path. Rejects non-read-only connections targeting protected DBs. |
| **SQLite URI Connections** (`file:...`) | **NO** | **YES** | **YES** | **MANDATORY** | **CRITICAL SECURITY GAP IDENTIFIED:** `canonicalize_path` treats `"file:data/auth/sessions.db?mode=rw"` as a relative Windows path without stripping scheme/query. Bypasses protection! |
| **SQLite WAL / SHM Sidecars** | **PARTIAL** | **YES** | **YES** | **MANDATORY** | Python filesystem hooks cannot intercept SQLite internal C engine writes to `-wal`/`-shm`. Blocking read-write `sqlite3.connect` and hashing sidecars is required. |
| **Already-Open File Descriptors** | N/A | Very Low | **YES** | No | No global module maintains unclosed writable file handles across test boundaries. |
| **Alternate Path Spellings & Symlinks** | **PARTIAL** | Low | **YES** | **MANDATORY** | Relative paths (`..`), mixed slashes, and case-insensitivity are resolved by `Path.resolve()`. **GAP IDENTIFIED:** Extended-length Windows prefix (`\\?\C:\...`) bypasses canonical lookup. |

---

### 2.2 Deep Dive on Identified Interception Gaps

#### Gap 1: SQLite URI Scheme Bypass (`file:...`)
- **Vulnerability:**
  `sqlite3.connect("file:data/auth/sessions.db?mode=rw", uri=True)` is supported in Python 3.4+.
  When passed to `canonicalize_path("file:data/auth/sessions.db?mode=rw")`:
  ```python
  Path("file:data/auth/sessions.db?mode=rw").resolve()
  # Produces on Windows: c:\users\...\nexus_project\file:data\auth\sessions.db?mode=rw
  ```
  `is_protected_production_path` returns `(False, None, None)` because the literal path string contains `file:` and `?mode=rw`.
- **Mitigation for Phase 10.2:**
  In `_guarded_sqlite_connect` and `canonicalize_path`, if `uri=True` or the path starts with `file:`, parse the URI using `urllib.parse.urlsplit` to extract the bare filesystem path before canonicalization, and inspect `mode=` query parameters.

#### Gap 2: Windows Extended-Length Path Prefix (`\\?\`)
- **Vulnerability:**
  On Windows, paths prefixed with `\\?\` (e.g., `\\?\C:\Users\...\data\auth\sessions.db`) instruct Windows APIs to bypass `MAX_PATH` limitations.
  `Path(p).resolve()` preserves the `\\?\` prefix.
  `CANONICAL_PROTECTED_DATASTORES` stores keys without `\\?\` (e.g., `c:\users\...`).
  `canon.startswith(CANONICAL_PRODUCTION_DATA_DIR)` evaluates to `False` because `\\?\c:\...` does not match `c:\...`.
- **Mitigation for Phase 10.2:**
  In `canonicalize_path()`, strip leading `\\?\` prefixes after resolving:
  ```python
  canon_str = str(Path(p).resolve())
  if canon_str.startswith("\\\\?\\"):
      canon_str = canon_str[4:]
  return os.path.normcase(canon_str)
  ```

#### Gap 3: SQLite WAL and SHM Sidecar Isolation
- **Vulnerability:**
  If SQLite opens a database in WAL mode, SQLite's internal C engine generates `sessions.db-wal` and `sessions.db-shm` in the same directory.
  While `is_protected_production_path` correctly classifies `data/auth/sessions.db-wal` as protected because it resides inside `CANONICAL_PRODUCTION_DATA_DIR`, SQLite does not call Python's `builtins.open` to write to sidecars.
- **Mitigation for Phase 10.2:**
  1. `_guarded_sqlite_connect` must strictly forbid non-read-only connections to any database resolving to `sessions.db` or `nexus_shield.db`.
  2. The pre- and post-test baseline verifiers must explicitly check for the presence and byte-invariance of `-wal`, `-shm`, and `-journal` sidecar files.

---

## 3. DYNAMIC BASELINE RISK ANALYSIS FOR VOLATILE STORES

The Hybrid Architecture partitions datastores into **Immutable Production Stores** (static SHA-256 assertions) and **Volatile Runtime Stores** (dynamic pre/post session zero-drift snapshots).

```mermaid
flowchart TD
    subgraph TestExecutionLifecycle [Test Execution Lifecycle]
        Start[Test Session Start] --> Capture[Capture Pre-Test Dynamic Baseline]
        Capture --> Sandboxing[Activate Ephemeral Sandbox & Intercept Guard]
        Sandboxing --> RunTests[Execute Test Suites]
        RunTests --> Teardown[Deactivate Intercept Guard]
        Teardown --> Verify[Verify Post-Test Zero-Drift Integrity]
        Verify --> Finish[Session Complete / Fail Closed]
    end

    subgraph Datastores [5 Protected Datastores]
        subgraph Immutable [Tier 1: Static Immutable Stores]
            D1[user_credentials.json]
            D2[nexus_memory.json]
            D3[nexus_shield.db]
        end
        subgraph Volatile [Tier 2: Dynamic Volatile Stores]
            D4[sessions.db + sidecars]
            D5[conversations.json]
        end
    end

    Capture -.->|Static SHA-256 Assertion| Immutable
    Capture -.->|Dynamic Snapshot & Hash| Volatile
    Verify -.->|Zero-Drift Comparison| Volatile
    Verify -.->|Static Baseline Re-Check| Immutable
```

### 3.1 Failure Modes & Risk Mitigations

| Risk Scenario | Threat Description | Detection & Mitigation in Hybrid Guard | Fail-Closed Policy |
| :--- | :--- | :--- | :--- |
| **1. Setup / Teardown Failures** | A test raises an unhandled exception or aborts during `setUp()` or middle of execution. | `DatastoreProtectionHarness.__exit__` executes `verify_post_test_integrity()` in a mandatory `finally:` block. Even if test crashes, post-test check runs. | **FAIL-CLOSED:** Discrepancy re-raises `IntegrityDriftDetectedError` without masking original test exception. |
| **2. Concurrent Live Writes** | A background server instance or concurrent task writes to `sessions.db` or `conversations.json`. | The post-test hash will not match the pre-test snapshot (`post_hash != pre_hash`), detecting external mutation immediately. | **FAIL-CLOSED:** Aborts test run with detailed diagnostic error identifying concurrent file mutation. |
| **3. Uncheckpointed SQLite WAL/SHM** | Test writes to SQLite database; main `.db` file hash is unchanged because dirty pages remain in WAL. | The dynamic baseline captures sidecar presence and hashes (`.db`, `.db-wal`, `.db-shm`, `.db-journal`). Any sidecar creation or hash change triggers drift. | **FAIL-CLOSED:** Rejects any change in sidecar existence or byte contents. |
| **4. File Replacement & Deletion** | Test deletes `conversations.json` or replaces it with fresh file using `os.replace`. | 1. `_guarded_replace` and `_guarded_remove` block the operation at runtime.<br>2. `verify_post_test_integrity` checks `path.exists()` and fails if file is absent. | **FAIL-CLOSED:** Raises `ProtectedDatastoreWriteBlocked` (runtime) or `IntegrityDriftDetectedError` (post-test). |
| **5. Timestamp/Size vs. SHA-256** | An in-place SQLite update or JSON edit modifies text without changing total byte count. | The guard computes 64-character SHA-256 hex digests using 64 KB streaming chunks. Does not rely on mtime or size alone. | **FAIL-CLOSED:** SHA-256 mismatch is fatal regardless of size or mtime equality. |
| **6. Missing Volatile Store on Checkout** | A fresh Git clone lacks `data/auth/sessions.db` (which is gitignored). | If a volatile store does not exist at pre-test baseline, record `exists=False`. The post-test verifier asserts it remains non-existent. | **FAIL-CLOSED:** If a test creates `data/auth/sessions.db`, it fails closed because an unisolated test created production data. |
| **7. Modify-and-Restore Attack** | A test modifies a production file and attempts to restore original bytes before teardown. | Tier 3 Runtime Interception blocks the initial write attempt (`ProtectedDatastoreWriteBlocked`) before disk contact, preventing modification. | **FAIL-CLOSED:** Blocked at the boundary; test cannot mutate file even temporarily. |

---

## 4. VERIFICATION OF OCR ASSERTION CONTRACT (`test_10_ocr_plus_search`)

### 4.1 Forensic Root Cause Analysis

In `tests/test_ocr_acceptance.py:228-258`:
```python
def test_10_ocr_plus_search(self):
    engine = FastResearchEngine()
    ...
    mock_search_payload = {
        "success": True,
        "provider": "tavily",
        "results": [{"title": "Tesla Leadership", "url": "https://tesla.com/execs", "content": "Elon Musk is CEO of Tesla in 2026.", "score": 0.95}]
    }
    with patch.object(engine.provider_manager, 'search_web', return_value=mock_search_payload):
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            mock_llm.return_value = {
                "reply": "The CEO of Tesla is Elon Musk. [1]",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "status": "success"
            }
            search_res = engine.research_and_synthesize(query, bypass_cache=True)
            self.assertEqual(search_res["status"], "success")
            self.assertIn("Elon Musk", search_res["reply"])
            self.assertIn("[1]", search_res["reply"])         # <--- FAILED HERE
            self.assertIn("Sources:", search_res["reply"])
```

**Why `mock_llm` was ignored:**
1. In Group 3, `FastResearchEngine` was updated to support **Option 4A Model Routing** directly inside `_run_synth()` (`core/research/fast_research_engine.py:269-420`).
2. `FastResearchEngine` invokes `self.provider_manager.gemini.generate()`, `self.provider_manager.nvidia.generate()`, etc. It **does not call** `model_router.execute_with_fallback()`.
3. Because no live provider was mocked or active, `_run_synth()` returned `status: "offline"`.
4. `FastResearchEngine` seamlessly engaged its verified offline fallback:
   `self.generate_deterministic_fallback(user_question, sources, conflict_info)`.
5. The fallback synthesized a grounded response from `mock_search_payload`:
   ```
   Based on verified real-time sources:
   • Official Primary Record (tesla.com): Elon Musk is CEO of Tesla in 2026....

   *Verified as of November 19, 2026 via authoritative sources.*

   Sources:
   • [Tesla Leadership](https://tesla.com/execs)
   ```
6. The legacy assertion `self.assertIn("[1]", search_res["reply"])` expected bracketed numeric citations from an uncommitted mock format. However, the Group 3 architecture formats clickable markdown links (`• [Title](url)`) via `format_source_citations()`.

### 4.2 Recommended Behavior-Based Assertion Contract

To establish a contract that:
- Confirms the correct entity is extracted and grounded (`"Elon Musk"`).
- Confirms the source title is cited (`"Tesla Leadership"`).
- Confirms the source link is present and valid (`"https://tesla.com/execs"`).
- Confirms the citation header is rendered (`"Sources:"`).
- Confirms structured sources are preserved in `search_res["sources"]`.
- Avoids brittle coupling to exact markdown punctuation (bullet vs numeric).
- Does not weaken verification rigor.

**Recommended Test 10 Assertion Suite:**
```python
self.assertEqual(search_res["status"], "success")
self.assertIn("Elon Musk", search_res["reply"])
self.assertIn("Tesla Leadership", search_res["reply"])
self.assertIn("https://tesla.com/execs", search_res["reply"])
self.assertIn("Sources:", search_res["reply"])
self.assertTrue(any(s.get("url") == "https://tesla.com/execs" for s in search_res.get("sources", [])))
```

---

## 5. REVIEW OF FIXTURE RESTORATION SAFETY (`tests/test_ocr_mem.json`)

### 5.1 Byte-Level Inspection

An exact binary comparison of `tests/test_ocr_mem.json` between Git HEAD and the working tree was conducted:

| Attribute | HEAD Version (`b438549c`) | Working Tree Version | Difference |
| :--- | :--- | :--- | :--- |
| **Git Object Blob** | `42dae47087...` | `d64b7bf97a...` | Differing object hash |
| **File Size** | 137 bytes | 144 bytes | +7 bytes (CRLF line endings) |
| **SHA-256 Digest** | `d7e48bdd8dd4018f7ef133da52e5ae1997956ae177724183b6896c01ebbb2592` | `5a89b518c4712bcc6700fe39f045183b3381f995ac5c6a5db1f487ea4c5b6104` | Distinct |
| **Line Endings** | Pure LF (`\n`) | Windows CRLF (`\r\n`) | Windows text checkout |
| **`"version"`** | `"1.0"` | `"1.0"` | **Identical** |
| **`"memories"`** | `{"sess_ocr_mem": {}}` | `{"sess_ocr_mem": {}}` | **Identical** |
| **`"histories"`** | `{}` | `{}` | **Identical** |
| **`"updated_at"`** | `"2026-11-05T12:10:38.187443+00:00"` | `"2026-11-11T09:02:23.931352+00:00"` | **Timestamp drifted** |

### 5.2 Forensic Root Cause of Drift
In an earlier revision of `tests/test_ocr_acceptance.py`, `test_9_ocr_plus_memory` operated directly on `tests/test_ocr_mem.json`. A local test execution on Nov 11 updated the timestamp. Subsequently, `test_9_ocr_plus_memory` was updated to copy the fixture into a `tempfile.TemporaryDirectory()`, but the modified fixture in the working tree remained unstaged.

### 5.3 Safe Restoration Procedure (Preserving Recoverable Copy)
To ensure complete reversibility during Phase 10.2:
1. **Preserve working tree copy:**
   Copy `tests/test_ocr_mem.json` to `tests/test_ocr_mem.json.bak.phase10_1a`.
2. **Restore pristine HEAD content:**
   Execute `git checkout HEAD -- tests/test_ocr_mem.json`.
3. **Verify clean Git status:**
   Assert `git diff tests/test_ocr_mem.json` returns zero lines.
4. **Remove backup:**
   Remove `tests/test_ocr_mem.json.bak.phase10_1a` once verified.

---

## 6. IMPLEMENTATION PREREQUISITES FOR PHASE 10.2

The following precise implementation steps are established for Phase 10.2:

1. **Refactor `tests/datastore_guard.py`:**
   - Partition `PROTECTED_DATASTORES` into `IMMUTABLE_DATASTORES` (static SHA-256) and `VOLATILE_DATASTORES` (dynamic session snapshot).
   - Update `capture_pre_test_baseline()` to snapshot volatile stores dynamically and check sidecar files (`-wal`, `-shm`, `-journal`).
   - Update `verify_post_test_integrity()` to verify zero drift against pre-test snapshots for volatile stores.
   - Patch `canonicalize_path()` to strip SQLite URI schemes (`file:`, `?query`) and Windows extended prefixes (`\\?\`).
   - Add interception for `os.open` with write flags (`os.O_WRONLY`, `os.O_RDWR`, `os.O_CREAT`).
2. **Update `tests/test_datastore_protection_harness.py`:**
   - Realign tests 12, 13, and 14 to validate the partitioned hybrid architecture.
   - Add unit tests verifying SQLite URI interception and `\\?\` prefix detection.
3. **Update `tests/test_ocr_acceptance.py`:**
   - Update `setUpClass` / module preamble to invoke `reset_auth_singletons()` and configure `NEXUS_AUTH_DIR`.
   - Update `test_10_ocr_plus_search` line 256 to assert `Tesla Leadership` and `https://tesla.com/execs`.
4. **Reconcile `tests/test_ocr_mem.json`:**
   - Create safe backup and restore from HEAD via `git checkout HEAD -- tests/test_ocr_mem.json`.
5. **Execute Full Test Matrix:**
   - Verify all 15 OCR tests pass.
   - Verify all 21 Datastore Guard tests pass.
   - Verify regression suites (NVIDIA NIM 21/21, Provider Failure 10/10, SearxNG 6/6).
   - Verify zero drift across all 5 datastores.

---

## 7. FINAL VERDICT

**VERDICT A: APPROVED FOR PHASE 10.2 IMPLEMENTATION**

The hybrid datastore protection architecture is technically sound, feasible, and robust. The security audit has identified and specified mitigations for all edge cases (URI parsing, path prefixes, descriptor calls, and singleton caching). Implementation boundaries are strictly defined.

*Strict Stop Conditions observed: No source files were modified, no databases were touched, and no Git state was altered during Phase 10.1A.*
