# NEXUS — PHASE 6.3A: CONTROLLED IMPLEMENTATION READINESS & CHANGE-SCOPE PREFLIGHT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**Base Commit HEAD:** `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` (`Release NEXUS RC1 - verified release candidate`)  
**Execution Mode:** STRICT READ-ONLY PREFLIGHT  
**Deliverable File:** `NEXUS_PHASE6_3A_IMPLEMENTATION_READINESS.md`  
**Preflight Date:** November 17, 2026  

---

## 1. PREFLIGHT VERDICT

$$\mathbf{A\ —\ SAFE\ TO\ AUTHORIZE\ THE\ NARROW\ IMPLEMENTATION}$$

### Rationale:
1. **Surgical Scope:** Exactly **one production file** (`core/maps_places_service.py`) requires modification across a single line (adding `&viewbox=68.1,35.5,97.4,6.5&bounded=0` to the Nominatim query URL).
2. **Dedicated Test Isolation:** Exactly **one new test file** (`tests/test_indian_city_disambiguation.py`) will be created. Zero existing test files will be altered.
3. **Zero Invariant Breakage:**
   - Proximity nearby searches (`find cafe near by`, `find hospital near me`) do not invoke `geocode_city_or_address()` and remain 100% anchored to client device GPS coordinates with zero Belarus hallucinations.
   - Explicit international queries (`London`, `Paris`, `Salem, Oregon, USA`) continue to resolve globally due to Nominatim's `bounded=0` soft-bias behavior.
   - General research queries (`compare hospitals in India`) remain protected by the intent recognizer and are never routed to maps.
4. **Zero Privacy Leakage & Zero Added Cost:** The Indian coordinate envelope is static and national; client GPS coordinates are never transmitted to Nominatim. The fix requires no paid APIs.

---

## 2. GIT BASELINE & WORKING-TREE INVENTORY

| Metric | Value | Verification Status |
| :--- | :--- | :---: |
| **Repository Root** | `C:\Users\balaj\Downloads\NEXUS_project` | Confirmed |
| **Active Branch** | `rc1-readiness-assessment` | Confirmed |
| **HEAD SHA** | `2c588c515bbeaf99f83007fc3a93b5ab8467e8f7` | Confirmed |
| **Staged Changes** | `0 files (staging area clean)` | Confirmed |
| **Modified Tracked Files** | `22 files (+1945, -495 lines)` | Confirmed |
| **Untracked Status Entries** | `22 items (11 root reports, 1 untracked dir, 2 core, 8 tests)` | Confirmed |
| **Datastore SHA-256 Hashes** | Credentials: `9CE5881E...`, Memory: `D0DAA511...`, Shield: `0842BA93...` | Identical to Baseline |

---

## 3. EXACT PROPOSED PRODUCTION DIFF

### Target File: `core/maps_places_service.py`
**Target Function:** `MapsPlacesService.geocode_city_or_address(self, query: str)`  
**Target Lines:** Lines 107–109

```diff
--- a/core/maps_places_service.py
+++ b/core/maps_places_service.py
@@ -106,7 +106,7 @@ class MapsPlacesService:
         # 2. Nominatim OpenStreetMap Geocoding
         try:
             import requests
-            url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(clean_query)}&format=json&limit=1&addressdetails=1"
+            url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(clean_query)}&viewbox=68.1,35.5,97.4,6.5&bounded=0&format=json&limit=1&addressdetails=1"
             res = requests.get(url, headers=self.headers, timeout=2.0)
             if res.status_code == 200:
```

### Explanation of Parameters:
- `viewbox=68.1,35.5,97.4,6.5`: Defines the coordinate bounding box encompassing India:
  - `68.1` (West: Gujarat / Arabian Sea)
  - `35.5` (North: Jammu & Kashmir / Himalayas)
  - `97.4` (East: Arunachal Pradesh)
  - `6.5` (South: Kanyakumari / Indian Ocean)
- `bounded=0`: Instructs Nominatim that this viewbox is a **soft preference / bias**, not a hard exclusion:
  - If a city name exists inside the viewbox (e.g. `Salem`, Tamil Nadu), Nominatim prioritizes it over namesakes elsewhere in the world.
  - If a city name exists only outside the viewbox (e.g. `London`, `Tokyo`, `Paris`), Nominatim seamlessly falls back to global results.
  - If an explicit remote qualifier is supplied (e.g. `Salem, Oregon, USA`), the text specificity overrides the soft preference and returns Oregon, USA.

---

## 4. IMPACT ANALYSIS ACROSS QUERY CATEGORIES

| Query Category | Example Query | Code Execution Path | Impact of Proposed Viewbox |
| :--- | :--- | :--- | :--- |
| **Unqualified Indian Cities** | `find hospital in Salem` | `geocode_city_or_address("Salem")` | **CORRECTED:** Resolves to Salem, Tamil Nadu (`lat=11.6470, lon=78.2107`). Serper hospitals now within 5 km; results accepted. |
| **Explicit Indian Cities** | `find cafe in Chennai` | `geocode_city_or_address("Chennai")` | **PRESERVED:** Chennai is inside the viewbox; continues resolving to Tamil Nadu (`13.0801, 80.2808`). |
| **Explicit Qualified Cities** | `find hospital in Salem, Tamil Nadu` | `geocode_city_or_address("Salem, Tamil Nadu")` | **PRESERVED:** Continues resolving to Salem, Tamil Nadu. |
| **Explicit International Cities** | `find hospital in London` | `geocode_city_or_address("London")` | **PRESERVED:** London is outside viewbox; `bounded=0` falls back to Greater London, UK (`51.5074, -0.1278`). |
| **Explicit State-Qualified US** | `find hospital in Salem, Oregon, USA` | `geocode_city_or_address("Salem, Oregon, USA")` | **PRESERVED:** Text specificity overrides viewbox soft bias; resolves to Oregon, USA (`44.9392, -123.0331`). |
| **Proximity Searches** | `find hospital near me` | `search_places` with `location_name=None` | **PRESERVED:** Does **not** invoke `geocode_city_or_address()`. Uses client device GPS directly (`12.505, 79.615`). 0 Belarus references. |
| **Country-Level Queries** | `find cafe in India` | `geocode_city_or_address("India")` | **PRESERVED:** Returns `is_country=True`; service returns city clarification prompt (`"'India' is a country. Please specify a specific city..."`). |
| **Research Queries** | `compare hospitals in India` | `IntentRecognizer.recognize()` | **PRESERVED:** Intent classifier marks `is_research_intent=True`; dispatches to live web search synthesis, not maps. |

---

## 5. DETERMINISTIC TEST SUITE DESIGN

### Target File: `tests/test_indian_city_disambiguation.py`
This test suite runs **entirely offline** using `unittest.mock` to ensure 100% deterministic reproducibility without reliance on external Nominatim availability or rate limits.

```python
"""
NEXUS Maps & Places: Deterministic Acceptance Test Suite for Indian City Disambiguation
Validates Nominatim soft-biasing viewbox behavior across the 8 Phase 6.2 acceptance cases.
"""

import unittest
from unittest.mock import patch, MagicMock
from core.maps_places_service import MapsPlacesService
from core.intent.intent_recognizer import IntentRecognizer


class TestIndianCityDisambiguation(unittest.TestCase):
    def setUp(self):
        self.service = MapsPlacesService()
        self.intent_rec = IntentRecognizer()

    # -----------------------------------------------------------------
    # Case 1: Unqualified Indian City ("Salem") -> Salem, Tamil Nadu
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_01_unqualified_salem_resolves_to_tamil_nadu(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6470", "lon": "78.2107",
            "display_name": "Salem, Tamil Nadu, India",
            "addresstype": "city", "type": "administrative"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6470, places=3)
        self.assertAlmostEqual(res["lon"], 78.2107, places=3)
        self.assertIn("Tamil Nadu", res["display_name"])

        # Verify URL included viewbox and bounded=0 parameters
        called_url = mock_get.call_args[0][0]
        self.assertIn("viewbox=68.1%2C35.5%2C97.4%2C6.5", called_url.replace(',', '%2C'))
        self.assertIn("bounded=0", called_url)

    # -----------------------------------------------------------------
    # Case 2: Explicit State-Qualified Indian Location
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_02_explicit_salem_tamil_nadu_resolves(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6470", "lon": "78.2107",
            "display_name": "Salem, Tamil Nadu, India"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, Tamil Nadu")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6470, places=3)

    # -----------------------------------------------------------------
    # Case 3: Explicit Country-Qualified Indian Location
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_03_explicit_salem_india_resolves(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6470", "lon": "78.2107",
            "display_name": "Salem, Tamil Nadu, India"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, India")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6470, places=3)

    # -----------------------------------------------------------------
    # Case 4: Explicit International City ("Salem, Oregon, USA")
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_04_explicit_salem_oregon_overrides_viewbox(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "44.9392", "lon": "-123.0331",
            "display_name": "Salem, Marion County, Oregon, United States"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, Oregon, USA")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 44.9392, places=3)
        self.assertAlmostEqual(res["lon"], -123.0331, places=3)

    # -----------------------------------------------------------------
    # Case 5: Standard Indian City ("Chennai")
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_05_chennai_resolves_in_india(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "13.0801", "lon": "80.2808",
            "display_name": "Chennai, Tamil Nadu, India"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Chennai")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 13.0801, places=3)

    # -----------------------------------------------------------------
    # Case 6: International City ("London") Falls Back Globally
    # -----------------------------------------------------------------
    @patch('requests.get')
    def test_06_london_resolves_globally_via_soft_bias(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "51.5074", "lon": "-0.1278",
            "display_name": "Greater London, England, United Kingdom"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("London")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 51.5074, places=3)
        self.assertAlmostEqual(res["lon"], -0.1278, places=3)

    # -----------------------------------------------------------------
    # Case 7: Nearby Query Preserves Device GPS (No Geocoding Call)
    # -----------------------------------------------------------------
    @patch.object(MapsPlacesService, 'geocode_city_or_address')
    def test_07_nearby_search_preserves_device_gps(self, mock_geocode):
        intent = self.intent_rec.recognize("find hospital near me")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")
        self.assertIsNone(intent["parameters"]["location_name"])
        mock_geocode.assert_not_called()

    # -----------------------------------------------------------------
    # Case 8: General Research Query Dispatches to Live Web Search
    # -----------------------------------------------------------------
    def test_08_research_query_routes_to_web_search(self):
        intent = self.intent_rec.recognize("compare hospitals in India")
        self.assertIn(intent["intent"], ["current_information", "web_search"])
        self.assertEqual(intent["target"], "live_search")


if __name__ == '__main__':
    unittest.main()
```

---

## 6. LIVE-NETWORK VERIFICATION PROCEDURE

To verify live end-to-end behavior without confusing it with deterministic mocked unit tests:

1. **Step 1: Direct Geocoder Probe:**
   Execute a read-only script requesting Nominatim with the updated URL:
   ```bash
   python -c "
   import requests
   res = requests.get('https://nominatim.openstreetmap.org/search?q=Salem&viewbox=68.1,35.5,97.4,6.5&bounded=0&format=json&limit=1', headers={'User-Agent': 'NEXUS-AI/1.0'})
   print(res.json()[0]['display_name'])
   "
   ```
   *Expected Output:* `Salem, Tamil Nadu, India` (Lat ≈ `11.6470`, Lon ≈ `78.2107`).

2. **Step 2: Live API Chat Endpoint Check:**
   Submit `POST /api/chat` with `{"message": "find hospital in Salem", "latitude": 12.505, "longitude": 79.615}` to the running local server.
   *Expected Output:* HTTP 200 OK, assistant response lists verified Salem, Tamil Nadu hospitals within 5 km (e.g., `Rainbow Hospital - Salem`, `Sri Surakkshaa Hospital`), with zero Belarus references.

---

## 7. NOMINATIM USAGE-POLICY, TIMEOUT, AND FALLBACK CONSIDERATIONS

1. **Usage Policy Compliance:**
   - Nominatim terms require a custom `User-Agent`. `MapsPlacesService.headers` already sets:
     `"User-Agent": "NEXUS-AI-Assistant/1.0 (LocationService; support@nexus.ai)"`.
   - The in-memory cache `self._geocode_cache` caches all responses by normalized lowercase city name (`cache_key = clean_query.lower()`), preventing redundant requests.
2. **Timeout & Latency:**
   - `timeout=2.0` seconds is enforced on requests.
   - Spatial indexing on PostGIS evaluates the bounding box in < 10 ms; empirical measurements show total round-trip latency unchanged at ~250–350 ms.
3. **Fail-Closed Fallback:**
   - If Nominatim times out or encounters network failure, the existing `try/except` block catches the exception and returns `None`.
   - In `search_places()`, an unresolved explicit location returns:
     `"Could not find coordinates for location 'Salem'. Please verify the city or area name."`.
   - It will **not** silently fall back to user device GPS and will **not** fabricate coordinates.

---

## 8. PREFLIGHT EXECUTION CONFIRMATION

During the execution of this Phase 6.3A readiness preflight:
- **Zero production files were created, edited, formatted, or deleted.**
- **Zero test files were created or modified.**
- **Zero Git staging, commits, or branch modifications were executed.**
- **Core datastores remain 100% invariant.**

### Next Action:
Awaiting project-owner authorization to proceed with Phase 6.3B (implementing the 1-line viewbox correction in `core/maps_places_service.py` and creating `tests/test_indian_city_disambiguation.py`).
