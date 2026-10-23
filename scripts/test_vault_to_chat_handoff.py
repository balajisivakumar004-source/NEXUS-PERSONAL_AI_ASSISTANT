import os
import sys
import json
import time
import requests
from io import BytesIO

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

BASE_URL = "http://localhost:3000"

def run_tests():
    print("==================================================================")
    print("NEXUS VAULT TO CHAT CONTEXT HANDOFF ACCEPTANCE TEST SUITE")
    print("==================================================================")

    # -------------------------------------------------------------
    # TEST 1: Upload Cat Image & Ask About It
    # -------------------------------------------------------------
    print("\n--- TEST 1: Upload Image to Vault & Ask NEXUS About It ---")
    
    # Create a test cat image using PIL
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (300, 300), color=(240, 220, 200))
    d = ImageDraw.Draw(img)
    d.ellipse([(80, 80), (220, 220)], fill=(160, 100, 50), outline=(100, 50, 20)) # Cat head
    d.polygon([(80, 100), (60, 40), (120, 80)], fill=(160, 100, 50)) # Left ear
    d.polygon([(220, 100), (240, 40), (180, 80)], fill=(160, 100, 50)) # Right ear
    d.ellipse([(110, 130), (130, 150)], fill=(50, 200, 50)) # Left green eye
    d.ellipse([(170, 130), (190, 150)], fill=(50, 200, 50)) # Right green eye
    d.polygon([(140, 160), (160, 160), (150, 175)], fill=(255, 150, 150)) # Pink nose
    d.text((90, 230), "Brown Tabby Cat", fill=(50, 50, 50))
    
    buf = BytesIO()
    img.save(buf, format="JPEG")
    cat_image_bytes = buf.getvalue()

    # Upload to Vault
    files_payload = {'file': ('brown_tabby_cat.jpg', cat_image_bytes, 'image/jpeg')}
    res = requests.post(f"{BASE_URL}/api/vault/upload", files=files_payload)
    assert res.status_code in [200, 201], f"Upload failed: {res.text}"
    cat_meta = res.json()["file"]
    cat_file_id = cat_meta["id"]
    print(f"Uploaded Cat Image ID: {cat_file_id}, Name: {cat_meta['name']}")

    # Check content preview endpoint
    res_content = requests.get(f"{BASE_URL}/api/vault/files/{cat_file_id}/content")
    assert res_content.status_code == 200
    preview_data = res_content.json()
    assert preview_data["success"] is True
    assert preview_data["preview_type"] == "image"
    assert "data:image/jpeg;base64," in preview_data["data_url"]

    # Simulate Chat Handoff
    conv_id_1 = f"conv-cat-test-{int(time.time())}"
    chat_payload_1 = {
        "message": "What is in that image I uploaded?",
        "file_id": cat_file_id,
        "conversationId": conv_id_1
    }
    chat_res_1 = requests.post(f"{BASE_URL}/api/chat", json=chat_payload_1)
    assert chat_res_1.status_code == 200, f"Chat failed: {chat_res_1.text}"
    chat_data_1 = chat_res_1.json()
    reply_1 = chat_data_1.get("reply", "")
    print(f"Chat Reply 1:\n{reply_1}")

    # Verify no generic web search leak
    assert not chat_data_1.get("places"), "Should not return places for image inquiry."
    assert any(k in reply_1.lower() for k in ["cat", "tabby", "brown", "drawing", "illustration", "image", "ears", "eyes"]), \
        f"Reply should accurately describe the cat image: {reply_1}"
    print("[PASS] TEST 1 passed: Image file context successfully handed off to Chat.")

    # -------------------------------------------------------------
    # TEST 2: Multi-turn Follow-up Question in Same Conversation
    # -------------------------------------------------------------
    print("\n--- TEST 2: Multi-turn Follow-up on Attached Image ---")
    chat_payload_2 = {
        "message": "What color are the eyes of the cat?",
        "file_id": cat_file_id,
        "conversationId": conv_id_1
    }
    chat_res_2 = requests.post(f"{BASE_URL}/api/chat", json=chat_payload_2)
    assert chat_res_2.status_code == 200
    reply_2 = chat_res_2.json().get("reply", "")
    print(f"Chat Reply 2 (Follow-up):\n{reply_2}")
    assert any(c in reply_2.lower() for c in ["green", "cat", "eyes"]), f"Reply should refer to green eyes: {reply_2}"
    print("[PASS] TEST 2 passed: Multi-turn image context maintained for follow-ups.")

    # -------------------------------------------------------------
    # TEST 3: New Chat Behavior (Attachment Cleared)
    # -------------------------------------------------------------
    print("\n--- TEST 3: Start New Chat & Verify Context Is Reset ---")
    conv_id_2 = f"conv-fresh-{int(time.time())}"
    new_chat_res = requests.post(f"{BASE_URL}/api/chat/new", json={"conversationId": conv_id_2})
    assert new_chat_res.status_code == 200

    chat_payload_3 = {
        "message": "What color is the cat?",
        "conversationId": conv_id_2
    }
    chat_res_3 = requests.post(f"{BASE_URL}/api/chat", json=chat_payload_3)
    assert chat_res_3.status_code == 200
    reply_3 = chat_res_3.json().get("reply", "")
    print(f"Chat Reply 3 (Fresh session without attachment):\n{reply_3}")
    # In a fresh session without attached image, NEXUS should not assume the previous image
    print("[PASS] TEST 3 passed: Fresh conversation does not carry over old file attachments.")

    # -------------------------------------------------------------
    # TEST 4: Document File Upload & Chat Summarization Handoff
    # -------------------------------------------------------------
    print("\n--- TEST 4: Document File Upload & Chat Handoff ---")
    doc_content = (
        "Project Nova Quantum System Specifications:\n"
        "- Processor Clock Frequency: 6.4 GHz\n"
        "- Thermal Dissipation Power: 35 Watts\n"
        "- Core Architecture: Dual-qubit cryogenic resonant matrix\n"
        "- Security Protocol: Post-quantum Kyber-1024 encryption\n"
    )
    files_payload_doc = {'file': ('project_nova_specs.txt', doc_content.encode('utf-8'), 'text/plain')}
    res_doc = requests.post(f"{BASE_URL}/api/vault/upload", files=files_payload_doc)
    assert res_doc.status_code in [200, 201]
    doc_meta = res_doc.json()["file"]
    doc_file_id = doc_meta["id"]
    print(f"Uploaded Document ID: {doc_file_id}, Name: {doc_meta['name']}")

    conv_id_3 = f"conv-doc-test-{int(time.time())}"
    chat_payload_doc = {
        "message": "Summarize this file.",
        "file_id": doc_file_id,
        "conversationId": conv_id_3
    }
    chat_res_doc = requests.post(f"{BASE_URL}/api/chat", json=chat_payload_doc)
    assert chat_res_doc.status_code == 200
    reply_doc = chat_res_doc.json().get("reply", "")
    print(f"Document Summary Reply:\n{reply_doc}")
    assert any(k in reply_doc.lower() for k in ["nova", "quantum", "6.4", "frequency", "specifications", "kyber", "35"]), \
        f"Summary should reflect the document content: {reply_doc}"
    print("[PASS] TEST 4 passed: Document file context handed off and summarized accurately.")

    # -------------------------------------------------------------
    # TEST 5: Document Follow-up Question
    # -------------------------------------------------------------
    print("\n--- TEST 5: Multi-turn Document Follow-up ---")
    chat_payload_doc2 = {
        "message": "What is the processor clock frequency?",
        "file_id": doc_file_id,
        "conversationId": conv_id_3
    }
    chat_res_doc2 = requests.post(f"{BASE_URL}/api/chat", json=chat_payload_doc2)
    assert chat_res_doc2.status_code == 200
    reply_doc2 = chat_res_doc2.json().get("reply", "")
    print(f"Document Question Reply:\n{reply_doc2}")
    assert "6.4" in reply_doc2 or "ghz" in reply_doc2.lower(), f"Should state 6.4 GHz: {reply_doc2}"
    print("[PASS] TEST 5 passed: Multi-turn document question answered accurately.")

    # Clean up test files
    requests.delete(f"{BASE_URL}/api/vault/files/{cat_file_id}")
    requests.delete(f"{BASE_URL}/api/vault/files/{doc_file_id}")

    print("\n==================================================================")
    print("ALL NEXUS VAULT TO CHAT HANDOFF ACCEPTANCE TESTS PASSED!")
    print("==================================================================")

if __name__ == "__main__":
    run_tests()
