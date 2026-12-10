"""
tests/test_phase5_maps_location.py
Regression & Security Test Suite for Phase 5: Maps & Location Accuracy.

Covers:
1. GPS coordinate precedence over "Current Area"/"Local Area" labels.
2. Indian place-name cross-country filter false positives (Taluk, Thoothukudi, Pudukkottai).
3. Frontend DOM-XSS escaping and external map URL scheme/host validation.
4. Empty reverse-geocoding response handling without UnboundLocalError.
5. Finite/range/boolean/malformed coordinate validation and HTTP 400 responses.
6. Punctuated, hyphenated, comma-separated, and postal-code location intent extraction.
7. Ambiguous Nominatim geocoding candidate ranking (limit=3).
8. Zero-valued (0.0, 0.0) coordinate handling.
9. Free-only / offline provider fallback behavior.
10. Isolated NEXUS_LOCATION_FILE persistence and clearing without touching production data/.
"""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["FREE_ONLY_MODE"] = "true"

from core.intent.intent_recognizer import IntentRecognizer
from core.location_service import LocationService, get_location_file, validate_coordinates
from core.maps_places_service import MapsPlacesService


class TestPhase5MapsLocation(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.loc_file = os.path.join(self.temp_dir.name, "location_state.json")
        self._orig_loc_env = os.environ.get("NEXUS_LOCATION_FILE")
        os.environ["NEXUS_LOCATION_FILE"] = self.loc_file
        self.maps = MapsPlacesService(google_api_key="", serper_api_key="")
        self.loc_svc = LocationService(maps_service=self.maps)
        self.intent_rec = IntentRecognizer()

    def tearDown(self):
        if self._orig_loc_env is None:
            os.environ.pop("NEXUS_LOCATION_FILE", None)
        else:
            os.environ["NEXUS_LOCATION_FILE"] = self._orig_loc_env
        self.temp_dir.cleanup()

    def test_01_gps_precedence_over_current_and_local_area(self):
        with patch.object(self.maps, "geocode_city_or_address") as mock_geo, \
             patch.object(self.maps, "reverse_geocode", return_value={"city": "Chennai", "state": "Tamil Nadu", "country": "India"}), \
             patch.object(self.maps, "search_places_osm", return_value=[{
                 "id": "osm-1",
                 "name": "Apollo Hospital",
                 "address": "Greams Road, Chennai, India",
                 "lat": 13.063,
                 "lon": 80.251,
                 "distance_km": 0.5,
                 "distance_str": "500 m",
                 "rating": 4.5,
                 "status": "Open",
                 "maps_url": "https://www.google.com/maps/search/?api=1&query=13.063,80.251",
                 "directions_url": "https://www.google.com/maps/dir/?api=1&destination=13.063,80.251",
             }]):
            res = self.maps.search_places(
                query="hospital near me",
                category="hospital",
                location_name="Current Area",
                latitude=13.0604,
                longitude=80.2496,
                location_source="browser-geolocation",
            )
            mock_geo.assert_not_called()
            self.assertTrue(res["success"])
            self.assertAlmostEqual(res["location"]["latitude"], 13.0604, places=4)
            self.assertAlmostEqual(res["location"]["longitude"], 80.2496, places=4)

    def test_02_indian_substring_false_positives_preserved(self):
        places = [
            {"name": "Government Hospital", "address": "Vandavasi Taluk", "lat": 12.50, "lon": 79.60},
            {"name": "Medical Centre", "address": "Thoothukudi Main Road", "lat": 12.51, "lon": 79.61},
            {"name": "City Clinic", "address": "Pudukkottai", "lat": 12.52, "lon": 79.62},
            {"name": "Royal London Clinic", "address": "London, UK", "lat": 12.50, "lon": 79.60},
            {"name": "Austin Care", "address": "Austin, USA", "lat": 12.50, "lon": 79.60},
        ]
        valid, rejected = self.maps.validate_and_filter_results(
            places, user_lat=12.50, user_lon=79.60, user_country="India", max_radius_km=25.0
        )
        valid_names = [p["name"] for p in valid]
        self.assertIn("Government Hospital", valid_names)
        self.assertIn("Medical Centre", valid_names)
        self.assertIn("City Clinic", valid_names)
        self.assertNotIn("Royal London Clinic", valid_names)
        self.assertNotIn("Austin Care", valid_names)
        self.assertEqual(len(rejected), 2)

    def test_03_hud_dom_xss_and_url_sanitizer_present(self):
        hud = Path(__file__).resolve().parent.parent / "ultron_hud.html"
        content = hud.read_text(encoding="utf-8")
        self.assertIn("function sanitizeExternalMapUrl(rawUrl)", content)
        self.assertIn("if (parsed.username || parsed.password || parsed.port)", content)
        self.assertIn("escapeHtml(sanitizeExternalMapUrl(p.directions_url))", content)
        self.assertIn("escapeHtml(sanitizeExternalMapUrl(p.maps_url))", content)
        self.assertIn("const safeName = escapeHtml(p.name || 'Place');", content)
        self.assertIn("location_name: (userCoords && userCoords.latitude != null && userCoords.longitude != null) ? null", content)

    def test_04_empty_reverse_geocode_no_unbound_local_error(self):
        with patch.object(self.maps, "reverse_geocode", return_value={}):
            loc = self.loc_svc.update_location(13.0827, 80.2707, source="browser-geolocation")
            self.assertEqual(loc["city"], "Current Area")
            self.assertEqual(loc["name"], "Current Area")
            self.assertEqual(loc["latitude"], 13.0827)

        with patch.object(self.maps, "reverse_geocode", return_value=None):
            loc2 = self.loc_svc.update_location(11.6643, 78.1460, source="browser-geolocation")
            self.assertEqual(loc2["city"], "Current Area")

    def test_05_coordinate_validation_bounds_and_types(self):
        invalid_cases = [
            (float("nan"), 80.0),
            (13.0, float("inf")),
            (13.0, float("-inf")),
            (90.001, 80.0),
            (-90.001, 80.0),
            (13.0, 180.001),
            (13.0, -180.001),
            (True, 80.0),
            (13.0, False),
            ("abc", 80.0),
            (None, 80.0),
        ]
        for lat, lon in invalid_cases:
            with self.subTest(lat=lat, lon=lon):
                with self.assertRaises(ValueError):
                    validate_coordinates(lat, lon)

    def test_06_http_400_on_invalid_location_and_maps_inputs(self):
        from tests.datastore_guard import DatastoreProtectionHarness

        with DatastoreProtectionHarness():
            from core.auth.session_manager import SessionManager
            auth_dir = Path(os.environ["NEXUS_AUTH_DIR"])
            session_mgr = SessionManager(db_path=auth_dir / "sessions.db")
            session_id, csrf_token = session_mgr.create_session("phase5_test_owner", role="OWNER")

            from server.server import app
            app.config["TESTING"] = True
            client = app.test_client()
            client.set_cookie("nexus_session", session_id)
            headers = {"X-CSRF-Token": csrf_token}

            for payload in [
                {"latitude": 95.0, "longitude": 80.0},
                {"latitude": "not-a-number", "longitude": 80.0},
                {"latitude": True, "longitude": 80.0},
            ]:
                resp = client.post("/api/location/update", json=payload, headers=headers)
                self.assertEqual(resp.status_code, 400)

            resp_get = client.get("/api/maps/places?query=hospital&latitude=bad&longitude=80.0")
            self.assertEqual(resp_get.status_code, 400)

            resp_half = client.post("/api/maps/places", json={"query": "hospital", "latitude": 13.0}, headers=headers)
            self.assertEqual(resp_half.status_code, 400)

    def test_07_intent_recognizer_punctuated_and_postal_locations(self):
        cases = [
            ("find hospitals in T. Nagar", "T. Nagar"),
            ("find cafes in Sector-18", "Sector-18"),
            ("find pharmacy in HSR Layout, Bengaluru", "HSR Layout, Bengaluru"),
            ("find ATM in Chennai 600001", "Chennai 600001"),
        ]
        for msg, expected_loc in cases:
            with self.subTest(msg=msg):
                res = self.intent_rec.recognize(msg)
                self.assertEqual(res["intent"], "maps_places")
                self.assertEqual(res["parameters"]["location_name"], expected_loc)

    @patch("requests.get")
    def test_08_ambiguous_geocoding_prefers_indian_city_candidate(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [
            {
                "lat": "39.77",
                "lon": "-86.15",
                "display_name": "Salem, Indiana, United States",
                "addresstype": "city",
                "type": "city",
                "importance": 0.9,
                "address": {"country_code": "us"},
            },
            {
                "lat": "11.6643",
                "lon": "78.1460",
                "display_name": "Salem, Tamil Nadu, India",
                "addresstype": "city",
                "type": "city",
                "importance": 0.7,
                "address": {"country_code": "in"},
            },
        ]
        mock_get.return_value = mock_resp

        geo = self.maps.geocode_city_or_address("Salem")
        self.assertIsNotNone(geo)
        self.assertAlmostEqual(geo["lat"], 11.6643, places=3)
        self.assertIn("India", geo["display_name"])

        # Fallback without structured address.country_code: Indiana must not match \bindia\b
        self.maps._geocode_cache.clear()
        mock_resp.json.return_value = [
            {
                "lat": "39.77",
                "lon": "-86.15",
                "display_name": "Salem, Indiana, United States",
                "addresstype": "city",
                "type": "city",
                "importance": 0.9,
            },
            {
                "lat": "11.6643",
                "lon": "78.1460",
                "display_name": "Salem, Tamil Nadu, India",
                "addresstype": "city",
                "type": "city",
                "importance": 0.7,
            },
        ]
        geo_fallback = self.maps.geocode_city_or_address("Salem")
        self.assertIsNotNone(geo_fallback)
        self.assertAlmostEqual(geo_fallback["lat"], 11.6643, places=3)

        # Explicit foreign query retains foreign candidate
        self.maps._geocode_cache.clear()
        geo_foreign = self.maps.geocode_city_or_address("Salem, Indiana, USA")
        self.assertIsNotNone(geo_foreign)
        self.assertAlmostEqual(geo_foreign["lat"], 39.77, places=2)
        self.assertIn("United States", geo_foreign["display_name"])

    def test_09_zero_valued_coordinates_accepted(self):
        lat, lon = validate_coordinates(0.0, 0.0)
        self.assertEqual((lat, lon), (0.0, 0.0))

        with patch.object(self.maps, "reverse_geocode", return_value={"city": "Equator", "state": "", "country": ""}):
            loc = self.loc_svc.update_location(0.0, 0.0, source="browser-geolocation")
            self.assertEqual(loc["latitude"], 0.0)
            self.assertEqual(loc["longitude"], 0.0)

        fake_osm = json.dumps({
            "elements": [{
                "id": 101,
                "lat": 0.0,
                "lon": 0.0,
                "tags": {"name": "Zero Point Cafe"}
            }]
        }).encode("utf-8")
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = io.BytesIO(fake_osm)
        with patch("urllib.request.urlopen", side_effect=[OSError("nominatim down"), mock_ctx]):
            places = self.maps.search_places_osm("cafe", 0.0, 0.0, radius_km=5.0)
            self.assertEqual(len(places), 1)
            self.assertEqual(places[0]["lat"], 0.0)
            self.assertEqual(places[0]["lon"], 0.0)

    def test_10_free_only_offline_graceful_and_isolated_persistence(self):
        with patch("requests.get", side_effect=OSError("offline")):
            self.assertIsNone(self.maps.geocode_city_or_address("Chennai"))

        with patch.object(self.maps, "reverse_geocode", return_value={"city": "Chennai", "state": "Tamil Nadu", "country": "India"}):
            self.loc_svc.update_location(13.0827, 80.2707, source="browser-geolocation")
            self.assertTrue(os.path.exists(self.loc_file))
            self.assertEqual(get_location_file(), os.path.abspath(self.loc_file))
            self.assertIsNotNone(self.loc_svc.get_current_location())

        self.loc_svc.clear_location()
        self.assertIsNone(self.loc_svc.get_current_location())
        self.assertFalse(os.path.exists(self.loc_file))


if __name__ == "__main__":
    unittest.main()
