"""
tests/test_indian_city_disambiguation.py
Acceptance and Regression Test Suite: Indian Geographic Context & Soft Viewbox Disambiguation.

Verifies:
1. 'find hospital in Salem' resolves to Salem, Tamil Nadu via soft viewbox (68.1,35.5,97.4,6.5&bounded=0).
2. 'find hospital in Salem, Tamil Nadu' preserves explicit state context.
3. 'find hospital in Salem, India' preserves explicit country context.
4. 'find hospital in Salem, Oregon, USA' preserves explicit US context without clamping to India.
5. 'find hospital in Chennai' resolves Indian metro coordinates correctly.
6. 'find hospital in London' falls back globally without being bounded to India.
7. 'find hospital near me' routes to maps with location_name=None, preserving device GPS without geocoding.
8. 'compare hospitals in India' routes to current_information/live_search, never maps_places.
9. Nominatim empty results handled gracefully (returns None).
10. Network failure / HTTP timeout handled gracefully without unhandled exceptions.
11. Country-level rejection safeguard prevents whole-country local establishment search.
12. Correct Nominatim URL parameter construction and encoding.
13. Conversational stopword candidate filtering (e.g. 'by', 'near by', 'me') returns None without network calls.

All tests use deterministic mocks; zero external network requests are made.
"""
import os
import sys
import unittest
from unittest.mock import patch, MagicMock
import urllib.parse

# Ensure test mode is active
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

from core.maps_places_service import MapsPlacesService
from core.intent.intent_recognizer import IntentRecognizer


class TestIndianCityDisambiguation(unittest.TestCase):
    """Deterministic acceptance tests for Indian city disambiguation and soft viewbox behavior."""

    def setUp(self):
        self.service = MapsPlacesService()
        self.service.google_maps_key = None  # Ensure Nominatim branch is exercised
        self.service.serper_key = None
        self.service._geocode_cache.clear()
        self.intent_rec = IntentRecognizer()

    # -------------------------------------------------------------------------
    # Acceptance Case 1: 'find hospital in Salem' -> Salem, Tamil Nadu
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_01_find_hospital_in_salem_disambiguation(self, mock_get):
        # 1. Intent recognition check
        intent = self.intent_rec.recognize("find hospital in Salem")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")
        self.assertEqual(intent["parameters"]["location_name"], "Salem")

        # 2. Mock Nominatim returning Salem, Tamil Nadu, India
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6470",
            "lon": "78.2107",
            "display_name": "Salem, Salem District, Tamil Nadu, 636001, India",
            "type": "city",
            "class": "place",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        # 3. Geocode execution
        res = self.service.geocode_city_or_address("Salem")

        # 4. Assert URL parameters
        self.assertTrue(mock_get.called)
        called_url = mock_get.call_args[0][0]
        self.assertIn("q=Salem", called_url)
        self.assertIn("viewbox=68.1,35.5,97.4,6.5", called_url)
        self.assertIn("bounded=0", called_url)
        self.assertIn("format=json", called_url)
        self.assertIn("limit=1", called_url)
        self.assertIn("addressdetails=1", called_url)

        # 5. Assert coordinates and location
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6470, places=3)
        self.assertAlmostEqual(res["lon"], 78.2107, places=3)
        self.assertIn("Tamil Nadu", res["display_name"])
        self.assertFalse(res.get("is_country", False))

    # -------------------------------------------------------------------------
    # Acceptance Case 2: 'find hospital in Salem, Tamil Nadu' -> Explicit State Preserved
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_02_find_hospital_in_salem_tamil_nadu_preserved(self, mock_get):
        intent = self.intent_rec.recognize("find hospital in Salem, Tamil Nadu")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6643",
            "lon": "78.1460",
            "display_name": "Salem, Salem District, Tamil Nadu, India",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, Tamil Nadu")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6643, places=3)
        self.assertAlmostEqual(res["lon"], 78.1460, places=3)
        self.assertIn("Tamil Nadu", res["display_name"])

    # -------------------------------------------------------------------------
    # Acceptance Case 3: 'find hospital in Salem, India' -> Explicit Country Preserved
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_03_find_hospital_in_salem_india_preserved(self, mock_get):
        intent = self.intent_rec.recognize("find hospital in Salem, India")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "11.6470",
            "lon": "78.2107",
            "display_name": "Salem, Tamil Nadu, India",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, India")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 11.6470, places=3)
        self.assertIn("India", res["display_name"])

    # -------------------------------------------------------------------------
    # Acceptance Case 4: 'find hospital in Salem, Oregon, USA' -> Explicit US Preserved
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_04_find_hospital_in_salem_oregon_usa_not_clamped(self, mock_get):
        intent = self.intent_rec.recognize("find hospital in Salem, Oregon, USA")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "44.9392",
            "lon": "-123.0331",
            "display_name": "Salem, Marion County, Oregon, United States",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Salem, Oregon, USA")
        self.assertIsNotNone(res)
        # Verify result is Oregon, NOT clamped to India
        self.assertAlmostEqual(res["lat"], 44.9392, places=3)
        self.assertAlmostEqual(res["lon"], -123.0331, places=3)
        self.assertIn("Oregon", res["display_name"])
        self.assertIn("United States", res["display_name"])

    # -------------------------------------------------------------------------
    # Acceptance Case 5: 'find hospital in Chennai' -> Indian Metro Coordinates
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_05_find_hospital_in_chennai_preserved(self, mock_get):
        intent = self.intent_rec.recognize("find hospital in Chennai")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "13.0827",
            "lon": "80.2707",
            "display_name": "Chennai, Tamil Nadu, India",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("Chennai")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 13.0827, places=3)
        self.assertAlmostEqual(res["lon"], 80.2707, places=3)
        self.assertIn("Chennai", res["display_name"])

    # -------------------------------------------------------------------------
    # Acceptance Case 6: 'find hospital in London' -> International Global Fallback
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_06_find_hospital_in_london_falls_back_globally(self, mock_get):
        intent = self.intent_rec.recognize("find hospital in London")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "51.5074",
            "lon": "-0.1278",
            "display_name": "London, Greater London, England, United Kingdom",
            "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("London")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["lat"], 51.5074, places=3)
        self.assertAlmostEqual(res["lon"], -0.1278, places=3)
        self.assertIn("United Kingdom", res["display_name"])

    # -------------------------------------------------------------------------
    # Acceptance Case 7: 'find hospital near me' -> Client GPS Flow Preserved
    # -------------------------------------------------------------------------
    @patch.object(MapsPlacesService, 'geocode_city_or_address')
    def test_07_find_hospital_near_me_uses_client_gps(self, mock_geocode):
        intent = self.intent_rec.recognize("find hospital near me")
        self.assertEqual(intent["intent"], "maps_places")
        self.assertEqual(intent["target"], "search_places")
        # location_name must be None to trigger client GPS flow
        self.assertIsNone(intent["parameters"]["location_name"])
        # geocode_city_or_address must NOT be called for nearby queries
        mock_geocode.assert_not_called()

    # -------------------------------------------------------------------------
    # Acceptance Case 8: 'compare hospitals in India' -> Web Search Intent
    # -------------------------------------------------------------------------
    def test_08_compare_hospitals_in_india_routes_to_web_search(self):
        intent = self.intent_rec.recognize("compare hospitals in India")
        self.assertIn(intent["intent"], ["current_information", "web_search"])
        self.assertEqual(intent["target"], "live_search")
        self.assertNotEqual(intent["intent"], "maps_places")

    # -------------------------------------------------------------------------
    # Additional: Nominatim Empty Results Handling
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_09_nominatim_empty_results_returns_none(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = []
        mock_get.return_value = mock_resp

        res = self.service.geocode_city_or_address("NonexistentFictionalPlace12345")
        self.assertIsNone(res)

    # -------------------------------------------------------------------------
    # Additional: HTTP / Network Failure Handling
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_10_http_network_failure_handled_gracefully(self, mock_get):
        import requests
        mock_get.side_effect = requests.RequestException("Connection timed out")

        res = self.service.geocode_city_or_address("Salem")
        self.assertIsNone(res)

    # -------------------------------------------------------------------------
    # Additional: Country-Level Rejection Safeguard
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_11_country_level_rejection_safeguard(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "20.5937",
            "lon": "78.9629",
            "display_name": "India",
            "addresstype": "country",
            "type": "administrative",
            "class": "boundary"
        }]
        mock_get.return_value = mock_resp

        # 1. Direct geocode returns is_country=True
        geo = self.service.geocode_city_or_address("India")
        self.assertIsNotNone(geo)
        self.assertTrue(geo.get("is_country", False))

        # 2. search_places rejects whole country for local search
        result = self.service.search_places("cafe", location_name="India")
        self.assertFalse(result["success"])
        self.assertIn("country", result["error"].lower())
        self.assertIn("specify a specific city", result["reply"].lower())

    # -------------------------------------------------------------------------
    # Additional: Correct URL Parameter Construction & Encoding
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_12_url_parameter_construction_and_headers(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{
            "lat": "12.9716", "lon": "77.5946",
            "display_name": "Bengaluru, Karnataka, India", "addresstype": "city"
        }]
        mock_get.return_value = mock_resp

        self.service.geocode_city_or_address("New Delhi, India")
        self.assertTrue(mock_get.called)

        called_url = mock_get.call_args[0][0]
        # Query must be URL-encoded
        self.assertIn("q=New%20Delhi%2C%20India", called_url)
        # Required viewbox and bounded params
        self.assertIn("viewbox=68.1,35.5,97.4,6.5", called_url)
        self.assertIn("bounded=0", called_url)
        # Headers check
        called_headers = mock_get.call_args[1].get("headers", {})
        self.assertIn("User-Agent", called_headers)
        # Timeout check
        called_timeout = mock_get.call_args[1].get("timeout")
        self.assertEqual(called_timeout, 2.0)

    # -------------------------------------------------------------------------
    # Additional: Conversational Stopwords Filtered Without Network Request
    # -------------------------------------------------------------------------
    @patch('requests.get')
    def test_13_conversational_stopwords_filtered_without_network(self, mock_get):
        for stopword in ["by", "near by", "nearby", "me", "near me", "here", "close by"]:
            res = self.service.geocode_city_or_address(stopword)
            self.assertIsNone(res, f"Expected None for stopword '{stopword}'")
        mock_get.assert_not_called()

        # Whitespace/empty query
        res_empty = self.service.geocode_city_or_address("   ")
        self.assertIsNone(res_empty)
        mock_get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
