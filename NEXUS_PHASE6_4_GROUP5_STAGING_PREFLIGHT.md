# NEXUS — PHASE 6.4: GROUP 5 FINAL STAGING PREFLIGHT (READ-ONLY)
## Nearby Location Search, Indian Geographic Context, & Precedence Routing

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**Base Commit HEAD:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` (`Release NEXUS RC1 - verified release candidate`)  
**Execution Mode:** STRICT READ-ONLY STAGING PREFLIGHT  
**Deliverable File:** `NEXUS_PHASE6_4_GROUP5_STAGING_PREFLIGHT.md`  
**Preflight Date:** November 17, 2026  

---

## 1. PREFLIGHT VERDICT

$$\mathbf{PREFLIGHT\ VERDICT:\ B\ —\ HOLD\ (CLARIFICATION\ REQUIRED\ ON\ ULTRON\_HUD.HTML\ STAGING\ STRATEGY)}$$

*(Note: If the project owner approves hunk-patch staging or sequential execution after Group 2, the exact hunk boundary is **A — READY**).*

### Primary Preflight Finding:
1. **Three Files Are 100% Ready & Pure:**  
   `core/maps_places_service.py`, `core/intent/intent_recognizer.py`, and `tests/test_indian_city_disambiguation.py` contain **zero cross-group hunks**. 100% of their modifications belong strictly to Group 5.
2. **One File Is Shared Across Workstreams:**  
   `ultron_hud.html` contains **13 total hunks**:
   - **Hunks 2–9** belong to **Group 5 (Maps, Nearby Stopwords, & Precedence Routing)**.
   - **Hunk 1 and Hunks 10–13** belong to **Group 2 (Auth/Security: Dev Bypass Badge, Login Return Button, & Auth Checking)**.
3. **Core Conclusion on Staging Feasibility:**  
   All four files **CANNOT** be staged together as whole files (`git add <file>`) without pulling Group 2 changes into Group 5. Staging must be placed on **HOLD** pending owner clarification on the preferred staging path (Hunk-Patch Staging vs. Sequential Group 2 Execution).

---

## 2. BRANCH AND HEAD VERIFICATION

Live commands executed on working tree:
```bash
git rev-parse --abbrev-ref HEAD
# Output: rc1-readiness-assessment

git rev-parse HEAD
# Output: 2c588c515bbeaf99f83007fc3a93b5ab8467e8f7
```

- **Branch:** `rc1-readiness-assessment` (Verified match).
- **Commit HEAD:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` (Verified match).
- **Index State:** `git diff --cached` is completely empty. Exactly 0 bytes staged.

---

## 3. LIVE WORKING-TREE STATUS SUMMARY

Complete `git status --porcelain` audit:

```text
 M ai/brain_manager.py
 M core/auth/__init__.py
 M core/auth/decorators.py
 M core/diagnostics/api_checker.py
 M core/intent/intent_recognizer.py
 M core/maps_places_service.py
 M core/providers/manager.py
 M core/providers/nvidia_provider.py
 M core/providers/search_router.py
 M core/providers/searxng_provider.py
 M core/research/fast_research_engine.py
 M core/routing/health_manager.py
 M core/routing/model_router.py
 M core/routing/search_provider_router.py
 M server/server.py
 M tests/test_authoritative_alternate_search.py
 M tests/test_final_search_acceptance.py
 M tests/test_ocr_acceptance.py
 M tests/test_ocr_mem.json
 M tests/test_search_provider_failover.py
 M tests/test_search_quality_latency_hardening.py
 M ultron_hud.html
?? NEXUS_CSRF_FIX_FINAL_CLOSURE_REPORT.md
?? NEXUS_LIVE_SEARCH_CONFIGURATION_FIX_REPORT.md
?? NEXUS_LIVE_SEARCH_FAILURE_ROOT_CAUSE_REPORT.md
?? NEXUS_NEARBY_SEARCH_LOCATION_ROOT_CAUSE_REPORT.md
?? NEXUS_NEARBY_SEARCH_PHASE2_IMPLEMENTATION_REPORT.md
?? NEXUS_NEARBY_SEARCH_PHASE3_INDEPENDENT_ACCEPTANCE_AUDIT.md
?? NEXUS_NEARBY_SEARCH_PHASE4_IMPLEMENTATION_REPORT.md
?? NEXUS_NEARBY_SEARCH_PHASE5_INDEPENDENT_FINAL_ACCEPTANCE_AUDIT.md
?? NEXUS_PHASE6_1_DISCREPANCY_VERIFICATION_REPORT.md
?? NEXUS_PHASE6_2_INDIAN_LOCATION_CONTEXT_AUDIT.md
?? NEXUS_PHASE6_3A_IMPLEMENTATION_READINESS.md
?? NEXUS_PHASE6_3B_IMPLEMENTATION_VERIFICATION_REPORT.md
?? NEXUS_PHASE6_3C_INDEPENDENT_ACCEPTANCE_AUDIT.md
?? NEXUS_PHASE6_GIT_CHANGE_CONTROL_AUDIT.md
?? audit_reports/release_candidates/
?? core/auth/dev_bypass.py
?? core/diagnostics/benchmark_search.py
?? tests/conftest.py
?? tests/datastore_guard.py
?? tests/test_datastore_protection_harness.py
?? tests/test_indian_city_disambiguation.py
?? tests/test_local_dev_auth_bypass.py
?? tests/test_nvidia_nim_integration.py
?? tests/test_provider_failure_injection.py
?? tests/test_search_router_hybrid_strategy.py
?? tests/test_searxng_health_probe.py
```

### Inventory Reconciliation:
- **Tracked Modified Files:** Exactly 22 files.
- **Untracked Items:** Exactly 26 items:
  - 14 technical reports in repository root (Phases 1–6.3C).
  - 1 directory: `audit_reports/release_candidates/`.
  - 2 core files: `core/auth/dev_bypass.py`, `core/diagnostics/benchmark_search.py`.
  - 9 test files: `tests/conftest.py`, `tests/datastore_guard.py`, `tests/test_datastore_protection_harness.py`, `tests/test_indian_city_disambiguation.py`, `tests/test_local_dev_auth_bypass.py`, `tests/test_nvidia_nim_integration.py`, `tests/test_provider_failure_injection.py`, `tests/test_search_router_hybrid_strategy.py`, `tests/test_searxng_health_probe.py`.
- **Scratch / Build Artifacts:** Verified zero temporary scripts, scratch files, or test cache artifacts exist in the repository tree.

---

## 4. PROPOSED GROUP 5 FILE LIST & PER-HUNK CLASSIFICATION

The proposed Group 5 candidate consists of 4 files:
1. `core/maps_places_service.py`
2. `core/intent/intent_recognizer.py`
3. `ultron_hud.html`
4. `tests/test_indian_city_disambiguation.py`

Below is the exhaustive, line-by-line classification of every changed hunk in each file:

---

### File 1: `core/maps_places_service.py` (4 Hunks Total)

| Hunk # | Lines (Approx) | Content Description | Classification | Notes |
| :---: | :---: | :--- | :---: | :--- |
| **Hunk 1** | 42–50 | Adds `INVALID_EXPLICIT_LOCATIONS` set (`"by"`, `"near by"`, `"nearby"`, `"me"`, `"here"`, etc.) | **Group 5 Intended** | Stops stopword leak from nearby queries. |
| **Hunk 2** | 70–76 | In `geocode_city_or_address`, short-circuits `if clean_query.lower() in INVALID_EXPLICIT_LOCATIONS: return None` | **Group 5 Intended** | Prevents geocoding calls for conversational phrases. |
| **Hunk 3** | 105–135 | Adds `&viewbox=68.1,35.5,97.4,6.5&bounded=0` to Nominatim URL; parses `addresstype`/`osm_type` for `is_country` | **Group 5 Intended** | Phase 6.3B Salem soft viewbox + country detection. |
| **Hunk 4** | 592–628 | In `search_places()`, handles stopwords, enforces country-level rejection prompt, and prevents silent GPS fallback | **Group 5 Intended** | Resolves Belarus root cause and provides city guidance. |

**File 1 Summary:** **100% Group 5 (4 of 4 hunks).** Zero foreign workstream changes.

---

### File 2: `core/intent/intent_recognizer.py` (6 Hunks Total)

| Hunk # | Lines (Approx) | Content Description | Classification | Notes |
| :---: | :---: | :--- | :---: | :--- |
| **Hunk 1** | 266–273 | In `is_weather`, expands `ignore_locs` to include `'by'`, `'near by'`, `'close by'`, `'around here'`, `'around us'` | **Group 5 Intended** | Proximity phrase protection in weather intent. |
| **Hunk 2** | 320–327 | In `is_news`, expands `ignore_locs` to include `'by'`, `'near by'`, `'close by'`, `'around here'`, `'around us'` | **Group 5 Intended** | Proximity phrase protection in news intent. |
| **Hunk 3** | 338–360 | Expands `near_phrases` and `is_near_me_trigger` to recognize `"near by"`, `"places near by"`, `"find cafe near by"`, etc. | **Group 5 Intended** | Normalizes two-word `"near by"` queries to maps. |
| **Hunk 4** | 380–440 | Extracts category with `"near by"`; blocks adverbials (`near by`, `close by`) from being captured as city names | **Group 5 Intended** | Resolves Belarus query parsing defect. |
| **Hunk 5** | 470–482 | Adds search triggers for comparisons, policies, and nationwide research (`compare...`, `hospital regulations`, `what are the best...`) | **Group 5 Intended** | Phase 4 surgical routing correction (preserves web search). |
| **Hunk 6** | 409 | Trailing whitespace on non-functional comment/array line | **Group 5 Intended** | Existing cosmetic artifact from Phase 2. |

**File 2 Summary:** **100% Group 5 (6 of 6 hunks).** Zero foreign workstream changes.

---

### File 3: `tests/test_indian_city_disambiguation.py` (Untracked New File)

- **Content:** 13 deterministic mocked unit tests.
- **Coverage:**
  - Case 1: `find hospital in Salem` $\rightarrow$ Salem, Tamil Nadu via soft viewbox.
  - Case 2: `find hospital in Salem, Tamil Nadu` $\rightarrow$ Explicit state preserved.
  - Case 3: `find hospital in Salem, India` $\rightarrow$ Explicit country preserved.
  - Case 4: `find hospital in Salem, Oregon, USA` $\rightarrow$ Explicit US preserved (not clamped).
  - Case 5: `find hospital in Chennai` $\rightarrow$ Domestic metro preserved.
  - Case 6: `find hospital in London` $\rightarrow$ Global fallback preserved.
  - Case 7: `find hospital near me` $\rightarrow$ Device GPS flow preserved without geocoding.
  - Case 8: `compare hospitals in India` $\rightarrow$ Generic web research preserved.
  - Cases 9–13: Empty responses, network timeouts, country rejection, URL parameter encoding, and stopword candidate rejection.

**File 3 Summary:** **100% Group 5.** Dedicated test suite for Group 5 capabilities.

---

### File 4: `ultron_hud.html` (13 Hunks Total)

| Hunk # | Lines (Approx) | Content Description | Classification | Target Workstream |
| :---: | :---: | :--- | :---: | :---: |
| **Hunk 1** | 7915–7970 | `renderNexusDevBypassIndicator` and `checkNexusAuth` dev bypass badge logic | **Pre-existing (Group 2)** | Auth / Dev Bypass |
| **Hunk 2** | 8345–8355 | In `isWebSearchIntent`: Proximity queries (`near by`, `nearby`) ALWAYS route to maps | **Group 5 Intended** | Maps Precedence |
| **Hunk 3** | 8356–8370 | In `isWebSearchIntent`: Explicit research, comparison, policy, and regulations take precedence | **Group 5 Intended** | Research Precedence |
| **Hunk 4** | 8380–8400 | In `isLocationDependentQuery`: Adds `'near by'`, `'close by'`, `'by'` stopwords | **Group 5 Intended** | Nearby Search |
| **Hunk 5** | 8410–8430 | In `isLocationDependentQuery`: Category matching for cafes, hospitals, restaurants | **Group 5 Intended** | Nearby Search |
| **Hunk 6** | 8440–8450 | In `isLocationDependentQuery`: Explicit city candidate stopword filtering | **Group 5 Intended** | Nearby Search |
| **Hunk 7** | 12270–12290 | In `executeUnifiedChatMessage`: `isNearbyQuery` definition and loader message text | **Group 5 Intended** | UI Feedback |
| **Hunk 8** | 12291–12300 | In `executeUnifiedChatMessage`: Loader status update text (`Finding nearby places...`) | **Group 5 Intended** | UI Feedback |
| **Hunk 9** | 12301–12310 | In `executeUnifiedChatMessage`: `isStrictLocationQuery` regex with `'near by'` | **Group 5 Intended** | GPS Lock Check |
| **Hunk 10** | 21260–21275 | Auth Modal: Return to dashboard button (`nexus-auth-return-btn`) | **Pre-existing (Group 2)** | Auth / Login UX |
| **Hunk 11** | 21285–21305 | Auth Modal: Display logic for return button under dev bypass | **Pre-existing (Group 2)** | Auth / Login UX |
| **Hunk 12** | 21325–21365 | `submitNexusAuth`: Clean up dev bypass state on manual login | **Pre-existing (Group 2)** | Auth / Login UX |
| **Hunk 13** | 21395–21405 | `DOMContentLoaded`: `document.readyState` check before checking auth | **Pre-existing (Group 2)** | Auth Lifecycle |

**File 4 Summary:**  
- **8 hunks (Hunks 2–9)** belong to **Group 5**.  
- **5 hunks (Hunk 1, Hunks 10–13)** belong to **Group 2**.

---

## 5. CONFIRMATION: CAN ALL FOUR FILES BE STAGED TOGETHER WHOLE?

$$\mathbf{CONFIRMATION:\ NO.\ THEY\ CANNOT\ BE\ STAGED\ TOGETHER\ AS\ WHOLE\ FILES.}$$

### Technical Explanation:
If an operator runs the naive whole-file staging command:
```bash
git add core/maps_places_service.py core/intent/intent_recognizer.py ultron_hud.html tests/test_indian_city_disambiguation.py
```
This command will stage **100% of `ultron_hud.html`**, which includes:
- The local development authentication bypass top-bar badge (`DEV ACCESS`).
- The login modal "RETURN TO DASHBOARD" button and `/login` route handlers.
- The `submitNexusAuth` dev bypass cleanup logic.

These 5 hunks belong strictly to **Commit Group 2 (`auth/security`)**. Staging them under Group 5 would contaminate the `maps/location` commit with authentication changes, violating commit boundary rules.

---

## 6. INSPECTION OF UNRELATED FILES: `server/server.py` AND `core/providers/manager.py`

A dedicated inspection of `server/server.py` and `core/providers/manager.py` was conducted to confirm that zero Group 5 changes are present in them:

1. **`server/server.py`:**
   - Lines 264–496, 901–999, 8985–9100: Local dev auth bypass, CSRF validation, and `/login` routing $\rightarrow$ **Belongs 100% to Group 2**.
   - Lines 2169–2267: Fast research endpoint `X-Search-Timeout` header forwarding $\rightarrow$ **Belongs 100% to Group 3**.
   - **Finding:** Contains **0 lines** related to maps, places, geocoding, or location. Remains completely outside Group 5.
2. **`core/providers/manager.py`:**
   - Lines 55–63: `search_web()` progress callback signature $\rightarrow$ **Belongs 100% to Group 3**.
   - Lines 107–152: Option 4A LLM fallback (Gemini primary, NVIDIA secondary) $\rightarrow$ **Belongs 100% to Group 4**.
   - Lines 205–217: `close()` cleanup method for provider sessions $\rightarrow$ **Belongs 100% to Groups 3 & 4**.
   - **Finding:** Contains **0 lines** related to maps, places, geocoding, or location. Remains completely outside Group 5.

---

## 7. PROTECTED DATASTORE INTEGRITY STATUS

Cryptographic SHA-256 verification of the core datastores:

| Datastore Path | Established Baseline SHA-256 Hash | Live Working-Tree SHA-256 Hash | Status |
| :--- | :--- | :--- | :---: |
| `data/auth/user_credentials.json` | `9CE5881E33FF39437ECEB20E64C6E81197E6BF94EC644585E470B74B758DC047` | `9CE5881E33FF39437ECEB20E64C6E81197E6BF94EC644585E470B74B758DC047` | **100% MATCH** |
| `data/nexus_memory.json` | `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` | `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` | **100% MATCH** |
| `data/nexus_shield.db` | `0842BA93F8E66FB4C95C52C04A1BAA12B24BF160933766966A058B9C79F251AB` | `0842BA93F8E66FB4C95C52C04A1BAA12B24BF160933766966A058B9C79F251AB` | **100% MATCH** |

---

## 8. WHITESPACE AUDIT RESULTS (`git diff --check`)

Command: `git diff --check core/maps_places_service.py core/intent/intent_recognizer.py ultron_hud.html`
- `core/maps_places_service.py`: **Clean (0 errors, 0 warnings)**.
- `ultron_hud.html`: **Clean (0 errors, 0 warnings)**.
- `tests/test_indian_city_disambiguation.py`: **Clean (0 trailing whitespace lines)**.
- `core/intent/intent_recognizer.py`:
  ```text
  core/intent/intent_recognizer.py:409: trailing whitespace.
  +                'me', 'here', 'my location', 'current location', 'us', 'my area', 
  ```
  *Assessment:* This single trailing whitespace line was introduced in Phase 2 as part of the `ignore_locs` array expansion. It was formally audited in Phase 6.1 and 6.3C. It is purely cosmetic and does not affect Python execution or syntax.

---

## 9. EXACT PROPOSED STAGING COMMANDS (DO NOT EXECUTE)

To stage Group 5 with zero cross-workstream contamination, three valid architectural paths exist:

### Path A: Hunk-Level Isolation (Recommended if Group 5 is Committed Immediately)
Stage the three pure files completely, and stage only Hunks 2–9 of `ultron_hud.html`:
```bash
# 1. Stage the 3 completely pure files
git add core/maps_places_service.py core/intent/intent_recognizer.py tests/test_indian_city_disambiguation.py

# 2. Interactively stage only Hunks 2-9 of ultron_hud.html (decline Hunks 1, 10-13)
git add -p ultron_hud.html
```

### Path B: Sequential Staging per Phase 6 Change-Control Plan (Cleanest Repository Flow)
Execute Commit Group 2 first. Once Group 2 commits `ultron_hud.html`'s auth hunks, Group 5 can stage `ultron_hud.html` cleanly:
```bash
# Step 1: Execute Group 2 (Auth/Security)
# (Commits server/server.py auth hunks, dev_bypass.py, and ultron_hud.html auth hunks)

# Step 2: Stage Group 5 (Maps/Location) whole-file with zero foreign hunks remaining:
git add core/maps_places_service.py core/intent/intent_recognizer.py ultron_hud.html tests/test_indian_city_disambiguation.py
git commit -m "fix(maps): resolve nearby search location defect, ambiguous Indian city geocoding, and intent precedence"
```

### Path C: Core Backend Staging Only (Excluding `ultron_hud.html`)
If `ultron_hud.html` is reserved entirely for a dedicated Frontend UI commit:
```bash
git add core/maps_places_service.py core/intent/intent_recognizer.py tests/test_indian_city_disambiguation.py
git commit -m "fix(maps): resolve nearby search location defect and Indian city geocoding"
```

---

## 10. DECISION SUMMARY & NEXT ACTION

| Question | Finding | Status |
| :--- | :--- | :---: |
| Is Branch & HEAD verified? | `rc1-readiness-assessment` at `2c588c5` | **YES** |
| Are datastores protected? | Hashes 100% invariant | **YES** |
| Are `maps_places_service.py` & `intent_recognizer.py` 100% Group 5? | All hunks belong to Group 5 | **YES** |
| Is `test_indian_city_disambiguation.py` 100% Group 5? | All 13 tests belong to Group 5 | **YES** |
| Can all 4 files be staged together as whole files? | **NO** (`ultron_hud.html` contains 5 Group 2 hunks) | **BLOCKED** |
| Can Group 5 be staged via Hunk-Patch (Path A) or Sequentially (Path B)? | Exact hunk boundaries verified | **READY** |

**VERDICT: B — HOLD**  
*Staging is held strictly read-only awaiting project-owner selection between Path A (Hunk-Patch Staging), Path B (Sequential Execution after Group 2), or Path C (Core Backend Only).*

**Awaiting Project Owner Instructions.**
