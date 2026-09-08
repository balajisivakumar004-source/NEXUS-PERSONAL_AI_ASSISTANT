import os
import sys
import json
import time
import requests
from flask import Flask, request, jsonify, send_from_directory, Response, stream_with_context
from flask_cors import CORS

# Add root directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import sync_manager

app = Flask(__name__, static_folder=os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
CORS(app)

ENV_PATH = os.path.join(os.path.dirname(__file__), '../.env')
if os.path.exists(ENV_PATH):
    try:
        with open(ENV_PATH, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    if k.strip() not in os.environ or not os.environ[k.strip()]:
                        os.environ[k.strip()] = v.strip()
    except Exception as e:
        print(f"[server.py] Error loading .env: {e}")

PORT = int(os.environ.get("PORT", 3000))

last_companion_active_time = 0

def check_companion_auth():
    auth_header = request.headers.get('Authorization', '')
    if not auth_header or not auth_header.startswith('Bearer '):
        return False, jsonify({"error": "Unauthorized: Missing or invalid token"}), 401
    
    token = auth_header.split('Bearer ')[1].strip()
    trusted_file = os.path.join(os.path.dirname(__file__), '../data/trusted_phones.json')
    if not os.path.exists(trusted_file):
        return False, jsonify({"error": "Unauthorized: No trusted devices paired yet"}), 401

    try:
        with open(trusted_file, 'r', encoding='utf-8') as f:
            tokens = json.load(f)
            if token in tokens:
                global last_companion_active_time
                last_companion_active_time = int(time.time() * 1000)
                return True, None, 200
    except Exception as e:
        print(f"[server.py] Token auth check error: {e}")

    return False, jsonify({"error": "Unauthorized: Invalid token"}), 401


@app.route('/', methods=['GET'])
def index():
    hud_path = os.path.join(os.path.dirname(__file__), '../ultron_hud.html')
    if os.path.exists(hud_path):
        return send_from_directory(os.path.dirname(hud_path), 'ultron_hud.html')
    return "NEXUS Python Server Running", 200


@app.route('/<path:filename>', methods=['GET'])
def serve_static(filename):
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    file_path = os.path.join(root_dir, filename)
    if os.path.isfile(file_path):
        return send_from_directory(root_dir, filename)
    return "File Not Found", 404


@app.route('/api/status', methods=['GET'])
def get_status():
    global last_companion_active_time
    companion_connected = (int(time.time() * 1000) - last_companion_active_time) < 15000
    
    # Check ADB device status if available
    phone_connected = False
    model = "Unknown Device"
    try:
        import subprocess
        res = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=3)
        if "device" in res.stdout and len(res.stdout.strip().splitlines()) > 1:
            phone_connected = True
            model = "Android Device"
    except Exception:
        pass

    return jsonify({
        "phoneConnected": phone_connected,
        "companionConnected": companion_connected,
        "model": model,
        "status": "CONNECTED" if phone_connected else "DISCONNECTED",
        "error": None,
        "activeApp": "None",
        "mode": "CHAT",
        "ollamaOnline": True,
        "researchActive": False,
        "timestamp": int(time.time() * 1000)
    })


@app.route('/api/tavily/updates', methods=['GET', 'POST'])
def tavily_updates():
    try:
        data = request.json or {} if request.method == 'POST' else {}
        query = data.get("query") or request.args.get("query") or "latest technology world news updates"
        
        tavily_key = os.environ.get("TAVILY_API_KEY", "")
        if not tavily_key:
            return jsonify({"success": False, "error": "TAVILY_API_KEY is not set in .env"}), 400

        import urllib.request
        payload = {
            "api_key": tavily_key,
            "query": query,
            "search_depth": "basic",
            "include_answer": False,
            "max_results": 5
        }
        url = "https://api.tavily.com/search"
        req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as res:
            res_data = json.loads(res.read().decode('utf-8'))
            raw_results = res_data.get("results", [])
            updates = []
            for idx, r in enumerate(raw_results):
                content_snippet = r.get("content", "")
                if len(content_snippet) > 110:
                    content_snippet = content_snippet[:110] + "..."
                updates.append({
                    "id": f"upd-{int(time.time()*1000)}-{idx}",
                    "title": r.get("title", "Real-Time Update"),
                    "snippet": content_snippet,
                    "url": r.get("url", "#"),
                    "time": "Just now",
                    "timestamp": int(time.time() * 1000)
                })
            return jsonify({"success": True, "updates": updates})
    except Exception as e:
        print(f"[server.py] Tavily updates error: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/brain/config', methods=['GET'])
def get_brain_config():
    return jsonify({
        "tavilyApiKey": os.environ.get("TAVILY_API_KEY", ""),
        "ollamaHost": os.environ.get("OLLAMA_HOST", "localhost"),
        "ollamaPort": int(os.environ.get("OLLAMA_PORT", 11434)),
        "ollamaModel": os.environ.get("OLLAMA_MODEL", "qwen3:4b"),
        "llmProvider": os.environ.get("LLM_PROVIDER", "local"),
        "ollamaOnline": True
    })


@app.route('/api/brain/config', methods=['POST'])
def update_brain_config():
    try:
        data = request.json or {}
        tavily_api_key = data.get("tavilyApiKey")
        ollama_model = data.get("ollamaModel")
        llm_provider = data.get("llmProvider")

        env_content = ""
        if os.path.exists(ENV_PATH):
            with open(ENV_PATH, 'r', encoding='utf-8') as f:
                env_content = f.read()

        if tavily_api_key is not None:
            os.environ["TAVILY_API_KEY"] = tavily_api_key
            if "TAVILY_API_KEY=" in env_content:
                import re
                env_content = re.sub(r'TAVILY_API_KEY=.*', f'TAVILY_API_KEY={tavily_api_key}', env_content)
            else:
                env_content += f"\nTAVILY_API_KEY={tavily_api_key}"

        if ollama_model is not None:
            os.environ["OLLAMA_MODEL"] = ollama_model
            if "OLLAMA_MODEL=" in env_content:
                import re
                env_content = re.sub(r'OLLAMA_MODEL=.*', f'OLLAMA_MODEL={ollama_model}', env_content)
            else:
                env_content += f"\nOLLAMA_MODEL={ollama_model}"

        if llm_provider is not None:
            os.environ["LLM_PROVIDER"] = llm_provider
            if "LLM_PROVIDER=" in env_content:
                import re
                env_content = re.sub(r'LLM_PROVIDER=.*', f'LLM_PROVIDER={llm_provider}', env_content)
            else:
                env_content += f"\nLLM_PROVIDER={llm_provider}"

        with open(ENV_PATH, 'w', encoding='utf-8') as f:
            f.write(env_content)

        return jsonify({"success": True, "message": "AI Brain & Tavily API settings updated successfully."})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/ultron', methods=['POST'])
@app.route('/api/chat', methods=['POST'])
def process_chat():
    try:
        data = request.json or {}
        message = data.get("message", "")
        stream = data.get("stream", False)
        
        if not message:
            return jsonify({"error": "Missing message parameter."}), 400

        user_msg_id = f"msg-user-{int(time.time() * 1000)}"
        sync_manager.append_message("user", message, user_msg_id, int(time.time() * 1000), "pc")

        try:
            from core.ultron_core import UltronCore
            engine = UltronCore()
            result = engine.process_message(message)
            reply_text = result.get("reply", "Yes sir, tell me.")
            action = result.get("action")
            routing_result = result.get("routingResult")
        except Exception as e:
            print(f"[server.py] Engine process error: {e}")
            reply_text = f"Yes sir, tell me. (Received: {message})"
            action = None
            routing_result = None

        reply_id = f"msg-reply-{int(time.time() * 1000)}"
        sync_manager.append_message("assistant", reply_text, reply_id, int(time.time() * 1000), "pc")

        if stream:
            def generate():
                yield json.dumps({"type": "chunk", "text": reply_text}) + "\n"
                yield json.dumps({
                    "type": "final",
                    "reply": reply_text,
                    "action": action,
                    "status": "success",
                    "actionId": None,
                    "routingResult": routing_result
                }) + "\n"

            return Response(stream_with_context(generate()), mimetype="application/x-ndjson")

        return jsonify({
            "reply": reply_text,
            "action": action,
            "status": "success",
            "actionId": None,
            "routingResult": routing_result
        })
    except Exception as e:
        return jsonify({"error": str(e), "reply": "An error occurred."}), 500


# --- SYNC & COMPANION ENDPOINTS ---

@app.route('/api/sync/ping', methods=['GET'])
def sync_ping():
    authorized, err_resp, code = check_companion_auth()
    if not authorized:
        return err_resp, code
    return jsonify({"success": True, "status": "online"})


@app.route('/api/sync/verify-token', methods=['POST'])
def verify_token():
    data = request.json or {}
    token = data.get("token")
    if not token:
        return jsonify({"valid": False, "error": "Missing token"}), 400

    trusted_file = os.path.join(os.path.dirname(__file__), '../data/trusted_phones.json')
    if not os.path.exists(trusted_file):
        return jsonify({"valid": False})

    try:
        with open(trusted_file, 'r', encoding='utf-8') as f:
            tokens = json.load(f)
            if token in tokens:
                return jsonify({"valid": True})
    except Exception as e:
        print(f"[server.py] Token verify error: {e}")

    return jsonify({"valid": False})


@app.route('/api/sync/history', methods=['GET'])
@app.route('/api/chat/history', methods=['GET'])
def sync_history():
    session_id = request.args.get("sessionId", "default_session")
    history = sync_manager.get_session_history(session_id)
    return jsonify({"success": True, "history": history})


@app.route('/api/sync/conversations', methods=['GET'])
def sync_conversations():
    try:
        data = sync_manager.load_conversations()
        conversations = []
        for c in data.values():
            title = "New Conversation"
            msgs = c.get("messages", [])
            first_user = next((m for m in msgs if m.get("sender") == "user"), None)
            if first_user:
                t = first_user.get("content") or first_user.get("message_content") or "New Conversation"
                title = t[:30] + "..." if len(t) > 30 else t

            conversations.append({
                "id": c.get("id"),
                "title": title,
                "updated_at": c.get("updated_at", int(time.time() * 1000))
            })

        conversations.sort(key=lambda x: x["updated_at"], reverse=True)
        return jsonify({"success": True, "conversations": conversations})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/sync/conversation', methods=['DELETE'])
def delete_conversation():
    session_id = request.args.get("sessionId")
    if not session_id:
        return jsonify({"error": "Missing sessionId parameter"}), 400
    success = sync_manager.delete_session(session_id)
    return jsonify({"success": success})


@app.route('/api/chat/clear', methods=['POST'])
@app.route('/api/sync/new-session', methods=['POST'])
@app.route('/api/chat/new-session', methods=['POST'])
def clear_session_endpoint():
    sync_manager.clear_session("default_session")
    return jsonify({"success": True, "message": "Chat history cleared successfully."})


@app.route('/api/sync/message', methods=['POST'])
def sync_message():
    data = request.json or {}
    message = data.get("message", "")
    message_id = data.get("messageId")
    timestamp = data.get("timestamp")
    device = data.get("device", "phone")
    session_id = data.get("sessionId") or data.get("conversationId") or "default_session"

    if not message:
        return jsonify({"error": "Missing message."}), 400

    saved = sync_manager.append_message("user", message, message_id, timestamp, device, session_id)
    if not saved:
        return jsonify({"success": True, "reply": "Message already synced."})

    # Short circuit test query
    clean_msg = message.strip().lower()
    if clean_msg == "hello from ultron phone":
        reply = "Hello from Nexus PC"
        reply_id = f"msg-reply-{int(time.time() * 1000)}"
        sync_manager.append_message("assistant", reply, reply_id, int(time.time() * 1000), "pc", session_id)
        return jsonify({"success": True, "reply": reply, "status": "SUCCESS"})

    reply = f"NEXUS Python server received: {message}"
    reply_id = f"msg-reply-{int(time.time() * 1000)}"
    sync_manager.append_message("assistant", reply, reply_id, int(time.time() * 1000), "pc", session_id)

    return jsonify({"success": True, "reply": reply, "status": "SUCCESS"})


# --- SCHEDULER FORWARDING ENDPOINTS ---

def forward_to_scheduler_bridge(path, post_data):
    try:
        resp = requests.post(f"http://127.0.0.1:3001{path}", json=post_data, timeout=5)
        return jsonify(resp.json()), resp.status_code
    except Exception as e:
        return jsonify({"success": False, "reply": f"Bridge offline: {e}"}), 500


@app.route('/api/scheduler/list', methods=['GET', 'POST'])
def scheduler_list():
    return forward_to_scheduler_bridge("/scheduler/list", {})


@app.route('/api/scheduler/create', methods=['POST'])
def scheduler_create():
    return forward_to_scheduler_bridge("/scheduler/create", request.json or {})


@app.route('/api/scheduler/cancel', methods=['POST'])
def scheduler_cancel():
    return forward_to_scheduler_bridge("/scheduler/cancel", request.json or {})


@app.route('/api/scheduler/edit', methods=['POST'])
def scheduler_edit():
    return forward_to_scheduler_bridge("/scheduler/edit", request.json or {})


@app.route('/api/scheduler/notified', methods=['POST'])
def scheduler_notified():
    return forward_to_scheduler_bridge("/scheduler/notified", request.json or {})


@app.route('/api/scheduler/sync', methods=['POST'])
def scheduler_sync():
    return forward_to_scheduler_bridge("/scheduler/sync", request.json or {})


if __name__ == '__main__':
    print(f"[NEXUS Python Server] Starting Flask server on http://localhost:{PORT}")
    app.run(host='0.0.0.0', port=PORT, debug=False)
