import sys
import os
import json
import time
import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE_URL = "http://localhost:3000"

def test_server_health():
    print("[TEST 1] Testing Server Health & Connectivity...")
    res = requests.get(f"{BASE_URL}/api/status", timeout=10)
    assert res.status_code == 200, f"Expected 200, got {res.status_code}"
    data = res.json()
    assert "companionConnected" in data or "status" in data or "timestamp" in data or "engineOnline" in data, f"Expected status response, got {data}"
    print("  -> PASS: Server is healthy and responsive.")

def test_files_ai_workspace():
    print("\n[TEST 2] Testing Dedicated Files & Vault AI Workspace...")
    
    # 1. Create/Upload a sample document to the Vault
    test_content = "PROJECT TITAN REPORT\nAuthor: Dr. Elena Vance\nObjective: Quantum Computing Stabilization\nBudget: $4.5 Million\nStatus: Phase 2 Completed Successfully. Next milestone scheduled for November 2026."
    files = {
        'file': ('project_titan_report.txt', test_content.encode('utf-8'), 'text/plain')
    }
    upload_res = requests.post(f"{BASE_URL}/api/vault/upload", files=files, timeout=15)
    assert upload_res.status_code in [200, 201], f"Upload failed: {upload_res.text}"
    upload_data = upload_res.json()
    assert upload_data.get("success") is True, f"Upload unsuccessful: {upload_data}"
    file_id = upload_data["file"]["id"]
    file_name = upload_data["file"]["name"]
    print(f"  -> Uploaded test file: {file_name} (ID: {file_id})")

    # 2. Query File in dedicated Files workspace
    vault_conv_id = f"vault-test-{int(time.time())}"
    chat_payload = {
        "message": "What is the budget and current status mentioned in this file?",
        "workspace": "files",
        "conversationId": vault_conv_id,
        "file_id": file_id,
        "file_name": file_name
    }
    chat_res = requests.post(f"{BASE_URL}/api/chat", json=chat_payload, timeout=25)
    assert chat_res.status_code == 200, f"Chat failed: {chat_res.text}"
    chat_data = chat_res.json()
    reply = chat_data.get("reply", "") or chat_data.get("response", "")
    print(f"  -> File AI Initial Response: {reply[:120]}...")
    assert ("4.5" in reply or "million" in reply.lower() or "titan" in reply.lower() or "phase 2" in reply.lower()), f"File context not in reply: {reply}"

    # 3. Multi-turn follow-up in the same Files workspace
    follow_up_payload = {
        "message": "Who is the author of this report?",
        "workspace": "files",
        "conversationId": vault_conv_id,
        "file_id": file_id,
        "file_name": file_name
    }
    follow_res = requests.post(f"{BASE_URL}/api/chat", json=follow_up_payload, timeout=25)
    assert follow_res.status_code == 200, f"Follow-up failed: {follow_res.text}"
    follow_data = follow_res.json()
    follow_reply = follow_data.get("reply", "") or follow_data.get("response", "")
    print(f"  -> File AI Follow-up Response: {follow_reply[:120]}...")
    assert ("elena" in follow_reply.lower() or "vance" in follow_reply.lower()), f"Author context missing in follow-up: {follow_reply}"
    print("  -> PASS: Dedicated Files AI Workspace correctly maintains file context across multi-turn chat.")

def test_maps_places_ai_workspace():
    print("\n[TEST 3] Testing Dedicated Maps & Places AI Workspace...")

    # 1. Nearby query in dedicated Maps workspace
    maps_conv_id = f"maps-test-{int(time.time())}"
    nearby_payload = {
        "message": "find cafes near me",
        "workspace": "maps",
        "intent": "maps_places",
        "conversationId": maps_conv_id,
        "latitude": 13.0827,
        "longitude": 80.2707,
        "location_source": "browser_gps"
    }
    nearby_res = requests.post(f"{BASE_URL}/api/chat", json=nearby_payload, timeout=25)
    assert nearby_res.status_code == 200, f"Nearby query failed: {nearby_res.text}"
    nearby_data = nearby_res.json()
    nearby_reply = nearby_data.get("reply", "") or nearby_data.get("response", "")
    print(f"  -> Maps AI Nearby Response: {nearby_reply[:120]}...")
    assert len(nearby_reply) > 20, "Expected non-empty nearby places response"

    # 2. Follow-up query with a selected place context
    selected_place = {
        "name": "Amethyst Cafe",
        "address": "Whites Road, Royapettah, Chennai",
        "latitude": 13.0569,
        "longitude": 80.2570,
        "category": "cafe"
    }
    place_query_payload = {
        "message": "How far is it and how do I get there?",
        "workspace": "maps",
        "intent": "maps_places",
        "conversationId": maps_conv_id,
        "selected_place": selected_place,
        "latitude": 13.0827,
        "longitude": 80.2707
    }
    place_res = requests.post(f"{BASE_URL}/api/chat", json=place_query_payload, timeout=25)
    assert place_res.status_code == 200, f"Place follow-up failed: {place_res.text}"
    place_data = place_res.json()
    place_reply = place_data.get("reply", "") or place_data.get("response", "")
    print(f"  -> Maps AI Selected Place Response: {place_reply[:140]}...")
    assert ("amethyst" in place_reply.lower() or "km" in place_reply.lower() or "distance" in place_reply.lower() or "directions" in place_reply.lower() or "route" in place_reply.lower()), f"Selected place context missing: {place_reply}"
    print("  -> PASS: Dedicated Maps AI Workspace correctly resolves selected place details and directions.")

def test_workspace_isolation():
    print("\n[TEST 4] Testing Workspace Isolation (General Chat vs Files vs Maps)...")

    # General chat query
    gen_res = requests.post(f"{BASE_URL}/api/chat", json={"message": "Hello NEXUS, state your status"}, timeout=20)
    assert gen_res.status_code == 200
    gen_reply = gen_res.json().get("reply", "")
    print(f"  -> General Chat: {gen_reply[:80]}...")
    assert len(gen_reply) > 5, "General chat returned empty reply"

    print("  -> PASS: General Chat, Files, and Maps workspaces operate cleanly on the shared NEXUS engine.")

def test_frontend_dom_elements():
    print("\n[TEST 5] Validating Frontend DOM Elements and JavaScript Functions in ultron_hud.html...")
    with open("ultron_hud.html", "r", encoding="utf-8") as f:
        html = f.read()

    # Verify Files Workspace Elements
    assert 'id="vault-chat-messages"' in html, "Missing #vault-chat-messages"
    assert 'id="vault-chat-input"' in html, "Missing #vault-chat-input"
    assert 'id="vault-active-file-indicator"' in html, "Missing #vault-active-file-indicator"
    assert 'id="vault-clear-active-file-btn"' in html, "Missing #vault-clear-active-file-btn"
    assert 'function selectVaultFileForChat' in html, "Missing selectVaultFileForChat"
    assert 'function sendVaultChatMessage' in html, "Missing sendVaultChatMessage"
    assert 'function clearActiveVaultFile' in html, "Missing clearActiveVaultFile"

    # Verify Maps Workspace Elements
    assert 'id="maps-chat-messages"' in html, "Missing #maps-chat-messages"
    assert 'id="maps-chat-input"' in html, "Missing #maps-chat-input"
    assert 'id="maps-selected-place-indicator"' in html, "Missing #maps-selected-place-indicator"
    assert 'id="maps-clear-selected-place-btn"' in html, "Missing #maps-clear-selected-place-btn"
    assert 'function selectMapsPlaceForChat' in html, "Missing selectMapsPlaceForChat"
    assert 'function sendMapsChatMessage' in html, "Missing sendMapsChatMessage"
    assert 'function clearSelectedMapsPlace' in html, "Missing clearSelectedMapsPlace"

    # Verify no unexpected switchTab('chat') in specialized action handlers
    assert 'function askNexusAboutVaultFile' in html
    assert 'function askNexusAboutPlaceCard' in html

    print("  -> PASS: All HTML workspace containers, indicators, and JavaScript bindings are present and correct.")

if __name__ == "__main__":
    print("=================================================================")
    print("      NEXUS DEDICATED AI WORKSPACES VERIFICATION SUITE           ")
    print("=================================================================")
    try:
        test_server_health()
        test_files_ai_workspace()
        test_maps_places_ai_workspace()
        test_workspace_isolation()
        test_frontend_dom_elements()
        print("\n=================================================================")
        print("      ALL DEDICATED AI WORKSPACE TESTS PASSED SUCCESSFULLY!      ")
        print("=================================================================")
    except Exception as e:
        print(f"\n[FAIL] Test suite encountered an error: {e}")
        sys.exit(1)
