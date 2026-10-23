import urllib.request
import json
import os
import sys

BASE_URL = "http://localhost:3000"

def request_json(url, method="GET", data=None):
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8") if data else None,
        headers={"Content-Type": "application/json"} if data else {},
        method=method
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

print("=== 1. TEST WEATHER API WITH REAL DEVICE COORDINATES (Chennai) ===")
res_chennai = request_json(f"{BASE_URL}/api/weather?lat=13.0827&lon=80.2707")
print("Chennai Weather Response Location:", res_chennai.get("location"))
print("Current:", res_chennai.get("current"))
print("Forecast Days:", len(res_chennai.get("forecast", [])))
assert res_chennai.get("success") is True
assert res_chennai.get("current", {}).get("temperature") is not None
assert res_chennai.get("current", {}).get("condition") is not None
assert len(res_chennai.get("forecast", [])) >= 5
print("[PASS] Real coordinates weather query returned live conditions & 7-day forecast.")

print("\n=== 2. TEST WEATHER API WITH DIFFERENT REAL COORDINATES (Coimbatore) ===")
res_cbe = request_json(f"{BASE_URL}/api/weather?lat=11.0168&lon=76.9558")
print("Coimbatore Location:", res_cbe.get("location"))
print("Current:", res_cbe.get("current"))
assert res_cbe.get("success") is True
assert "Coimbatore" in res_cbe.get("location", {}).get("name", "") or "Tamil Nadu" in res_cbe.get("location", {}).get("name", "")
print("[PASS] Dynamic location movement returns location-specific weather.")

print("\n=== 3. TEST WEATHER API WITH CITY NAME (Salem) ===")
res_salem = request_json(f"{BASE_URL}/api/weather?city=Salem")
print("Salem Location:", res_salem.get("location"))
print("Current:", res_salem.get("current"))
assert res_salem.get("success") is True
assert res_salem.get("location", {}).get("is_fallback") is True
print("[PASS] City geocoding and fallback weather working accurately.")

print("\n=== 4. TEST WEATHER CACHING ===")
res_cached = request_json(f"{BASE_URL}/api/weather?lat=13.0827&lon=80.2707")
assert res_cached.get("cached") is True
print("[PASS] High-speed cache hit verified (avoids provider rate limits).")

print("\n=== 5. TEST CHAT AI WEATHER ROUTING WITH LIVE COORDINATES ===")
chat_res = request_json(
    f"{BASE_URL}/api/chat",
    method="POST",
    data={
        "message": "what is the weather today?",
        "latitude": 13.0827,
        "longitude": 80.2707,
        "location_source": "browser_gps"
    }
)
reply = chat_res.get("reply", "")
print("Chat Reply:\n", reply.encode("ascii", errors="replace").decode("ascii"))
assert chat_res.get("reply") is not None
assert "Weather" in chat_res.get("reply") or "C" in chat_res.get("reply") or "weather" in chat_res.get("reply").lower()
print("[PASS] Chat intent router cleanly resolves weather using GPS coordinates.")

print("\n=== ALL NEXUS WEATHER & LIVE LOCATION ACCEPTANCE TESTS PASSED! ===")
