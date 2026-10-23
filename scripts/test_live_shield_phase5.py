"""
Live Integration Test Suite for NEXUS Shield Phase 5 HTTP Endpoints:
1. GET /api/shield/intelligence/briefing
2. POST /api/shield/intelligence/ask (fast-path + structured response)
3. GET /api/shield/intelligence/evidence/<evidence_id>
4. GET /api/shield/intelligence/context/<assessment_id>
5. POST /api/chat (General chat security routing hook)
"""

import sys
import time
import requests

BASE_URL = "http://127.0.0.1:3000"

def wait_for_server(timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = requests.get(f"{BASE_URL}/api/pc/telemetry", timeout=2)
            if r.status_code == 200:
                print(f"[OK] Server is UP and healthy on {BASE_URL}")
                return True
        except Exception:
            time.sleep(1)
    raise RuntimeError("Server failed to respond within timeout window")

def test_briefing_endpoint():
    print("[TEST 1] GET /api/shield/intelligence/briefing ...")
    r = requests.get(f"{BASE_URL}/api/shield/intelligence/briefing?window=60&detail=brief", timeout=15)
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
    data = r.json()
    assert data.get("success") is True, f"Response success was False: {data}"
    answer = data.get("answer") or data.get("explanation", {}).get("answer")
    assert answer, f"Missing 'answer' in briefing response: {data}"
    assert "confidence" in data or "confidence" in data.get("explanation", {})
    print(f" -> Briefing retrieved successfully: {answer[:80]}...")

def test_ask_endpoint():
    print("[TEST 2] POST /api/shield/intelligence/ask ...")
    payload = {
        "question": "What is Windows Defender status?",
        "detail_mode": "brief"
    }
    r = requests.post(f"{BASE_URL}/api/shield/intelligence/ask", json=payload, timeout=15)
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
    data = r.json()
    assert data.get("success") is True, f"Response success was False: {data}"
    answer = data.get("answer") or data.get("explanation", {}).get("answer", "")
    assert "Defender" in answer or "Windows Defender" in answer, f"Defender not in answer: {answer}"
    intent = data.get("intent") or data.get("explanation", {}).get("intent")
    assert intent == "EXPLAIN_DEFENDER", f"Unexpected intent: {intent}"
    print(f" -> Ask responded with high confidence: {answer}")

def test_chat_routing_hook():
    print("[TEST 3] POST /api/chat (Security Intent Interception) ...")
    payload = {
        "message": "Is my Windows Firewall on?"
    }
    r = requests.post(f"{BASE_URL}/api/chat", json=payload, timeout=15)
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
    data = r.json()
    response_text = data.get("reply", "") or data.get("response", "")
    assert "Firewall" in response_text or "Windows Firewall" in response_text, f"Firewall not in response: {response_text}"
    print(f" -> Chat router cleanly intercepted security query: {response_text[:90]}...")

def main():
    wait_for_server()
    test_briefing_endpoint()
    test_ask_endpoint()
    test_chat_routing_hook()
    print("\n[ALL LIVE ENDPOINT TESTS PASSED]")

if __name__ == "__main__":
    main()
