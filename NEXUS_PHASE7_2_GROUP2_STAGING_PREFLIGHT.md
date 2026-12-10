# NEXUS — PHASE 7.2
# GROUP 2 AUTHENTICATION & SECURITY
# STAGING PREFLIGHT & HUNK-LEVEL ISOLATION PLAN

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Execution Timestamp:** `2026-11-18T11:35:00+05:30`  
**Preflight Mode:** STRICT READ-ONLY STAGING PREFLIGHT  
**Staging Verdict:** **A — READY (EXACT GROUP 2 STAGING PLAN VERIFIED)**

---

## 1. Executive Summary

This preflight analysis establishes a comprehensive, patch-level staging and hunk-isolation plan for **Commit Group 2 (Authentication & Security)** on branch `rc1-readiness-assessment` at parent HEAD `e92c23435f9a15acf5cc1d7580bd39e7c376734e`.

- **Scope & Candidate Files:** Exactly 6 candidate files (4 dedicated, 2 shared).
  - Dedicated: `core/auth/__init__.py`, `core/auth/decorators.py`, `core/auth/dev_bypass.py`, `tests/test_local_dev_auth_bypass.py`.
  - Shared: `server/server.py` (7 of 8 hunks), `ultron_hud.html` (all 5 remaining hunks).
- **Group 3 Boundary Guard:** Hunk 7 of `server/server.py` (`/api/research/fast` forwarding `X-Search-Timeout` to `SearchProviderRouter`) belongs strictly to **Group 3 (`search/router`)** and is 100% excluded from Group 2 staging.
- **Hunk-Level Dry-Run Verification:** Preflight dry-run testing (`git apply --ignore-whitespace --cached --check`) confirms that the isolated Group 2 patches for `server/server.py` and `ultron_hud.html` apply with exit code 0 without modifying working-tree files or altering unrelated lines.
- **Strict Read-Only Enforcement:** Zero files were staged, the Git index remains completely clean (`git diff --cached` empty), and all three protected datastores match their baseline SHA-256 hashes bit-for-bit.

---

## 2. Baseline Verification

| Parameter | Expected Value | Observed Value | Status |
| :--- | :--- | :--- | :--- |
| **Branch** | `rc1-readiness-assessment` | `rc1-readiness-assessment` | **PASS** |
| **Current HEAD** | `e92c23435f9a15acf5cc1d7580bd39e7c376734e` | `e92c23435f9a15acf5cc1d7580bd39e7c376734e` | **PASS** |
| **Parent Commit** | `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` | `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` | **PASS** |
| **Commit Subject** | `fix(maps): resolve nearby search location defect, ambiguous Indian city geocoding, and intent precedence` | `fix(maps): resolve nearby search location defect, ambiguous Indian city geocoding, and intent precedence` | **PASS** |
| **Index State** | Empty (0 staged diffs) | Clean (`git diff --cached` empty) | **PASS** |
| **Running Background Task** | Server on `127.0.0.1:3000` (`task-66390`) | Running (unaffected) | **PASS** |

---

## 3. Group 2 File Inventory & Classification

```text
========================================================================================
File Path                                Classification  Hunks to Stage  Workstream
========================================================================================
core/auth/__init__.py                    Tracked/Mod     2 hunks (All)   Group 2 Dedicated
core/auth/decorators.py                  Tracked/Mod     4 hunks (All)   Group 2 Dedicated
core/auth/dev_bypass.py                  Untracked/New   Full File       Group 2 Dedicated
tests/test_local_dev_auth_bypass.py      Untracked/New   Full File       Group 2 Dedicated
server/server.py                         Tracked/Mod     7 of 8 hunks    Shared (G2 Auth / G3 Search)
ultron_hud.html                          Tracked/Mod     5 hunks (All)   Shared (G2 Auth Remaining)
========================================================================================
```

### Artifact Exclusions
The following untracked files are explicitly **excluded** from Group 2:
- Audit reports (`NEXUS_*.md`, `audit_reports/`).
- Group 1 Datastore Guard files (`tests/conftest.py`, `tests/datastore_guard.py`, `tests/test_datastore_protection_harness.py`, `tests/test_ocr_*`).
- Group 3 Search files (`core/providers/search_router.py`, `core/research/fast_research_engine.py`, `tests/test_search_*`, `tests/test_searxng_*`, `core/diagnostics/benchmark_search.py`).
- Group 4 Provider files (`ai/brain_manager.py`, `core/providers/nvidia_provider.py`, `tests/test_nvidia_*`, `tests/test_provider_*`).

---

## 4. Shared-File Hunk Isolation & Group 3 Exclusion

### 4.1 `server/server.py` Hunk Map & Boundary Analysis

Under `git diff -U3 server/server.py`, exactly 8 hunks exist. Their classification is verified as follows:

| Hunk # | Header & Context | Lines (Base $\rightarrow$ Working) | Description | Assigned Group | Action in G2 |
| :---: | :--- | :--- | :--- | :---: | :---: |
| **1** | `@@ -264,6 +264,9 @@` | Lines 264–270 | Imports dev bypass functions from `core.auth` | Group 2 | **INCLUDE** |
| **2** | `@@ -292,6 +295,7 @@` | Line 295 | Adds `"/login"` to `PUBLIC_PATHS` allowlist | Group 2 | **INCLUDE** |
| **3** | `@@ -337,53 +341,110 @@` | Lines 341–395 | `enforce_security_and_auth()` dev bypass evaluation & loopback CSRF origin check | Group 2 | **INCLUDE** |
| **4** | `@@ -402,7 +463,12 @@` | Lines 463–475 | `PERMISSION_DENIED` audit log enhancement with dev mode context | Group 2 | **INCLUDE** |
| **5** | `@@ -430,21 +496,53 @@` | Lines 496–545 | `/api/auth/status` reporting `dev_bypass` state & dynamic CSRF token | Group 2 | **INCLUDE** |
| **6** | `@@ -901,13 +999,13 @@` | Lines 999–1008 | `@app.route('/login', methods=['GET'])` route on `def index():` | Group 2 | **INCLUDE** |
| **7** | `@@ -2169,40 +2267,38 @@` | Lines 2267–2300 | `/api/research/fast` forwarding `X-Search-Timeout` to `SearchProviderRouter` | **Group 3** | **STRICTLY EXCLUDE** |
| **8** | `@@ -8985,6 +9081,27 @@` | Lines 9081–9105 | Startup preflight loopback validation & audit logging for dev bypass | Group 2 | **INCLUDE** |

#### Group 3 Exclusion Verification
Hunk 7 modifies lines 2267–2300 of `server/server.py`. It inspects `request.headers.get("X-Search-Timeout")`, accesses `provider_manager.search_router`, calls `clamp_search_timeout`, and sets the router timeout. This change is functionally and logically decoupled from authentication and belongs strictly to Group 3.
**Confirmation:** Excluding Hunk 7 leaves the base `/api/research/fast` implementation intact, ensuring zero contamination of Group 2.

### 4.2 `ultron_hud.html` Hunk Map & Boundary Analysis

With Group 5 proximity/intent hunks (2–9) committed in `e92c234`, exactly 5 unstaged semantic hunks remain in `ultron_hud.html` (`git diff --ignore-space-at-eol`):

| Hunk # | Header & Target | Description | Group | Action |
| :---: | :--- | :--- | :---: | :---: |
| **1** | `@@ -7912,36 +7912,61 @@` | `renderNexusDevBypassIndicator()` badge & bypass-aware `checkNexusAuth()` | Group 2 | **INCLUDE** |
| **2** | `@@ -21237,21 +21262,17 @@` | `#nexus-auth-return-btn` ("← RETURN TO DASHBOARD") HTML button | Group 2 | **INCLUDE** |
| **3** | `@@ -21265,8 +21286,18 @@` | `showNexusAuthModal()` logic controlling return button visibility | Group 2 | **INCLUDE** |
| **4** | `@@ -21292,65 +21323,44 @@` | `submitNexusAuth()` dev bypass state clearance and URL pushState | Group 2 | **INCLUDE** |
| **5** | `@@ -21383,11 +21393,13 @@` | `document.readyState` safety check before calling `checkNexusAuth()` | Group 2 | **INCLUDE** |

*All 5 hunks belong 100% to Group 2. Zero Group 3, 4, or 5 modifications exist in `ultron_hud.html`.*

---

## 5. Proposed Staging Sequence & Commands

When owner authorization is granted in Phase 7.3, staging will execute via this exact sequence:

### Step 1: Stage Dedicated Tracked Files
```bash
git add core/auth/__init__.py core/auth/decorators.py
```
- *Stages:* 2 tracked files (+61 lines, -9 lines).
- *Leaves Untouched:* All other working-tree files.

### Step 2: Stage Dedicated Untracked Files
```bash
git add core/auth/dev_bypass.py tests/test_local_dev_auth_bypass.py
```
- *Stages:* 2 new files (+716 lines total).
- *Leaves Untouched:* All other untracked reports, test harnesses, and diagnostics.

### Step 3: Stage Group 2 Hunks from `server/server.py` via Patch Isolation
Execute a Python script to extract Hunks 1, 2, 3, 4, 5, 6, and 8 from `git diff server/server.py` into a temporary patch file (`.git/group2_server.patch`), then apply:
```bash
git apply --ignore-whitespace --cached .git/group2_server.patch
```
- *Stages:* Only the 7 authentication hunks in `server/server.py`.
- *Leaves Untouched:* Hunk 7 (`/api/research/fast` search router timeout parameter) remains unstaged in the working tree for Group 3.

### Step 4: Stage Remaining Group 2 Hunks from `ultron_hud.html` via Patch Isolation
Extract `git diff ultron_hud.html` into a temporary patch file (`.git/group2_hud.patch`), then apply:
```bash
git apply --ignore-whitespace --cached .git/group2_hud.patch
```
- *Stages:* Only the 5 authentication hunks in `ultron_hud.html`.
- *Leaves Untouched:* File formatting and mixed line endings of non-modified sections are preserved.

### Dry-Run Validation Result
In preflight testing, `git apply --ignore-whitespace --cached --check` was executed for both patches:
- `server/server.py` (Group 2 hunks only): **Exit Code 0 (Clean Apply)**
- `ultron_hud.html` (5 hunks): **Exit Code 0 (Clean Apply)**

---

## 6. Pre-Commit Quality & Diff Analysis

### 6.1 Expected Staging Statistics
If executed, Group 2 staging would produce:
- **Total Staged Files:** Exactly **6** (`core/auth/__init__.py`, `core/auth/decorators.py`, `core/auth/dev_bypass.py`, `server/server.py`, `tests/test_local_dev_auth_bypass.py`, `ultron_hud.html`).
- **Total Staged Hunks:** 20 hunks / file-adds.
- **Estimated Net Changeset:** ~+1,100 lines, ~-100 lines.

### 6.2 Expected Unstaged Changes Remaining
- Tracked modified: `server/server.py` (Hunk 7), plus 18 other tracked files for Groups 1, 3, 4.
- Untracked: 27 files (audit reports, Group 1 datastore guard tests, Group 3 search tests, Group 4 model tests).

### 6.3 Whitespace Analysis
- Pre-existing trailing spaces in `server/server.py` and `ultron_hud.html` are carried over from working-tree context.
- Using `--ignore-whitespace` during patch application ensures no whitespace mutations or syntax corruptions occur.

---

## 7. Protected Datastore Invariants

SHA-256 baseline hashes verified via Python before and after preflight analysis:

| Datastore Path | Expected SHA-256 Baseline | Preflight Observed SHA-256 | Invariance Status |
| :--- | :--- | :--- | :--- |
| `data/auth/user_credentials.json` | `9CE5881E33FF39437ECEB20E64C6E81197E6BF94EC644585E470B74B758DC047` | `9CE5881E33FF...` | **INVARIANT (MATCH)** |
| `data/nexus_memory.json` | `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` | `D0DAA511B04F...` | **INVARIANT (MATCH)** |
| `data/nexus_shield.db` | `0842BA93F8E66FB4C95C52C04A1BAA12B24BF160933766966A058B9C79F251AB` | `0842BA93F8E6...` | **INVARIANT (MATCH)** |

---

## 8. Final Verdict

# Verdict: A — READY

The exact staging plan for Group 2 is fully verified. Hunk boundaries are strictly delineated, Group 3 exclusion is guaranteed, patch dry-runs confirm clean application with zero conflicts, and datastore integrity is 100% preserved.

---

### Mandatory Stop Condition Observed

Zero staging operations have been executed. The Git staging index is 100% clean. Standing by for project owner authorization to proceed with **Phase 7.3: Group 2 Hunk-Level Staging & Verification**.
