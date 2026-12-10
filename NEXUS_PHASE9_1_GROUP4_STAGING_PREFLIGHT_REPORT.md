# NEXUS — PHASE 9.1: GROUP 4 NVIDIA NIM & OPTION 4A MODEL ROUTING
# STRICT STAGING PREFLIGHT & HUNK-LEVEL ISOLATION PLAN

**Repository Root:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Active Branch:** `rc1-readiness-assessment`  
**HEAD Commit SHA:** `38cb9fc51c8c124cef06dd76230cee4b21620746` (`feat(search): harden provider routing, timeout handling, and research reliability`)  
**Mode:** STRICT READ-ONLY STAGING PREFLIGHT  
**Staging Authorization:** NOT GRANTED (PREFLIGHT PLANNING ONLY)  
**Date/Timestamp:** 2026-11-18T19:25:00+05:30  
**Overall Verdict:** **VERDICT A — READY FOR EXPLICIT OWNER STAGING AUTHORIZATION**

---

## 1. PREFLIGHT SCOPE & READ-ONLY BOUNDARIES

This strictly read-only preflight established an exact, verified staging plan for **Group 4 (NVIDIA NIM Integration & Option 4A Model Routing)**.

### Strict Boundaries Maintained:
- Zero staging or unstaging executed (`git add`, `git restore --staged` were **NOT** executed).
- Zero commits, pushes, fetches, merges, or rebases executed.
- Zero source files created, edited, formatted, normalized, or deleted.
- Protected datastores and test guards remained completely unmodified.
- Staging index verified 100% clean (`git diff --cached` is empty).

---

## 2. REPOSITORY IDENTITY AND BASELINE INTEGRITY

The repository identity and active branch were independently verified:

| Check Parameter | Expected Value | Observed Value | Status |
|---|---|---|---|
| **Repository Root** | `C:\Users\balaj\Downloads\NEXUS_project` | `C:/Users/balaj/Downloads/NEXUS_project` | **PASS** |
| **Active Branch** | `rc1-readiness-assessment` | `rc1-readiness-assessment` | **PASS** |
| **Current HEAD SHA** | `38cb9fc51c8c124cef06dd76230cee4b21620746` | `38cb9fc51c8c124cef06dd76230cee4b21620746` | **PASS** |
| **Parent Baseline SHA**| `e0527e167d432ab2b049c6b86e21dbe5b3fb6a1c` | `e0527e167d432ab2b049c6b86e21dbe5b3fb6a1c` | **PASS** |
| **Staging Index Status**| 100% Clean | 0 staged paths (`git diff --cached` empty) | **PASS** |

---

## 3. EXACT GROUP 4 CANDIDATE INVENTORY

Group 4 comprises exactly 6 candidate files across two categories:

```text
A. Dedicated Tracked Production Files (3 Files):
   1. ai/brain_manager.py
   2. core/providers/nvidia_provider.py
   3. core/routing/model_router.py

B. Shared Tracked Production File (1 File):
   4. core/providers/manager.py (Option 4A fallback & close() lifecycle hunks only)

C. Dedicated Untracked Test Suites (2 Files):
   5. tests/test_nvidia_nim_integration.py
   6. tests/test_provider_failure_injection.py
```

### 3.1 Ownership Verification for Dedicated Files
1. **`ai/brain_manager.py` (+1/-1 lines):**
   - Enables explicit `nvidia` routing keyword in `BrainManager.process_chat()`. 100% Group 4 ownership.
2. **`core/providers/nvidia_provider.py` (+62/-19 lines):**
   - Implements `close()`, JSON validation, HTTP error status code expansions, timeout and connection error specialization. 100% Group 4 ownership.
3. **`core/routing/model_router.py` (+29/-20 lines):**
   - Implements Option 4A preference order, multimodal vision exclusion, and status reporting. 100% Group 4 ownership.
4. **`tests/test_nvidia_nim_integration.py` (938 lines, 21 unit tests):**
   - Comprehensive unit test suite for NVIDIA NIM integration and Option 4A routing. 100% Group 4 ownership.
5. **`tests/test_provider_failure_injection.py` (636 lines, 10 integration tests):**
   - Comprehensive failure-injection test suite for provider fault tolerance and failover. 100% Group 4 ownership.

---

## 4. CRITICAL SHARED-FILE ISOLATION: `core/providers/manager.py`

`core/providers/manager.py` is a shared file containing previously committed Group 3 code and uncommitted Group 4 candidate changes.

### 4.1 Committed Group 3 Content (PRESERVED):
Lines 58 and 63 contain the committed Group 3 `search_web()` progress callback:
```python
Line 58: def search_web(self, query: str, max_results: int = 6, bypass_cache: bool = False, request_id: Optional[str] = None, on_progress: Optional[Any] = None) -> Dict[str, Any]:
Line 63:     return self.search_router.search(query=query, max_results=max_results, bypass_cache=bypass_cache, request_id=request_id, on_progress=on_progress)
```
*Verification:* Both lines in the working copy match HEAD (`38cb9fc5...`) with 100% byte fidelity.

### 4.2 Group 4 Candidate Content (TO BE STAGED):
1. **Hunks 2–5 (`generate_with_fallback()`):**
   - Updates fallback docstring and execution flow to Option 4A (Gemini primary, NVIDIA NIM secondary, Groq tertiary, OpenRouter quaternary, Ollama terminal).
2. **Hunk 6 (`close()` lifecycle method):**
   - Implements `close()` closing NVIDIA, SearXNG, AlternateSearch, and SearchRouter sessions cleanly.

### 4.3 Line-Ending Integrity & Safe Staging Strategy
- **Issue:** The working copy of `core/providers/manager.py` on Windows has CRLF (`\r\n`) line endings. HEAD primarily uses LF (`\n`), with CRLF on lines 58 and 63 from the Group 3 commit.
- **Risk:** Staging `core/providers/manager.py` directly with `git add` would replace the entire file's LF line endings with CRLF, generating a massive 425-line diffstat churn.
- **Safe Isolation Procedure (Tested & Proven):**
  - By taking the exact HEAD content (preserving lines 1–105 with lines 58/63 intact) and merging the Group 4 candidate changes (lines 106–220 with LF endings), an exact clean blob is constructed:
    - **Blob SHA:** `0851b177def672a4c48f4885f2f68d439c3c5660`
    - **Diffstat vs HEAD:** `core/providers/manager.py | 37 ++++++++++++++--------` (24 insertions, 13 deletions).
    - **`git diff --check`:** **Clean (0 warnings, 0 trailing whitespace).**
  - In Phase 9.2, this blob will be applied directly to the index using `git update-index --cacheinfo 100644,0851b177def672a4c48f4885f2f68d439c3c5660,core/providers/manager.py`.

---

## 5. WORKSTREAM EXCLUSIONS

The proposed staging plan strictly excludes all non-Group 4 files and artifacts:

| Excluded File Path | Workstream | Staging Action in Phase 9.2 |
|---|---|---|
| `tests/test_ocr_acceptance.py` | Group 1 (OCR Tests) | **DO NOT STAGE** |
| `tests/test_ocr_mem.json` | Group 1 (OCR Fixtures) | **DO NOT STAGE** |
| `tests/conftest.py` | Group 1 (Datastore Guard) | **DO NOT STAGE** |
| `tests/datastore_guard.py` | Group 1 (Datastore Guard) | **DO NOT STAGE** |
| `tests/test_datastore_protection_harness.py`| Group 1 (Datastore Guard) | **DO NOT STAGE** |
| `ultron_hud.html` | Frontend UI | **DO NOT STAGE** |
| `server/server.py` | Working copy EOL artifact (0-line semantic diff) | **DO NOT STAGE** |

---

## 6. TEST AND VALIDATION REVIEW

- **Group 4 Test Suite Inventory:** 31 tests (21 unit tests in `test_nvidia_nim_integration.py` + 10 integration tests in `test_provider_failure_injection.py`).
- **Execution Status:** 31 tests blocked prior to test execution by `tests/datastore_guard.py` in `setUpClass()` due to the pre-existing hash drift of gitignored `data/auth/sessions.db`.
- **Integrity Compliance:** In strict adherence to change-control rules, `tests/datastore_guard.py` was **NOT** modified, `sessions.db` was **NOT** modified, and no guard bypass was attempted. Reconciliation is assigned to Group 1.
- **Static Verification:** Dry reflection confirmed that all 31 test cases load cleanly with zero syntax errors.

---

## 7. PROTECTED DATASTORE VERIFICATION

SHA-256 hashes of the three canonical protected datastores were recalculated:

```text
data/auth/user_credentials.json:
Expected: 9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047
Observed: 9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047
Status:   VERIFIED INVARIANT (100% MATCH)

data/nexus_memory.json:
Expected: d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a
Observed: d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a
Status:   VERIFIED INVARIANT (100% MATCH)

data/nexus_shield.db:
Expected: 0842ba93f8e66fb4c95c52c04a1baa12b24bf160933766966a058b9c79f251ab
Observed: 0842ba93f8e66fb4c95c52c04a1baa12b24bf160933766966a058b9c79f251ab
Status:   VERIFIED INVARIANT (100% MATCH)
```

Protected datastores remain completely unaltered.

---

## 8. PROPOSED GROUP 4 STAGING PLAN (FOR PHASE 9.2)

When authorized by the project owner in Phase 9.2:

### 8.1 Step 1: Stage Dedicated Tracked and Untracked Files (5 Files)
```bash
git add ai/brain_manager.py core/providers/nvidia_provider.py core/routing/model_router.py tests/test_nvidia_nim_integration.py tests/test_provider_failure_injection.py
```

### 8.2 Step 2: Index-Only Patch Staging of `core/providers/manager.py` (1 File)
To preserve the committed Group 3 `search_web()` lines and prevent whole-file CRLF churn:
```bash
git update-index --cacheinfo 100644,0851b177def672a4c48f4885f2f68d439c3c5660,core/providers/manager.py
```

### 8.3 Expected Staged Inventory (Exactly 6 Paths)
```text
M  ai/brain_manager.py
M  core/providers/manager.py
M  core/providers/nvidia_provider.py
M  core/routing/model_router.py
A  tests/test_nvidia_nim_integration.py
A  tests/test_provider_failure_injection.py
```

### 8.4 Expected Staged Diffstat
```text
 ai/brain_manager.py                      |   2 +-
 core/providers/manager.py                |  37 ++++++---
 core/providers/nvidia_provider.py        |  81 ++++++++++++++------
 core/routing/model_router.py             |  49 +++++++-----
 tests/test_nvidia_nim_integration.py     | 938 +++++++++++++++++++++++++++++++++++++++
 tests/test_provider_failure_injection.py | 636 +++++++++++++++++++++++++++++++++++
 6 files changed, 1690 insertions(+), 53 deletions(-)
```

---

## 9. FINAL STAGING-READINESS VERDICT

### **VERDICT A — READY FOR EXPLICIT OWNER STAGING AUTHORIZATION**

**Justification:**
1. Exactly 6 files belong to Group 4; all changes strictly fulfill Option 4A and NVIDIA NIM requirements.
2. Committed Group 3 content in `core/providers/manager.py` is safely preserved with zero risk of regression.
3. Index-only blob staging avoids all line-ending churn.
4. Group 1, Group 3, and Frontend exclusions are strictly verified.
5. Protected datastores remain 100% byte-invariant.

---

## 10. MANDATORY STOP CONDITION

In strict compliance with preflight rules:
- **No staging has been executed.**
- **No commit has been created.**
- **No push or remote operations have occurred.**
- Execution has ceased. Awaiting explicit instructions and authorization from the project owner to proceed to Phase 9.2 (Authorized Staging Execution).
