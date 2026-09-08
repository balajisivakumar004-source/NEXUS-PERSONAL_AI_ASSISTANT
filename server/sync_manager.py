import os
import json
import time
import random
import string

CONVERSATIONS_FILE = os.path.join(os.path.dirname(__file__), '../data/conversations.json')

def load_conversations():
    if not os.path.exists(CONVERSATIONS_FILE):
        default_data = {
            "default_session": {
                "id": "default_session",
                "updated_at": int(time.time() * 1000),
                "messages": []
            }
        }
        os.makedirs(os.path.dirname(CONVERSATIONS_FILE), exist_ok=True)
        with open(CONVERSATIONS_FILE, 'w', encoding='utf-8') as f:
            json.dump(default_data, f, indent=4)
        return default_data
    try:
        with open(CONVERSATIONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"[sync_manager] Failed to parse conversations: {e}")
        return {}

def save_conversations(data):
    try:
        os.makedirs(os.path.dirname(CONVERSATIONS_FILE), exist_ok=True)
        with open(CONVERSATIONS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"[sync_manager] Failed to save conversations: {e}")

def get_session_history(session_id="default_session"):
    data = load_conversations()
    if session_id not in data:
        data[session_id] = {
            "id": session_id,
            "updated_at": int(time.time() * 1000),
            "messages": []
        }
        save_conversations(data)
    return data[session_id].get("messages", [])

def append_message(role, content, message_id=None, timestamp=None, device="pc", session_id="default_session", message_type="text"):
    data = load_conversations()
    if session_id not in data:
        data[session_id] = {
            "id": session_id,
            "updated_at": int(time.time() * 1000),
            "messages": []
        }

    messages = data[session_id].get("messages", [])
    
    if not message_id:
        random_suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=9))
        m_id = f"msg-{int(time.time() * 1000)}-{random_suffix}"
    else:
        m_id = message_id

    m_time = timestamp if timestamp is not None else int(time.time() * 1000)

    # Prevent duplicate messages
    if any(m.get("message_id") == m_id or m.get("id") == m_id for m in messages):
        return False

    messages.append({
        "conversation_id": session_id,
        "message_id": m_id,
        "user_id": "authenticated_user",
        "device_id": device,
        "sender": role,
        "message_content": content,
        "timestamp": m_time,
        "message_type": message_type,
        "sync_status": "synced",
        "id": m_id,
        "role": role,
        "content": content,
        "device": device
    })

    messages.sort(key=lambda x: x.get("timestamp", 0))

    data[session_id]["updated_at"] = int(time.time() * 1000)
    save_conversations(data)
    return True

def clear_session(session_id="default_session"):
    data = load_conversations()
    if session_id in data:
        data[session_id]["messages"] = []
        data[session_id]["updated_at"] = int(time.time() * 1000)
        save_conversations(data)

def delete_session(session_id):
    data = load_conversations()
    if session_id in data:
        del data[session_id]
        save_conversations(data)
        return True
    return False
