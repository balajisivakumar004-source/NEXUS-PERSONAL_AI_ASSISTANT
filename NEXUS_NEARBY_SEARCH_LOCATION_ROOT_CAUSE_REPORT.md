# NEXUS — NEARBY SEARCH LOCATION ROOT CAUSE INVESTIGATION REPORT
**Execution Mode:** STRICT READ-ONLY ARCHITECTURAL & RUNTIME AUDIT  
**Date:** November 17, 2026  
**Investigator:** Antigravity AI Engine  
**Final Status:** A — ROOT CAUSE CONFIRMED

---

## 1. Executive Summary

A comprehensive read-only investigation was conducted into the reported anomaly where NEXUS returns Belarus (`Беларусь`) for nearby search queries such as:
- `find cafe near by` -> `"No nearby cafes were found within 25 km in Беларусь."`
- `find hospital near by` -> `"No nearby hospitals were found within 25 km in Беларусь."`

### Key Findings
1. **The defect is 100% reproducible and definitively isolated.**
2. **Root Cause:** In `core/intent/intent_recognizer.py` (lines 400–422), explicit location extraction uses the regular expression:
   ```python
   near_match = re.search(r'\bnear\s+([a-zA-Z\s]+?)(?:\s+(?:city|area|town))?$', norm_message.strip(), re.I)
   ```
   When the user types `near by` with a space (as opposed to compound `nearby`), `\bnear\s+` matches `"near "` and captures the word `"by"` as the location candidate.
3. **Incomplete Exclusion Set:** The set `ignore_locs` in `core/intent/intent_recognizer.py` contains:
   ```python
   ignore_locs = {'me', 'here', 'my location', 'current location', 'us', 'my area', 'town', 'neighborhood', 'my place', 'my city', 'nearby', 'near me'}
   ```
   The word `'by'` is absent. Because `len("by") == 2 > 1`, `'by'` is accepted as a valid explicit location name (`location_name = "by"`).
4. **Nominatim ISO Country Code Resolution:** In `core/maps_places_service.py` (lines 577–584), an explicit `location_name` unconditionally overrides the user's browser GPS coordinates and is dispatched to Nominatim OpenStreetMap:
   ```
   https://nominatim.openstreetmap.org/search?q=by&format=json&limit=1&addressdetails=1
   ```
   In OpenStreetMap Nominatim, `"by"` is the **ISO 3166-1 alpha-2 country code for Belarus**. Nominatim returns `lat: 53.4250605, lon: 27.6971358`, `display_name: "Беларусь"`, and `addresstype: "country"`.
5. **Radius Place Search in Belarus:** `maps_places_service.py` sets `resolved_city = "Беларусь"`, `is_explicit_city = True`, and executes a place search within 1–25 km around the geographic center of Belarus. Finding zero cafes/hospitals in rural Belarus, line 714 appends `loc_label = f" in {resolved_city}"`, producing the exact observed response:
   `"No nearby cafes were found within 25 km in Беларусь."`
6. **Frontend Secondary Factor:** In `ultron_hud.html` (lines 12134 & 12281), `isLocationDependentQuery` matches `"nearby"` and `"near me"`, but omits the space-separated phrase `"near by"`. Consequently, the frontend does not trigger browser GPS prompt/acquisition for `"near by"` and passes `latitude: null, longitude: null`, although even if GPS coordinates had been passed, the backend's explicit location override would have replaced them with Belarus coordinates regardless.
7. **No IP Geolocation / Stale DB Corruption:** NEXUS contains no IP-based geolocation mechanism. No stored user preferences or conversation databases were corrupt or set to Belarus.

---

## 2. Git Branch and HEAD Verification

- **Repository:** `C:\Users\balaj\Downloads\NEXUS_project`
- **Active Branch:** `rc1-readiness-assessment`
- **HEAD Commit:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7`
- **Status:** Clean execution. No application code, frontend templates, `.env` variables, database files, or git state was altered during this audit.

---

## 3. Exact Reproduction Evidence

### A. Live HTTP API Request (`POST /api/chat`)
A live end-to-end request was sent to the running NEXUS server on `http://127.0.0.1:3000/api/chat` with:
```json
{
  "message": "find hospital near by",
  "query": "find hospital near by",
  "conversationId": "test-location-audit-1",
  "requestId": "req-audit-hospital-1"
}
```
**Server Response:**
```json
{
  "action": {
    "intent": "maps_places",
    "needs_location_permission": false,
    "places": [],
    "target": "search_places"
  },
  "reply": "No nearby hospitals were found within 25 km in Беларусь.",
  "status": "success"
}
```

### B. Direct `maps_places_service.search_places` Execution with Valid Device Coordinates
When `search_places` is called with valid user coordinates (`lat=12.4995, lon=79.6032`, Tamil Nadu, India) and `location_name="by"`:
```python
maps_places_service.search_places(
    query="cafe",
    category="cafe",
    location_name="by",
    latitude=12.4995,
    longitude=79.6032,
    location_source="browser-geolocation"
)
```
**Execution Output:**
```
[MAP SEARCH]
intent=cafe_near_me
latitude=53.4250605
longitude=27.6971358
[NEXUS SEARCH]
Category: cafe
Radius: 25 km
Valid results: 0
----------------------------------------
CURRENT LATITUDE: 53.4250605
CURRENT LONGITUDE: 27.6971358
SEARCH RADII ATTEMPTED: 1 km, 3 km, 5 km, 10 km, 25 km
SEARCH QUERIES: tea stall, coffee shop, cafe
RAW RESULT COUNT: 10
VALID RESULT COUNT: 0
REJECTED RESULT COUNT: 50
REJECTION REASONS: RAJU TEA STALL (5319.5km away > 1.1km limit); SHARON TEA STALL - INDIRANAGR (6266.0km away > 1.1km limit)...
----------------------------------------
Result success: True
Result reply: No nearby cafes were found within 25 km in Беларусь.
Result location: {'latitude': 53.4250605, 'longitude': 27.6971358}
```
*Note: Real Indian places returned by Serper were rejected because they are > 5,300 km away from the center of Belarus!*

---

## 4. Browser Geolocation Findings (Investigation A)

### Existing Frontend Architecture (`ultron_hud.html`)
1. **Geolocation Provider:**
   `NexusLocation.getCurrentLocation()` (lines 10980–11065) uses standard W3C `navigator.geolocation.getCurrentPosition`:
   ```javascript
   navigator.geolocation.getCurrentPosition(
       pos => resolve({
           latitude: pos.coords.latitude,
           longitude: pos.coords.longitude,
           source: 'browser-geolocation',
           timestamp: Date.now()
       }),
       err => reject(err),
       { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 }
   );
   ```
2. **Permission & Timeout Handling:**
   - If permission is denied or times out, errors are logged to console.
   - When GPS fails, it falls back to cached location (`localStorage.getItem('nexus_current_location')`) and `/api/location/current`.
   - If no location exists and the query is recognized as a strict location query (`"near me"`, `"nearby"`), lines 12281–12303 intercept the query on the frontend and cleanly return:
     `"Location access is unavailable. Please enable location or choose a location."`
3. **The Gap in Frontend Query Detection:**
   In `isLocationDependentQuery(query)` (lines 12102–12158):
   ```javascript
   const locationPhrases = [
       "near me", "nearby", "around me", "around here", "close to me", "close by",
       "places near me", "restaurants near me", "coffee shops near me", "hotels near me",
       ...
   ];
   ```
   The phrase `"near by"` (with a space) is **missing**.
   - `"find cafe nearby"` -> `isLocationDependentQuery` = `true` -> acquires browser GPS -> sends `latitude: 12.4995, longitude: 79.6032`.
   - `"find cafe near by"` -> `isLocationDependentQuery` = `false` -> does not trigger GPS -> sends `latitude: null, longitude: null`.
4. **Does Failed Geolocation Produce Belarus?**
   **No.** If geolocation fails on `"find cafe near me"`, NEXUS asks the user for location access. Belarus is solely triggered by the grammatical parsing of the token `"by"`.

---

## 5. Frontend-to-Backend Location Transfer (Investigation B)

| Stage | `"find cafe near me"` | `"find cafe near by"` |
|---|---|---|
| **Frontend `isLocationDependentQuery`** | `true` | `false` (omitted from phrase table) |
| **Frontend GPS Trigger** | `navigator.geolocation.getCurrentPosition` called | Skipped |
| **Payload `latitude` / `longitude`** | `12.4995`, `79.6032` | `null`, `null` |
| **Payload `location_source`** | `"browser_gps"` | `"none"` |
| **Backend `process_chat` fallback** | Uses incoming payload | Falls back to `location_service.get_current_location()` |
| **Intent Recognizer Category** | `"cafe"` | `"cafe"` |
| **Intent Recognizer `location_name`** | `None` (`"me"` in `ignore_locs`) | `"by"` (`"by"` NOT in `ignore_locs`) |
| **Target Route** | `maps_places` -> `search_places` | `maps_places` -> `search_places` |
| **Final Resolution Location** | Real coordinates (`12.4995, 79.6032`) | Overridden to Belarus (`53.4251, 27.6971`) |

---

## 6. Backend Location Resolver & Belarus Country Resolution (Investigations C & D)

### Exact Execution Sequence
1. In `core/intent/intent_recognizer.py`, line 417:
   ```python
   near_match = re.search(r'\bnear\s+([a-zA-Z\s]+?)(?:\s+(?:city|area|town))?$', norm_message.strip(), re.I)
   if near_match:
       extracted = near_match.group(1).strip()
       if extracted.lower() not in ignore_locs and len(extracted) > 1:
           loc_name = extracted
   ```
   When `norm_message` is `"find cafe near by"`, the regex splits:
   - Prefix: `near `
   - Captured Group 1: `"by"`
2. Check `ignore_locs`:
   ```python
   ignore_locs = {'me', 'here', 'my location', 'current location', 'us', 'my area', 'town', 'neighborhood', 'my place', 'my city', 'nearby', 'near me'}
   ```
   `"by"` is NOT in `ignore_locs`.
   `len("by")` is 2, which satisfies `len(extracted) > 1`.
   Therefore, `loc_name` is assigned `"by"`.
3. In `core/maps_places_service.py`, lines 577–585:
   ```python
   if location_name and location_name.strip():
       is_explicit_city = True
       geo = self.geocode_city_or_address(location_name)
       if geo:
           center_lat = geo['lat']
           center_lon = geo['lon']
           resolved_city = geo['display_name'].split(',')[0].strip()
           resolved_state = location_name
   ```
4. In `core/maps_places_service.py`, `geocode_city_or_address("by")`:
   Nominatim is queried:
   `https://nominatim.openstreetmap.org/search?q=by&format=json&limit=1&addressdetails=1`
   Nominatim JSON response:
   ```json
   {
     "place_id": 174837185,
     "osm_type": "relation",
     "lat": "53.4250605",
     "lon": "27.6971358",
     "class": "boundary",
     "type": "administrative",
     "addresstype": "country",
     "name": "Беларусь",
     "display_name": "Беларусь",
     "address": {
       "country": "Беларусь",
       "country_code": "by"
     }
   }
   ```
5. `search_places` sets:
   - `center_lat = 53.4250605`
   - `center_lon = 27.6971358`
   - `resolved_city = "Беларусь"`
   - `is_explicit_city = True`
6. Places search runs Serper Places with query `"tea stall, coffee shop, cafe"` centered at `(53.425, 27.697)`.
7. Distance filtering filters out results beyond 25 km. Valid place count = 0.
8. Lines 714–725 format the response:
   ```python
   loc_label = f" in {resolved_city}" if is_explicit_city else ""
   return {
       ...
       "reply": f"No nearby {category_plural} were found within 25 km{loc_label}."
   }
   ```
   Evaluating to:
   `"No nearby cafes were found within 25 km in Беларусь."`

---

## 7. Reproduction Matrix with Actual Results (Investigation F)

| Scenario / Test Query | Input Coordinates | Expected Behavior | Actual Observed Result | Pass / Fail |
|---|---|---|---|---|
| **Find cafe near me** | `12.4995, 79.6032` (Tamil Nadu) | Search around device coords | 📍 **Cafes Near You** (Found 5 within 1 km: Sri Gokulam Bakery & Sweets, etc.) | **PASS** |
| **Find hospital near me** | `12.4995, 79.6032` (Tamil Nadu) | Search around device coords | 📍 **Hospitals Near You** (Found 10 within 1 km: KB HOSPITAL, etc.) | **PASS** |
| **Find supermarket near me** | `12.4995, 79.6032` (Tamil Nadu) | Search around device coords | 📍 **Supermarkets Near You** (Found 9 within 1 km: Saravana Super Market, etc.) | **PASS** |
| **Find cafe in Chennai** | None (explicit city) | Geocode Chennai, search | 📍 **Cafes in Chennai** (Found 4 within 3 km: Maqhaa Tea Studio, etc.) | **PASS** |
| **Find cafe close by** | `12.4995, 79.6032` | Search around device coords | `loc_name=None`, searches local coordinates | **PASS** |
| **Find cafe around here** | `12.4995, 79.6032` | Search around device coords | `loc_name=None`, searches local coordinates | **PASS** |
| **Missing coordinates & no city** | `None, None` | Ask user for permission | `"NEXUS needs your current location permission to find places near you."` | **PASS** |
| **Invalid coordinates** | `"invalid", "bad"` | Reject / prompt for location | Rejects coordinates via `ValueError` catch | **PASS** |
| **Find cafe near by** (Spaced query) | `12.4995, 79.6032` | Search around device coords | `"No nearby cafes were found within 25 km in Беларусь."` | **DEFECT REPRODUCED** |
| **Find hospital near by** (Spaced query) | `12.4995, 79.6032` | Search around device coords | `"No nearby hospitals were found within 25 km in Беларусь."` | **DEFECT REPRODUCED** |

---

## 8. Exact Affected Files, Functions, and Line Numbers

### 1. `core/intent/intent_recognizer.py`
- **Function:** `IntentRecognizer.recognize(self, message, history, workspace)`
- **Lines 401–422:**
  - Line 401: `ignore_locs` lacks `'by'`, `'near by'`, `'close by'`.
  - Line 417: `re.search(r'\bnear\s+([a-zA-Z\s]+?)(?:\s+(?:city|area|town))?$', ...)` captures `"by"` as a location.
  - Line 420: `len(extracted) > 1` allows 2-letter tokens like `"by"` through to geocoding.
- **Lines 320–326 & 269–270:** Similar `ignore_locs` patterns in news and weather intents.

### 2. `core/maps_places_service.py`
- **Function:** `MapsPlacesService.search_places(...)`
- **Lines 577–591:**
  - Unconditionally treats any non-empty `location_name` as an explicit city without validating whether it is a stopword, country, or 2-letter ISO code.
  - Overwrites valid user coordinates (`center_lat`, `center_lon`) with geocoded coordinates even when the geocoder returns a whole country (`addresstype == "country"`).
- **Function:** `MapsPlacesService.geocode_city_or_address(self, query)`
- **Lines 67–119:**
  - Passes raw 2-character strings to Nominatim without minimum length or ISO country code guards.
  - Accepts country-level matches as valid city locations.

### 3. `ultron_hud.html`
- **Function:** `isLocationDependentQuery(query)`
- **Lines 12132–12158:**
  - `locationPhrases` contains `"nearby"` but lacks `"near by"`.
- **Function:** `executeUnifiedChatMessage`
- **Line 12281:**
  - Regular expression `/\b(near me|nearby|around me|around here|closest|nearest|here|my location)\b/i` does not include `near by`.

---

## 9. Confirmed Root Cause vs. Disproved Hypotheses

| Hypothesis | Investigated Finding | Status |
|---|---|---|
| **IP Geolocation returning Belarus** | Codebase contains zero IP geolocation providers. Network IP is not used. | **DISPROVED** |
| **Corrupt stored database / cache** | `data/location_state.json` contains valid coordinates in Tamil Nadu, India. | **DISPROVED** |
| **Locale / Translation bug in UI** | UI does not translate English "nearby" to Russian/Belarusian. | **DISPROVED** |
| **Browser Geolocation Failure fallback** | Geolocation failure returns explicit permission prompt, not Belarus. | **DISPROVED** |
| **Regex capture of "by" from "near by"** | `near_match` captures `"by"`, which is geocoded as ISO code for Belarus by Nominatim. | **CONFIRMED 100%** |

---

## 10. Recommended Minimal Correction (For Future Phase)

When authorized for implementation, the following minimal, surgical corrections should be applied:

1. **In `core/intent/intent_recognizer.py`:**
   - Add `'by'`, `'near by'`, `'close by'` to `ignore_locs`.
   - Update `near_match` regex or normalize `"near by"` to `"nearby"` prior to location extraction.
   - Guard against 2-letter tokens being recognized as explicit locations (`len(extracted) > 2` or check against ISO country codes).
2. **In `core/maps_places_service.py`:**
   - In `geocode_city_or_address`, ignore 2-letter stopword tokens or ensure country-level geocodes (`addresstype == 'country'`) are rejected when searching for local places.
   - If device coordinates are already present, do not override them with an invalid geocode result.
3. **In `ultron_hud.html`:**
   - Add `"near by"` to `locationPhrases` and `isStrictLocationQuery` in `ultron_hud.html` so that browser GPS is triggered equally for `"near by"` and `"nearby"`.

---

## 11. Regression Risks & Verification Safeguards

- **Protected Features:** Standard place searches (`"find cafe near me"`, `"find hospital in Chennai"`, `"supermarkets near me"`) must remain functional and continue utilizing Serper/OSM place matching.
- **CSRF & Live-Search Configuration:** The recent fixes (`ENABLE_COMMERCIAL_SEARCH=true` in `.env` and CSRF initialization in `ultron_hud.html`) are completely independent and remain intact.
- **Zero Modifications Confirmed:** No source files, databases, or environment files were touched during this Phase 1 audit.

---

## 12. Final Decision

**A — ROOT CAUSE CONFIRMED**

The exact defect has been identified, reproduced in both runtime isolation and through the live HTTP API, and traced to the exact source lines in `core/intent/intent_recognizer.py`, `core/maps_places_service.py`, and `ultron_hud.html`.

Execution has halted in strict accordance with the Stop Condition. No code changes have been made. Awaiting explicit project owner review and instruction.
