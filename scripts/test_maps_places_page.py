import requests
import json
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

BASE_URL = "http://localhost:3000"

def test_maps_and_places():
    print("==================================================")
    print("NEXUS MAPS & PLACES TEST SUITE")
    print("==================================================")

    # 1. Location Update & Persistence
    print("\n[TEST 1] Testing Shared Location Sync...")
    loc_payload = {
        "latitude": 12.9249,
        "longitude": 80.1000,
        "city": "Tambaram",
        "region": "Tamil Nadu",
        "country": "India",
        "source": "browser-geolocation",
        "timestamp": 1727784000000
    }
    r = requests.post(f"{BASE_URL}/api/location/update", json=loc_payload, timeout=10)
    assert r.status_code == 200, f"Location update failed: {r.text}"
    loc_data = r.json()
    assert loc_data.get("success"), f"Location update returned failure: {loc_data}"
    print("PASS: Shared location successfully updated.")

    # Check GET location
    r_get = requests.get(f"{BASE_URL}/api/location/current", timeout=10)
    assert r_get.status_code == 200
    get_data = r_get.json()
    assert get_data.get("success") and get_data.get("location", {}).get("city") == "Tambaram"
    print(f"PASS: Current verified location is: {get_data['location']['city']}, {get_data['location']['region']}")

    # 2. Nearby Restaurants Search via /api/maps/places
    print("\n[TEST 2] Testing Nearby Places Search (Restaurants)...")
    places_payload = {
        "query": "restaurants near me",
        "category": "restaurant",
        "latitude": 12.9249,
        "longitude": 80.1000,
        "location_source": "browser-geolocation",
        "location_name": "Tambaram"
    }
    r_places = requests.post(f"{BASE_URL}/api/maps/places", json=places_payload, timeout=20)
    assert r_places.status_code == 200, f"Maps places search failed: {r_places.text}"
    places_res = r_places.json()
    assert places_res.get("success"), f"Search failed: {places_res}"
    places = places_res.get("places", [])
    assert len(places) > 0, "No places returned for nearby restaurants"
    print(f"PASS: Found {len(places)} restaurants nearby:")
    for p in places[:3]:
        print(f"  - {p.get('name')} | {p.get('address')} | {p.get('distance_str')} | rating: {p.get('rating')}")
        assert "maps_url" in p and "google.com/maps" in p["maps_url"]
        assert "directions_url" in p and "google.com/maps/dir" in p["directions_url"]

    # 3. Quick Category Search (Hospitals)
    print("\n[TEST 3] Testing Quick Category Search (Hospitals)...")
    hosp_payload = {
        "query": "hospitals near me",
        "category": "hospital",
        "latitude": 12.9249,
        "longitude": 80.1000,
        "location_source": "browser-geolocation",
        "location_name": "Tambaram"
    }
    r_hosp = requests.post(f"{BASE_URL}/api/maps/places", json=hosp_payload, timeout=20)
    assert r_hosp.status_code == 200
    hosp_res = r_hosp.json()
    assert hosp_res.get("success") and len(hosp_res.get("places", [])) > 0
    print(f"PASS: Found {len(hosp_res['places'])} hospitals nearby.")

    # 4. Specific Landmark Search (Marina Beach)
    print("\n[TEST 4] Testing Landmark Search (Marina Beach)...")
    landmark_payload = {
        "query": "Marina Beach",
        "category": "place",
        "latitude": 12.9249,
        "longitude": 80.1000,
        "location_source": "browser-geolocation",
        "location_name": "Tambaram"
    }
    r_land = requests.post(f"{BASE_URL}/api/maps/places", json=landmark_payload, timeout=20)
    assert r_land.status_code == 200
    land_res = r_land.json()
    assert land_res.get("success") and len(land_res.get("places", [])) > 0
    top_landmark = land_res["places"][0]
    print(f"PASS: Located landmark: {top_landmark.get('name')} | {top_landmark.get('address')}")

    # 5. Shared Chat Integration Flow
    print("\n[TEST 5] Testing Shared Chat / Nearby Places Flow...")
    chat_payload = {
        "message": "find cafes near me",
        "query": "find cafes near me",
        "latitude": 12.9249,
        "longitude": 80.1000,
        "location_source": "browser_gps"
    }
    r_chat = requests.post(f"{BASE_URL}/api/chat", json=chat_payload, timeout=30)
    assert r_chat.status_code == 200, f"Chat failed: {r_chat.text}"
    chat_res = r_chat.json()
    reply = chat_res.get("reply") or chat_res.get("response") or ""
    print(f"PASS: Chat replied for nearby query:\n{reply[:250]}...")
    if "places" in chat_res and chat_res["places"]:
        print(f"PASS: Chat returned {len(chat_res['places'])} places payload structure.")

    print("\n==================================================")
    print("ALL MAPS & PLACES TESTS PASSED PERFECTLY!")
    print("==================================================")

if __name__ == "__main__":
    test_maps_and_places()
