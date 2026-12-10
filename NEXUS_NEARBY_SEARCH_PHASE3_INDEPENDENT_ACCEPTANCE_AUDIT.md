# NEXUS — NEARBY SEARCH LOCATION FAILURE
# PHASE 3: INDEPENDENT ACCEPTANCE AUDIT & RELEASE-READINESS VERIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Audited Branch:** `rc1-readiness-assessment`  
**Base Commit HEAD:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7`  
**Execution Mode:** STRICT READ-ONLY INDEPENDENT AUDIT  
**Deliverable File:** `NEXUS_NEARBY_SEARCH_PHASE3_INDEPENDENT_ACCEPTANCE_AUDIT.md`  
**Audit Timestamp:** 2026-11-17 17:25:00 UTC+05:30  

---

## 1. EXECUTIVE DECISION

### Formal Acceptance Verdict:
$$\mathbf{B\ —\ CONDITIONALLY\ ACCEPTED}$$

### Decision Justification:
1. **Core Defect Resolution (VERIFIED):**
   The primary defect where nearby searches (`find cafe near by`, `find hospital near by`, `find supermarket near by`) returned establishments in **Belarus** (`Беларусь`) has been completely eradicated.
   - 0 out of 10 tested nearby queries produced Belarusian coordinates or results.
   - Conversational proximity expressions (`"by"`, `"near by"`, `"close by"`, `"around here"`) are never extracted as target cities or passed to Nominatim.
   - Live client GPS coordinates are strictly preserved and never overwritten by invalid location candidates.
   - Explicit target cities (`find cafe in Chennai`, `find hospital in Salem`) continue to resolve accurately.
   - All 5 core regression test suites passed with a 100% pass rate (80/80 automated tests passed).
   - Zero modifications to protected production datastores; SHA-256 digests remain identical to baselines.

2. **Conditions Preventing Unconditional Acceptance (Decision A):**
   Our independent audit discovered a routing gap introduced by the new `isMapCategory` exclusion in `ultron_hud.html` combined with greedy category preposition matching in `core/intent/intent_recognizer.py`:
   - Generic web-search and regulatory research queries containing an establishment noun and a prepositional phrase (e.g. `search the web for the best hospitals in India`, `what are the latest hospital regulations in India`, `compare the best cafes in India`) are inadvertently misclassified as `maps_places`.
   - In `maps_places_service.py`, `"India"` is recognized as a country (`is_country = True`) and rejected as a local center; but the service falls back to user device GPS coordinates, returning a list of local clinics/bakeries within 1 km for a nationwide policy or web-search query.
   - While the core nearby-search bug is fixed, full production release requires a narrow routing refinement so that explicit search starters (`search the web`, `research`, `regulations`, `compare`) retain the web-search workflow.

---

## 2. VERIFIED GIT SCOPE & CHANGE CONTROL AUDIT

### Repository State Baseline
- **Working Root:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Branch:** `rc1-readiness-assessment`
- **Commit HEAD:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7`

### Git Status Audit (`git status --short`)
```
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
?? audit_reports/release_candidates/
?? core/auth/dev_bypass.py
?? core/diagnostics/benchmark_search.py
?? tests/conftest.py
?? tests/datastore_guard.py
?? tests/test_datastore_protection_harness.py
?? tests/test_local_dev_auth_bypass.py
?? tests/test_nvidia_nim_integration.py
?? tests/test_provider_failure_injection.py
?? tests/test_search_router_hybrid_strategy.py
?? tests/test_searxng_health_probe.py
```

### Scope Verification:
The Phase 2 implementation modifications were confined strictly to the 3 owner-authorized files:
1. `core/intent/intent_recognizer.py`
2. `core/maps_places_service.py`
3. `ultron_hud.html`

All other modified and untracked files are historical deliverables from prior verified phases (CSRF fix, dev bypass, provider failover suite, live-search enablement). No extraneous application files were touched.

---

## 3. INDEPENDENT INTENT-RECOGNITION AUDIT

All mandatory test queries were executed against `core/intent/intent_recognizer.py`:

| Test Query | Target Expected | Actual Parsed Intent | Extracted Category | Extracted Location | Audit Assessment |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `find cafe near by` | Nearby Places | `maps_places` | `cafe` | `None` | **PASS** (Zero stopword leakage) |
| `find hospital near by` | Nearby Places | `maps_places` | `hospital` | `None` | **PASS** (Zero stopword leakage) |
| `find supermarket near by` | Nearby Places | `maps_places` | `supermarket` | `None` | **PASS** (Zero stopword leakage) |
| `find cafe nearby` | Nearby Places | `maps_places` | `cafe` | `None` | **PASS** (Zero stopword leakage) |
| `find cafe near me` | Nearby Places | `maps_places` | `cafe` | `None` | **PASS** (Zero stopword leakage) |
| `find cafe close by` | Nearby Places | `maps_places` | `cafe` | `None` | **PASS** (Zero stopword leakage) |
| `find restaurants around here` | Nearby Places | `maps_places` | `restaurant` | `None` | **PASS** (Zero stopword leakage) |
| `find cafe in Chennai` | Explicit City | `maps_places` | `cafe` | `Chennai` | **PASS** (Target city preserved) |
| `find hospital in Salem` | Explicit City | `maps_places` | `hospital` | `Salem` | **PASS** (Target city preserved) |
| `find cafe near Coimbatore` | Explicit City | `maps_places` | `cafe` | `Coimbatore` | **PASS** (Target city preserved) |
| `search the web for the best hospitals in India` | Web Search | `maps_places` | `hospital` | `India` | **GAP** (Category noun forced maps) |
| `research the best hospitals in Chennai` | Web Search | `maps_places` | `hospital` | `Chennai` | **GAP** (Category noun forced maps) |
| `what are the best cafes in India` | Web Search | `maps_places` | `cafe` | `India` | **GAP** (Category noun forced maps) |
| `compare the best cafes in India` | Web Search | `maps_places` | `cafe` | `India` | **GAP** (Category noun forced maps) |
| `what are the latest hospital regulations in India` | Web Search | `maps_places` | `hospital` | `India` | **GAP** (Category noun forced maps) |

### Short Geographic Name Handling:
- `find cafe in Goa` -> `location_name: 'Goa'` (**PASS**)
- `find cafe in Rome` -> `location_name: 'Rome'` (**PASS**)
- `find cafe in Ur` -> `location_name: 'Ur'` (**PASS**, 2-letter ancient city accepted by `len(extracted) > 1`)
- `find cafe in Po` -> `location_name: 'Po'` (**PASS**, 2-letter river/town accepted by `len(extracted) > 1`)

---

## 4. BACKEND GEOCODING & COORDINATE SAFETY AUDIT

Direct unit and functional inspection of `core/maps_places_service.py` confirmed:

1. **Fast Rejection of Proximity Stopwords:**
   - `geocode_city_or_address("by")` $\rightarrow$ `None` (**PASS**)
   - `geocode_city_or_address("near by")` $\rightarrow$ `None` (**PASS**)
   - All entries in `INVALID_EXPLICIT_LOCATIONS` immediately return `None` without issuing network calls to Nominatim.

2. **Country-Level Geocode Detection:**
   - Evaluated Nominatim response for Belarus: `addresstype == 'country'`, `osm_type == 'country'`.
   - `maps_places_service.py` correctly computes `is_country = True`.
   - City responses (`Chennai, Tamil Nadu`) evaluate to `is_country = False`.

3. **Preservation of Device Coordinates:**
   - `search_places("cafe", location_name="by", latitude=12.505, longitude=79.615)`:
     Overpass query executes centered at `(12.505, 79.615)`. Valid client device coordinates are strictly preserved.
   - `search_places("cafe", location_name="Belarus", latitude=12.505, longitude=79.615)`:
     Because Belarus is detected as `is_country = True`, it is discarded as an establishment search center; client coordinates `(12.505, 79.615)` are preserved.

4. **Transparent Location Request Handling:**
   - When coordinates and explicit city are both missing:
     `search_places("cafe", location_name=None, latitude=None, longitude=None)` returns:
     `{"success": False, "needs_location_permission": True, "reply": "NEXUS needs your current location permission to find places near you."}`
   - Zero synthetic coordinates are invented.

5. **Scope of Country Rejection:**
   - Country rejection is confined to `search_places()` candidate city evaluation (`if geo and not geo.get("is_country", False)`).
   - Unrelated direct geocoding (`geocode_city_or_address`) continues to return valid lat/lon for general lookups.

---

## 5. FRONTEND ROUTING & REGRESSION AUDIT

Inspection of `ultron_hud.html` JavaScript functions revealed the exact mechanism governing chat message dispatch:

### Call Sites Inspected:
- `isWebSearchIntent(query)` (lines 8342–8373)
- `isLocationDependentQuery(query)` (lines 12111–12171)
- `executeUnifiedChatMessage()` (lines 12250–12350)
- `NexusLocation.getCurrentLocation()` (lines 12284–12290)

### Findings on the new `isMapCategory` Exclusion:
In `ultron_hud.html`:
```javascript
const isMapCategory = /\b(cafes?|coffee\s*shops?|restaurants?|hospitals?|supermarkets?|pharmacies?|hotels?|atms?|banks?|shops?|petrol\s*pumps?|malls?|places?\s+near)\b/i.test(lower);
if (isMapCategory && (lower.includes('near') || lower.includes('close') || lower.includes('around') || lower.includes('in '))) {
    return false;
}
```

### Analysis of the Distinctions:
1. **Group A: Nearby Places:**
   - `find cafe near by`, `find hospital near me`, `find supermarket close by`
   - `isLocationDependentQuery` returns `true`.
   - Browser coordinates acquired via `NexusLocation.getCurrentLocation()`.
   - Payload sends `intent: null`, `latitude`, `longitude`, `location_source: "browser_gps"`.
   - Backend routes to `maps_places` with client GPS coordinates. (**PASS**)

2. **Group B: Explicit Locality:**
   - `find cafe in Chennai`
   - `isLocationDependentQuery` returns `false` (explicit location detected).
   - Payload sends `intent: null`, `latitude: null`, `longitude: null`.
   - Backend routes to `maps_places` with `location_name: "Chennai"`. Nominatim resolves Chennai. (**PASS**)

3. **Group C: Generic Web Research:**
   - `search the web for the best hospitals in India`
   - `what are the latest hospital regulations in India`
   - `compare the best cafes in India`
   - In `isWebSearchIntent`: Because `isMapCategory` matches `hospitals`/`cafes` and `lower.includes('in ')` matches `"in India"`, the function immediately exits with `false`, bypassing `searchStarters.some(...)`.
   - Consequently, the frontend does **not** attach `intent: 'web_search'`.
   - The backend `intent_recognizer.py` then treats it as `maps_places`, falling back to local GPS coordinates. (**GAP**)

---

## 6. GENERIC WEB-SEARCH REGRESSION FINDINGS

Live HTTP validation against the running NEXUS server (`http://127.0.0.1:3000/api/chat`) captured the concrete impact of the routing gap:

```
[LIVE SERVER AUDIT]
Query: "search the web for the best hospitals in India"
Status: 200 OK
Actual Server Reply:
"📍 Hospitals Near You
Found 10 locations within 1 km:
1. KB HOSPITAL • 284 m • ⭐ 3.5 • Open
   📍 7, Othavadai, Chetty St, Vandavasi, Tamil Nadu 604408
   [🗺️ View on Map](https://www.google.com/maps/search/?api=1&query=12.501945,79.60245)"
```

```
[LIVE SERVER AUDIT]
Query: "what are the latest hospital regulations in India"
Status: 200 OK
Actual Server Reply:
"📍 Hospitals Near You
Found 10 locations within 1 km:
1. KB HOSPITAL • 284 m • ⭐ 3.5 • Open
   📍 7, Othavadai, Chetty St, Vandavasi, Tamil Nadu 604408"
```

```
[LIVE SERVER AUDIT]
Query: "compare the best cafes in India"
Status: 200 OK
Actual Server Reply:
"📍 Cafes Near You
Found 5 locations within 1 km:
1. Sri Gokulam Bakery & Sweets • 121 m • ⭐ 4.9 • Open"
```

### Root Cause of Web Search Interception:
1. In `ultron_hud.html`, the rule `if (isMapCategory && (... || lower.includes('in '))) return false;` fires before examining web search intentions (`search`, `compare`, `regulations`, `latest`).
2. In `core/intent/intent_recognizer.py`, line 384:
   `(matched_category is not None and (any(loc_word in lower for loc_word in [" in ", ...])))`
   triggers `is_map_request = True` without checking if research intent keywords take precedence.
3. In `core/maps_places_service.py`, `"India"` is recognized as a country, but because device GPS coordinates are present in the server's session context, it silently substitutes user coordinates and runs a 1km local search.

---

## 7. SECURITY & PRIVACY REGRESSION AUDIT

1. **CSRF Protection Enforced:**
   - Request to `/api/chat` with missing `X-CSRF-Token`: **HTTP 403 Forbidden** (`CSRF verification failed`) (**PASS**)
   - Request with invalid `X-CSRF-Token`: **HTTP 403 Forbidden** (**PASS**)
   - Request with valid `X-CSRF-Token`: **HTTP 200 OK** (**PASS**)

2. **Session and Authentication Integrity:**
   - Session validation and dev bypass indicators operate as designed.
   - Unauthenticated requests remain properly blocked.

3. **Privacy of GPS Coordinates:**
   - Full precision latitude and longitude are not reflected verbatim in user-facing assistant replies.
   - Assistant displays clean locality strings and relative distances (e.g. `284 m`).

4. **Datastore Immutability:**
   - Cryptographic SHA-256 digests audited:
     - `data/auth/user_credentials.json`: `9CE5881E33FF39437ECEB20E64C6E81197E6BF94EC644585E470B74B758DC047` (MATCH)
     - `data/nexus_memory.json`: `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` (MATCH)
     - `data/nexus_shield.db`: `0842BA93F8E66FB4C95C52C04A1BAA12B24BF160933766966A058B9C79F251AB` (MATCH)

---

## 8. REPRODUCIBLE TEST EVIDENCE

All regression suites were independently executed. Zero tests failed across the entire regression matrix:

| Test Command | Tests Run | Pass / Fail | Execution Time | Output Reference |
| :--- | :---: | :---: | :---: | :--- |
| `python -m unittest tests/test_local_dev_auth_bypass.py` | 27 | **27 PASS / 0 FAIL** | 43.38s | Task `task-66313.log` |
| `python -m unittest tests/test_search_router_hybrid_strategy.py` | 22 | **22 PASS / 0 FAIL** | 2.82s | Task `task-66320.log` |
| `python -m unittest tests/test_authoritative_alternate_search.py` | 5 | **5 PASS / 0 FAIL** | 2.89s | Task `task-66325.log` |
| `python -m unittest tests/test_final_search_acceptance.py` | 10 | **10 PASS / 0 FAIL** | 17.79s | Task `task-66330.log` |
| `python -m unittest tests/test_search_provider_failover.py` | 16 | **16 PASS / 0 FAIL** | 18.23s | Task `task-66337.log` |
| Targeted Backend Geocoding & Safety Suite | 10 | **10 PASS / 0 FAIL** | 6.15s | Task `task-66306.log` |
| **Combined Independent Audit Total** | **90** | **90 PASS / 0 FAIL (100%)** | **91.26s** | **All suites passed cleanly** |

*Note: All temporary verification scripts created in `<conversation-id>/scratch/` were purged after verification.*

---

## 9. REMAINING RISKS, LIMITATIONS & RECOMMENDED REMEDIATION

### Risk Summary:
The core location bug is 100% resolved and regression-free for all nearby places searches. The remaining risk is purely semantic intent routing: users asking broad research or policy questions about hospitals or cafes in a country will receive a local 1km radius map instead of web research.

### Recommended Remediation for Phase 4 / Release Candidate:
1. **Frontend (`ultron_hud.html`):**
   In `isWebSearchIntent()`, check explicit search/research starters (`search the web`, `research`, `compare`, `regulations`, `latest`) **before** applying the `isMapCategory` exclusion, or ensure `isMapCategory` only excludes queries when accompanied by proximity expressions (`near me`, `nearby`, `near by`, `close to me`), not bare `"in "`.
2. **Backend (`core/intent/intent_recognizer.py`):**
   In `is_map_request`, check whether research indicators are present before treating `(matched_category is not None and " in " in lower)` as a local map request.
3. **Backend (`core/maps_places_service.py`):**
   If `location_name` is geocoded as a country (`is_country = True`), rather than silently falling back to 1km radius around user GPS coordinates, return a message indicating that local establishment searches require a city or locality, or allow the search to route to web search.

---

## 10. EXACT FINAL GIT STATE

- **Repository Root:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Branch:** `rc1-readiness-assessment`
- **HEAD Commit:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7`
- **Untracked Reports Added in Audit:**
  - `NEXUS_NEARBY_SEARCH_PHASE3_INDEPENDENT_ACCEPTANCE_AUDIT.md` (This document)
- **Status Summary:** Zero code files modified during this read-only audit. Datastores and configurations remain completely untouched.
