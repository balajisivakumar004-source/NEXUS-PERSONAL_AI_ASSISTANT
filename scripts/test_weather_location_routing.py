import urllib.request
import urllib.parse
import json
import time

BASE_URL = "http://localhost:3000"


def request_json(url, method="GET", data=None):
    headers = {"User-Agent": "NEXUS-Test-Agent/2.0"}
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            return json.loads(body)
        except Exception:
            return {"error": body, "status_code": e.code}


def run_tests():
    print("==================================================================")
    print("NEXUS WEATHER LOCATION ROUTING ACCEPTANCE TEST SUITE")
    print("==================================================================")

    # 1. Update shared location to Chennai GPS coordinates
    print("\n--- Phase 1: Update Unified Location to Real GPS Coordinates (Chennai) ---")
    loc_res = request_json(
        f"{BASE_URL}/api/location/update",
        method="POST",
        data={
            "latitude": 13.0827,
            "longitude": 80.2707,
            "source": "browser-geolocation"
        }
    )
    print("Location Update Result:", loc_res.get("success"), loc_res.get("location", {}).get("name"))
    assert loc_res.get("success") is True
    assert loc_res.get("location", {}).get("latitude") == 13.0827
    assert "Chennai" in loc_res.get("location", {}).get("name") or "Tamil Nadu" in loc_res.get("location", {}).get("name")
    print("[PASS] Unified location successfully updated and reverse-geocoded.")

    # TEST A: "What is the weather today?"
    print("\n--- TEST A: Ask 'What is the weather today?' with active GPS location ---")
    chat_a = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={
            "message": "What is the weather today?",
            "latitude": 13.0827,
            "longitude": 80.2707,
            "location_source": "browser-geolocation"
        }
    )
    reply_a = chat_a.get("reply", "")
    print("Reply A:\n", reply_a.encode("ascii", errors="replace").decode("ascii"))
    assert "Chennai" in reply_a or "Tamil Nadu" in reply_a
    assert "Randolph" not in reply_a and "Greensboro" not in reply_a and "Raleigh" not in reply_a and "Hampton" not in reply_a
    assert "Temperature:" in reply_a or "C" in reply_a
    print("[PASS] TEST A passed: exact coordinates used, resolved location displayed, no unrelated US cities.")

    # TEST B: "weather in my location"
    print("\n--- TEST B: Ask 'weather in my location' ---")
    chat_b = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={
            "message": "weather in my location",
            "latitude": 13.0827,
            "longitude": 80.2707,
            "location_source": "browser-geolocation"
        }
    )
    reply_b = chat_b.get("reply", "")
    print("Reply B:\n", reply_b.encode("ascii", errors="replace").decode("ascii"))
    assert "Chennai" in reply_b or "Tamil Nadu" in reply_b
    assert "Randolph" not in reply_b and "Greensboro" not in reply_b and "Raleigh" not in reply_b
    print("[PASS] TEST B passed: 'weather in my location' uses current shared location.")

    # TEST C: "is it raining here?"
    print("\n--- TEST C: Ask 'is it raining here?' ---")
    chat_c = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={
            "message": "is it raining here?",
            "latitude": 13.0827,
            "longitude": 80.2707,
            "location_source": "browser-geolocation"
        }
    )
    reply_c = chat_c.get("reply", "")
    print("Reply C:\n", reply_c.encode("ascii", errors="replace").decode("ascii"))
    assert "Chennai" in reply_c or "Tamil Nadu" in reply_c or "Current Weather" in reply_c
    print("[PASS] TEST C passed: 'is it raining here?' resolves to current location.")

    # TEST Contextual Follow-up: "in my location" after weather query
    print("\n--- TEST Contextual Follow-up: 'in my location' ---")
    chat_followup = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={
            "message": "in my location"
        }
    )
    reply_followup = chat_followup.get("reply", "")
    print("Reply Follow-up:\n", reply_followup.encode("ascii", errors="replace").decode("ascii"))
    assert "Current Weather" in reply_followup or "Temperature:" in reply_followup or "Chennai" in reply_followup
    assert "I'm right here with you" not in reply_followup
    print("[PASS] Contextual follow-up 'in my location' correctly routes to live weather.")

    # TEST E: Weather API vs Chat consistency
    print("\n--- TEST E: Verify Weather API endpoint consistency ---")
    weather_endpoint_res = request_json(f"{BASE_URL}/api/weather")
    print("Weather API Location:", weather_endpoint_res.get("location", {}).get("name"))
    print("Weather API Temp:", weather_endpoint_res.get("current", {}).get("temperature"))
    assert weather_endpoint_res.get("success") is True
    assert "Chennai" in weather_endpoint_res.get("location", {}).get("name") or "Tamil Nadu" in weather_endpoint_res.get("location", {}).get("name")
    print("[PASS] TEST E passed: Weather API and Chat report same location data.")

    # TEST D: Deny location permission / Location Unavailable (do not invent cities!)
    print("\n--- TEST D: Clear Location & Verify No Invented Cities When Unavailable ---")
    clear_res = request_json(f"{BASE_URL}/api/location/clear", method="POST")
    print("Clear Location API Result:", clear_res)

    chat_d = request_json(
        f"{BASE_URL}/api/chat",
        method="POST",
        data={
            "message": "What is the weather today?",
            "location_source": "none"
        }
    )
    reply_d = chat_d.get("reply", "")
    print("Reply D (Location unavailable):\n", reply_d.encode("ascii", errors="replace").decode("ascii"))
    assert "Location access is unavailable. Please enable location or choose a location." in reply_d or "Location access is unavailable" in reply_d
    assert "Raleigh" not in reply_d and "Greensboro" not in reply_d and "Hampton" not in reply_d and "Virginia" not in reply_d and "North Carolina" not in reply_d
    print("[PASS] TEST D passed: Refuses to guess or invent cities when location is unavailable.")

    # Restore location for normal operation
    request_json(
        f"{BASE_URL}/api/location/update",
        method="POST",
        data={
            "latitude": 13.0827,
            "longitude": 80.2707,
            "source": "browser-geolocation"
        }
    )
    print("\n==================================================================")
    print("ALL NEXUS WEATHER LOCATION ROUTING ACCEPTANCE TESTS PASSED!")
    print("==================================================================")


if __name__ == "__main__":
    run_tests()
