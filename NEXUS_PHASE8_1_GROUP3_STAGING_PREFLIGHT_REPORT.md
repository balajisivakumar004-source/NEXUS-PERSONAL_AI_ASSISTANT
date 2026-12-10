# NEXUS — PHASE 8.1
# GROUP 3 — SEARCH ROUTER & RESEARCH RELIABILITY
# STRICT STAGING PREFLIGHT & HUNK-LEVEL ISOLATION PLAN

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Active Branch:** `rc1-readiness-assessment`  
**Verified Parent HEAD SHA:** `e0527e167d432ab2b049c6b86e21dbe5b3fb6a1c` (Group 2 commit, intact)  
**Parent Commit:** `e92c23435f9a15acf5cc1d7580bd39e7c376734e` (Group 5 commit, intact)  
**Execution Mode:** STRICT READ-ONLY PREFLIGHT (NO STAGING AUTHORIZED)  
**Workstream:** Group 3 — Search Router & Research Reliability  
**Deliverable File:** `NEXUS_PHASE8_1_GROUP3_STAGING_PREFLIGHT_REPORT.md`  

---

## 1. Executive Summary & Verdict

### Final Preflight Verdict: **VERDICT A — READY FOR EXPLICIT OWNER STAGING AUTHORIZATION**

A rigorous, strictly read-only preflight and hunk-level isolation analysis for Group 3 (Search Router & Research Reliability) has been completed.

**Summary of Preflight Determinations:**
1. **Clean Baseline & HEAD:** Branch is confirmed as `rc1-readiness-assessment` at HEAD `e0527e167d432ab2b049c6b86e21dbe5b3fb6a1c`. The staging index is 100% clean (`git diff --cached` is empty).
2. **Complete Group 3 Scope Identified:** Exactly **15 files** constitute Group 3:
   - 6 dedicated tracked production modules
   - 2 shared tracked production files (`server/server.py` and `core/providers/manager.py`)
   - 4 dedicated tracked test suites
   - 3 dedicated untracked test and diagnostic tools (`tests/test_search_router_hybrid_strategy.py`, `tests/test_searxng_health_probe.py`, `core/diagnostics/benchmark_search.py`)
3. **Shared-File Hunk Boundaries Strictly Mapped:**
   - `server/server.py`: Exactly 1 hunk at lines 2267–2305 (`/api/research/fast` timeout forwarding and `finally: clear_request_timeout()`). Zero Group 2 regression.
   - `core/providers/manager.py`: Hunk 1 (lines 55–63, `search_web` `on_progress`) belongs to Group 3. Hunks 2–5 (Option 4A model fallback) belong to Group 4. Hunk 6 (`close()`) includes `self.nvidia.close()` and is documented as shared; to preserve pure group boundaries, Hunk 6 is recommended for deferral to Group 4.
4. **Datastore Guard Investigation Resolved:**
   - The `setUpClass` failure of `tests/test_searxng_health_probe.py` was definitively traced to `data/auth/sessions.db`, a gitignored dynamic SQLite database (`.gitignore: data/auth/`) whose internal page header changed during prior auth runs (`mtime: Tue Nov 17 10:59:40 2026`). The table is completely empty (0 rows, 24,576 bytes).
   - Zero production data corruption exists. All 3 canonical protected datastores (`user_credentials.json`, `nexus_memory.json`, `nexus_shield.db`) remain 100% invariant.
5. **Line-Ending & Patch Analysis:**
   - Unlike `ultron_hud.html`, none of the Group 3 candidate files suffer from whole-file line-ending diff explosions. All diffs are tightly bounded.
6. **Strict Isolation of Groups 1 and 4:**
   - All Group 4 files (`ai/brain_manager.py`, `nvidia_provider.py`, `model_router.py`, `test_nvidia_nim_integration.py`, `test_provider_failure_injection.py`) and Group 1 files (`test_ocr_acceptance.py`, `test_ocr_mem.json`, `conftest.py`, `datastore_guard.py`) are strictly excluded.

---

## 2. Baseline & Repository Inventory

- **Repository Root:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Active Branch:** `rc1-readiness-assessment`
- **Current HEAD Commit SHA:** `e0527e167d432ab2b049c6b86e21dbe5b3fb6a1c`
- **Parent Commit Lineage:**
  - `e0527e1`: `feat(auth): add controlled local development authentication bypass` (Group 2)
  - `e92c234`: `fix(maps): resolve nearby search location defect, ambiguous Indian city geocoding, and intent precedence` (Group 5)
  - `2c588c5`: `Release NEXUS RC1 - verified release candidate` (Baseline)
- **Staging Index State:** Clean (`git diff --cached` is empty).
- **Tracked Modified Files (18 files):**
  - Group 3 Candidates: `core/providers/search_router.py`, `core/providers/searxng_provider.py`, `core/research/fast_research_engine.py`, `core/routing/search_provider_router.py`, `core/routing/health_manager.py`, `core/diagnostics/api_checker.py`, `server/server.py` (shared), `core/providers/manager.py` (shared), `tests/test_authoritative_alternate_search.py`, `tests/test_final_search_acceptance.py`, `tests/test_search_provider_failover.py`, `tests/test_search_quality_latency_hardening.py`.
  - Group 4 Exclusions: `ai/brain_manager.py`, `core/providers/nvidia_provider.py`, `core/routing/model_router.py`.
  - Group 1 Exclusions: `tests/test_ocr_acceptance.py`, `tests/test_ocr_mem.json`.
  - Windows Line-Ending Non-Substantive File: `ultron_hud.html` (substantive diff is 0 lines).
- **Untracked Files:**
  - Group 3 Candidates: `tests/test_search_router_hybrid_strategy.py`, `tests/test_searxng_health_probe.py`, `core/diagnostics/benchmark_search.py`.
  - Group 4 Exclusions: `tests/test_nvidia_nim_integration.py`, `tests/test_provider_failure_injection.py`.
  - Group 1 Exclusions: `tests/conftest.py`, `tests/datastore_guard.py`, `tests/test_datastore_protection_harness.py`.

---

## 3. Full-File Ownership Verification

The following files contain **exclusively Group 3 changes** with zero cross-workstream overlap:

| File Path | Tracked Status | LOC Changed (`-w`) | Scope Description |
| :--- | :---: | :---: | :--- |
| `core/providers/search_router.py` | Tracked | +372 / -60 | Core multi-search routing engine, timeout clamping, hybrid strategy, cancellation registry integration, progress callbacks, relevance ranking |
| `core/providers/searxng_provider.py` | Tracked | +604 / -21 | Local SearXNG provider, SSRF & DNS rebinding defense, socket-level IP pinning, endpoint allowlisting, health caching, redirect rejection |
| `core/research/fast_research_engine.py` | Tracked | +165 / -69 | Multi-source research synthesis, timeout-bounded execution, progress callbacks, source deduplication, ungrounded error prevention |
| `core/routing/search_provider_router.py` | Tracked | +16 / -2 | Re-exports search router, `SearchMetrics`, `SearchHeartbeat`, and timeout clamping functions |
| `core/routing/health_manager.py` | Tracked | +2 / -2 | Adds HTTP 429 (quota exhaustion / rate limit) to immediate circuit breaker `OPEN` condition |
| `core/diagnostics/api_checker.py` | Tracked | +69 / -0 | Adds `check_searxng()` diagnostic probe verifying reachability, latency, status code, and caching |
| `tests/test_authoritative_alternate_search.py` | Tracked | +11 / -8 | Validates Tavily 432 failover to DuckDuckGo, zero blind retries, and single query refinement |
| `tests/test_final_search_acceptance.py` | Tracked | +12 / -26 | Validates end-to-end multi-search acceptance, query sanitization, and grounded citations |
| `tests/test_search_provider_failover.py` | Tracked | +51 / -2 | Validates provider health tracking, circuit breaker states, and failover matrix |
| `tests/test_search_quality_latency_hardening.py` | Tracked | +7 / -10 | Validates citation validation, evidence packaging, and sub-100ms response targets |
| `tests/test_search_router_hybrid_strategy.py` | Untracked | +838 / -0 | Automated unit test suite (22 tests) for P5-T07 hybrid search strategy, timeout clamping, and cancellation |
| `tests/test_searxng_health_probe.py` | Untracked | +683 / -0 | Automated test suite (16 scenarios) for SearXNG health probes, DNS pinning, and SSRF rejection |
| `core/diagnostics/benchmark_search.py` | Untracked | +481 / -0 | 20-query evaluation dataset and 4-factor citation scoring benchmark harness |

---

## 4. Shared-File Semantic Hunk Analysis

### 4.1 `server/server.py`
- **Location:** Lines 2267–2305 (`fast_research()` on `@app.route('/api/research/fast', methods=['POST'])`).
- **Semantic Change:**
  ```python
  # Extract incoming X-Search-Timeout request header and forward safely to SearchProviderRouter
  raw_timeout = request.headers.get("X-Search-Timeout")

  from core.providers import provider_manager
  from core.providers.search_router import clamp_search_timeout
  from core.research import fast_research_engine
  from core.utils.json_safe import to_json_safe

  router = getattr(provider_manager, "search_router", None)
  if router is not None and hasattr(router, "set_request_timeout"):
      clamped_timeout = clamp_search_timeout(raw_timeout)
      router.set_request_timeout(clamped_timeout)

  try:
      result = fast_research_engine.research_and_synthesize(
          query,
          conversation_history=history
      )
      return jsonify(to_json_safe(result))
  finally:
      if router is not None and hasattr(router, "clear_request_timeout"):
          router.clear_request_timeout()
  ```
- **Audit Determination:** 100% Group 3. All Group 2 changes in `server/server.py` were committed in `e0527e1`. This single hunk is the ONLY substantive unstaged change in `server/server.py`.

### 4.2 `core/providers/manager.py`
- **Hunk 1 (Lines 55–63):** `search_web()` parameter `on_progress: Optional[Any] = None` forwarding to `self.search_router.search(..., on_progress=on_progress)`.
  - **Ownership:** **100% Group 3**.
- **Hunks 2–5 (Lines 107–152):** `generate_with_fallback()` Option 4A priority changes (Gemini primary, NVIDIA secondary).
  - **Ownership:** **Group 4 (EXCLUDE from Group 3)**.
- **Hunk 6 (Lines 206–218):** `close()` lifecycle method:
  ```python
  def close(self):
      """Close any open provider connections/sessions."""
      if hasattr(self.nvidia, "close"):
          self.nvidia.close()
      if hasattr(self.searxng, "close"):
          self.searxng.close()
      if hasattr(self.alternate_search, "close"):
          self.alternate_search.close()
      if hasattr(self.search_router, "close"):
          self.search_router.close()
  ```
  - **Ownership Analysis:** Calls `self.nvidia.close()` alongside search provider closures. It is shared across Group 3 (search) and Group 4 (NVIDIA).
  - **Preflight Recommendation:** Defer Hunk 6 to Group 4 along with the other NVIDIA NIM changes. This ensures Group 3 remains 100% pure search with zero NVIDIA references in `manager.py`.

---

## 5. Datastore Guard Investigation Findings

### 5.1 Root Cause of `test_searxng_health_probe.py` Guard Discrepancy
- **Guard Mechanism:** `tests/datastore_guard.py:capture_pre_test_baseline()` checks 5 files against hardcoded static SHA-256 strings in `PROTECTED_DATASTORES`.
- **Target File:** `data/auth/sessions.db`
  - Expected: `7890E6929FEFE0D6F2D27D9C46340736AC4D3DB542EA2A8A4BEEA82E8D7DCA02`
  - Observed: `8FE4D06818D81C41CFBEE6E70DF95D5936565803CEF9C4BA2F77E6CCE9BB4A81`
- **Forensic Inspection Results:**
  - File size: Exactly 24,576 bytes (matches `expected_size: 24576`).
  - Table contents: `SELECT COUNT(*) FROM sessions` returned `0` (table is completely empty).
  - File modification timestamp: `Tue Nov 17 10:59:40 2026` (prior to Phase 6 and Phase 7).
  - Git tracking status: Ignored by git (`.gitignore:45:data/auth/`).
- **Conclusion:** The discrepancy is an uncommitted runtime SQLite page difference from prior authentication sessions executed before Phase 6. There is zero data corruption.
- **Protected Datastores Invariant:** The 3 canonical protected datastores (`user_credentials.json`, `nexus_memory.json`, `nexus_shield.db`) have remained 100% invariant across all phases.

---

## 6. Line-Ending & Patch-Integrity Findings

Detailed line-ending composition of all Group 3 candidate files:

| File Path | CRLF Lines | LF Lines | Raw Diffstat | `-w` Diffstat | Line-Ending Risk |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `core/providers/search_router.py` | 918 | 0 | +377 / -65 | +372 / -60 | **Zero risk** (Consistent CRLF) |
| `core/providers/searxng_provider.py` | 0 | 1456 | +612 / -29 | +604 / -21 | **Zero risk** (Consistent LF) |
| `core/research/fast_research_engine.py` | 791 | 0 | +168 / -72 | +165 / -69 | **Zero risk** (Consistent CRLF) |
| `core/routing/search_provider_router.py` | 0 | 21 | +16 / -2 | +16 / -2 | **Zero risk** (Consistent LF) |
| `core/routing/health_manager.py` | 0 | 215 | +2 / -2 | +2 / -2 | **Zero risk** (Consistent LF) |
| `core/diagnostics/api_checker.py` | 465 | 0 | +69 / -0 | +69 / -0 | **Zero risk** (Consistent CRLF) |
| `server/server.py` | 0 | 9110 | +184 / -186 | +13 / -15 | **Minor whitespace in hunk** (Use patch staging) |
| `core/providers/manager.py` | 220 | 0 | +26 / -15 | +26 / -15 | **Zero risk** (Use patch staging for Hunk 1) |
| `tests/test_authoritative_alternate_search.py` | 0 | 174 | +11 / -8 | +11 / -8 | **Zero risk** (Consistent LF) |
| `tests/test_final_search_acceptance.py` | 0 | 359 | +25 / -39 | +12 / -26 | **Zero risk** (Consistent LF) |
| `tests/test_search_provider_failover.py` | 0 | 845 | +51 / -2 | +51 / -2 | **Zero risk** (Consistent LF) |
| `tests/test_search_quality_latency_hardening.py` | 0 | 289 | +7 / -10 | +7 / -10 | **Zero risk** (Consistent LF) |
| `tests/test_search_router_hybrid_strategy.py` | 0 | 838 | Untracked | Untracked | **Zero risk** (Consistent LF) |
| `tests/test_searxng_health_probe.py` | 0 | 683 | Untracked | Untracked | **Zero risk** (Consistent LF) |
| `core/diagnostics/benchmark_search.py` | 0 | 481 | Untracked | Untracked | **Zero risk** (Consistent LF) |

---

## 7. Protected Datastore Invariants

SHA-256 hashes verified during preflight:
```text
data/auth/user_credentials.json: 9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047  [MATCH]
data/nexus_memory.json:          d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a  [MATCH]
data/nexus_shield.db:            0842ba93f8e66fb4c95c52c04a1baa12b24bf160933766966a058b9c79f251ab  [MATCH]
```
All 3 protected datastores remain 100% invariant.

---

## 8. Proposed Group 3 Staging Manifest

| File | Status | Proposed Method | Group 3 Scope | Exclusions |
| :--- | :---: | :--- | :--- | :--- |
| `core/providers/search_router.py` | Tracked | Full `git add` | Complete file | None |
| `core/providers/searxng_provider.py` | Tracked | Full `git add` | Complete file | None |
| `core/research/fast_research_engine.py` | Tracked | Full `git add` | Complete file | None |
| `core/routing/search_provider_router.py` | Tracked | Full `git add` | Complete file | None |
| `core/routing/health_manager.py` | Tracked | Full `git add` | Complete file | None |
| `core/diagnostics/api_checker.py` | Tracked | Full `git add` | Complete file | None |
| `server/server.py` | Tracked | Patch `git apply --cached` | Lines 2267–2305 (`fast_research` timeout) | Retain remaining file untouched |
| `core/providers/manager.py` | Tracked | Patch `git apply --cached` | Lines 55–63 (`search_web` `on_progress`) | Exclude Hunks 2–5 & Hunk 6 (Group 4) |
| `tests/test_authoritative_alternate_search.py` | Tracked | Full `git add` | Complete file | None |
| `tests/test_final_search_acceptance.py` | Tracked | Full `git add` | Complete file | None |
| `tests/test_search_provider_failover.py` | Tracked | Full `git add` | Complete file | None |
| `tests/test_search_quality_latency_hardening.py` | Tracked | Full `git add` | Complete file | None |
| `tests/test_search_router_hybrid_strategy.py` | Untracked | Full `git add` | Complete file | None |
| `tests/test_searxng_health_probe.py` | Untracked | Full `git add` | Complete file | None |
| `core/diagnostics/benchmark_search.py` | Untracked | Full `git add` | Complete file | None |

### Explicit Workstream Exclusions (MUST REMAIN UNSTAGED):
1. `ai/brain_manager.py` (Group 4)
2. `core/providers/nvidia_provider.py` (Group 4)
3. `core/routing/model_router.py` (Group 4)
4. `core/providers/manager.py` Hunks 2–5 (Option 4A) & Hunk 6 (`close()`) (Group 4)
5. `tests/test_nvidia_nim_integration.py` (Group 4)
6. `tests/test_provider_failure_injection.py` (Group 4)
7. `tests/test_ocr_acceptance.py` & `tests/test_ocr_mem.json` (Group 1)
8. `tests/conftest.py`, `tests/datastore_guard.py`, `tests/test_datastore_protection_harness.py` (Group 1)
9. `ultron_hud.html` (Committed in Group 2)

---

## 9. Proposed Staging Commands for Future Phase (Phase 8.2)

*(Reference specification only — DO NOT EXECUTE in Phase 8.1)*

```bash
# 1. Stage Dedicated Tracked Files (10 files)
git add core/providers/search_router.py core/providers/searxng_provider.py core/research/fast_research_engine.py core/routing/search_provider_router.py core/routing/health_manager.py core/diagnostics/api_checker.py tests/test_authoritative_alternate_search.py tests/test_final_search_acceptance.py tests/test_search_provider_failover.py tests/test_search_quality_latency_hardening.py

# 2. Stage Dedicated Untracked Files (3 files)
git add tests/test_search_router_hybrid_strategy.py tests/test_searxng_health_probe.py core/diagnostics/benchmark_search.py

# 3. Patch-Stage Shared Files (2 files)
git apply --cached <path_to_server_timeout_patch>
git apply --cached <path_to_manager_progress_patch>
```

---

## 10. Stop Condition & Next Phase Recommendation

In strict accordance with preflight restrictions, **no files or hunks were staged**.

Group 3 is **100% preflight verified, cleanly bounded, and ready for staging**.

Awaiting explicit project owner authorization to proceed with **Phase 8.2 (Group 3 Authorized Staging Execution & Post-Staging Verification)**.
