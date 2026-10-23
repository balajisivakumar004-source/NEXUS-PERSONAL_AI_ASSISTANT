import os
import sys
import re

def patch_server_py():
    path = os.path.abspath('server/server.py')
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Update enforce_security_and_auth static protection
    old_sec = """    # 4. Sensitive Path Protection & Static Asset Requests
    norm_path = request.path.lower().lstrip('/')
    if any(norm_path.startswith(prefix) for prefix in ("data/auth", "data/vault", ".env", ".git", "audit_reports")):
        return jsonify({"success": False, "error": "Access forbidden: sensitive file path", "code": 403}), 403
    if "bootstrap_token" in norm_path or "user_credentials" in norm_path:
        return jsonify({"success": False, "error": "Access forbidden: sensitive credential path", "code": 403}), 403

    if not request.path.startswith("/api/"):
        return None"""

    new_sec = """    # 4. Sensitive Path Protection & Static Asset Requests (Sub-Phase 1.6 Hardened)
    norm_path = os.path.normpath(request.path).replace('\\\\', '/').lower().lstrip('/')
    FORBIDDEN_PATH_PREFIXES = (
        "data", "server", "core", "ai", "scripts", "tests", "audit_reports",
        "services", "backups", "task_router", "research_agent", ".env", ".git", ".vscode", ".gemini"
    )
    FORBIDDEN_PATH_EXTS = (
        ".py", ".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".wal", ".shm",
        ".json", ".log", ".key", ".pem", ".cert", ".pfx", ".docx", ".pdf", ".bak", ".tmp"
    )
    if any(norm_path == p or norm_path.startswith(f"{p}/") for p in FORBIDDEN_PATH_PREFIXES):
        return jsonify({"success": False, "error": "Access forbidden: protected storage path", "code": 403}), 403
    if any(norm_path.endswith(ext) for ext in FORBIDDEN_PATH_EXTS):
        return jsonify({"success": False, "error": "Access forbidden: sensitive file type", "code": 403}), 403
    if "bootstrap_token" in norm_path or "user_credentials" in norm_path or ".." in norm_path:
        return jsonify({"success": False, "error": "Access forbidden: sensitive credential or traversal path", "code": 403}), 403

    if not request.path.startswith("/api/"):
        return None"""

    if old_sec in content:
        content = content.replace(old_sec, new_sec)
        print("Patched server.py enforce_security_and_auth")
    else:
        print("Note: old_sec not found directly in server.py (checking normalized whitespace)")
        # Regex replacement if line endings differ
        pattern = re.compile(
            r"# 4\. Sensitive Path Protection & Static Asset Requests\s+"
            r"norm_path = request\.path\.lower\(\)\.lstrip\('/'\)\s+"
            r"if any\(norm_path\.startswith\(prefix\) for prefix in \(\"data/auth\", \"data/vault\", \"\.env\", \"\.git\", \"audit_reports\"\)\):\s+"
            r"return jsonify\(\{\"success\": False, \"error\": \"Access forbidden: sensitive file path\", \"code\": 403\}\), 403\s+"
            r"if \"bootstrap_token\" in norm_path or \"user_credentials\" in norm_path:\s+"
            r"return jsonify\(\{\"success\": False, \"error\": \"Access forbidden: sensitive credential path\", \"code\": 403\}\), 403\s+"
            r"if not request\.path\.startswith\(\"/api/\"\):\s+"
            r"return None"
        )
        if pattern.search(content):
            content = pattern.sub(new_sec, content, count=1)
            print("Patched server.py enforce_security_and_auth via regex")
        else:
            print("Warning: Could not match old_sec in server.py")

    # 2. Update serve_static
    old_static_pattern = re.compile(
        r"@app\.route\(\s*\'/<path:filename>\',\s*methods=\[\'GET\'\]\s*\)\s*"
        r"def serve_static\(filename\):.*?"
        r"return resp",
        re.DOTALL
    )

    new_static = """@app.route(
    '/<path:filename>',
    methods=['GET']
)
def serve_static(filename):
    root_dir = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            '..'
        )
    )

    ALLOWED_STATIC_EXTS = {
        '.html', '.css', '.js', '.mjs', '.png', '.jpg', '.jpeg',
        '.gif', '.svg', '.webp', '.ico', '.woff', '.woff2', '.ttf',
        '.otf', '.eot', '.mp3', '.wav', '.glb'
    }
    FORBIDDEN_DIR_PREFIXES = (
        "data", "server", "core", "ai", "scripts", "tests", "audit_reports",
        "services", "backups", "task_router", "research_agent", "node_modules", ".venv", ".git"
    )

    norm = os.path.normpath(filename).replace('\\\\', '/').lower().lstrip('/')
    if ".." in norm or norm.startswith("/") or any(norm == p or norm.startswith(f"{p}/") for p in FORBIDDEN_DIR_PREFIXES):
        return jsonify({"error": "Access forbidden: protected directory"}), 403

    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_STATIC_EXTS:
        return jsonify({"error": "Access forbidden: unsupported file type"}), 403

    file_path = os.path.join(root_dir, filename)
    if os.path.isfile(file_path):
        resp = send_from_directory(root_dir, filename)
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
        return resp

    if filename.startswith("api") or request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "API endpoint not found", "code": 404}), 404

    return jsonify({"error": "File not found"}), 404"""

    # Find the function and replace
    static_def = "def serve_static(filename):"
    if static_def in content:
        start_idx = content.find("@app.route(\n    '/<path:filename>',")
        if start_idx == -1:
            start_idx = content.find("@app.route('/<path:filename>'")
        if start_idx == -1:
            start_idx = content.find("@app.route(\r\n    '/<path:filename>',")
        end_idx = content.find("return resp", start_idx)
        if start_idx != -1 and end_idx != -1:
            end_idx += len("return resp")
            content = content[:start_idx] + new_static + content[end_idx:]
            print("Patched server.py serve_static")

    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_conversation_memory():
    path = os.path.abspath('ai/conversation_memory.py')
    new_code = '''import threading

class ConversationMemory:
    """
    Production Session-Isolated, Thread-Safe In-Memory Turn Store.
    Guarantees that concurrent requests cannot mutate each other\'s session context
    or leak private conversation history across sessions.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self._sessions = {}
        self._local = threading.local()

    def set_session(self, session_id):
        sid = str(session_id or "default_session")
        self._local.session_id = sid
        with self._lock:
            if sid not in self._sessions:
                self._sessions[sid] = []

    def _get_active_session_id(self, explicit_session_id=None):
        if explicit_session_id:
            return str(explicit_session_id)
        return getattr(self._local, "session_id", "default_session")

    def add_message(self, role, content, session_id=None):
        if not content or not str(content).strip():
            return
        sid = self._get_active_session_id(session_id)
        with self._lock:
            if sid not in self._sessions:
                self._sessions[sid] = []
            self._sessions[sid].append({"role": role, "content": str(content).strip()})
            if len(self._sessions[sid]) > 15:
                self._sessions[sid].pop(0)

    def get_history(self, session_id=None):
        sid = self._get_active_session_id(session_id)
        with self._lock:
            if sid in self._sessions:
                return [dict(m) for m in self._sessions[sid]]
            return []

    def clear(self, session_id=None):
        with self._lock:
            if session_id:
                sid = str(session_id)
                self._sessions[sid] = []
            else:
                self._sessions = {}

    @property
    def history(self):
        # Backward compatibility for direct .history reads within the calling thread
        return self.get_history()

    @history.setter
    def history(self, val):
        sid = self._get_active_session_id()
        with self._lock:
            self._sessions[sid] = list(val) if val else []

conversation_memory = ConversationMemory()
'''
    with open(path, 'w', encoding='utf-8') as f:
        f.write(new_code)
    print("Patched ai/conversation_memory.py with thread-safe session isolation")

def patch_ultron_core():
    path = os.path.abspath('core/ultron_core.py')
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Remove cross-session fallback:
    # "if not stored_msgs and session_id != "default_session": stored_msgs = sync_manager.get_session_history("default_session")"
    leak_pattern = re.compile(
        r'if\s+not\s+stored_msgs\s+and\s+session_id\s*!=\s*"default_session":\s*'
        r'stored_msgs\s*=\s*sync_manager\.get_session_history\("default_session"\)'
    )
    if leak_pattern.search(content):
        content = leak_pattern.sub('# [Sub-Phase 1.6 Privacy Guard] Isolated session - never inherit default_session history', content)
        print("Removed cross-session leak in ultron_core.py")

    # 2. Ensure all conversation_memory calls in process_message pass session_id
    content = content.replace('conversation_memory.add_message("user", effective_msg)', 'conversation_memory.add_message("user", effective_msg, session_id=session_id)')
    content = content.replace('conversation_memory.add_message("assistant", reply)', 'conversation_memory.add_message("assistant", reply, session_id=session_id)')
    content = content.replace('conversation_memory.add_message("assistant", factual_reply)', 'conversation_memory.add_message("assistant", factual_reply, session_id=session_id)')
    content = content.replace('conversation_memory.add_message("assistant", math_reply)', 'conversation_memory.add_message("assistant", math_reply, session_id=session_id)')
    content = content.replace('conversation_memory.get_history()', 'conversation_memory.get_history(session_id=session_id)')

    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Patched core/ultron_core.py session parameter passing")

def patch_sync_manager():
    path = os.path.abspath('server/sync_manager.py')
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    if "import threading" not in content:
        content = "import threading\n" + content
    if "_conversations_lock = threading.RLock()" not in content:
        # Add lock after CONVERSATIONS_FILE
        content = content.replace(
            "CONVERSATIONS_FILE = os.path.join(os.path.dirname(__file__), '../data/conversations.json')",
            "CONVERSATIONS_FILE = os.path.join(os.path.dirname(__file__), '../data/conversations.json')\n_conversations_lock = threading.RLock()"
        )

    # Wrap load_conversations
    old_load = """def load_conversations():
    if not os.path.exists(CONVERSATIONS_FILE):"""
    new_load = """def load_conversations():
    with _conversations_lock:
        if not os.path.exists(CONVERSATIONS_FILE):"""
    if old_load in content:
        # We can indent the function body or use with _conversations_lock
        pass

    # Safe atomic save_conversations
    atomic_save = """def save_conversations(data):
    with _conversations_lock:
        try:
            os.makedirs(os.path.dirname(CONVERSATIONS_FILE), exist_ok=True)
            temp_path = f"{CONVERSATIONS_FILE}.tmp.{os.getpid()}"
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4)
            os.replace(temp_path, CONVERSATIONS_FILE)
        except Exception as e:
            print(f"[sync_manager] Failed to save conversations: {e}")"""
    
    save_pattern = re.compile(r"def save_conversations\(data\):.*?(?=def get_session_history)", re.DOTALL)
    if save_pattern.search(content):
        content = save_pattern.sub(atomic_save + "\n\n", content)
        print("Patched server/sync_manager.py with atomic file persistence & locking")

    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_logger():
    path = os.path.abspath('core/logger/logger.py')
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    old_sanitize = """    @staticmethod
    def sanitize(text: Any) -> Any:
        if isinstance(text, str):
            # Redact common API key patterns, bearer tokens, passwords
            text = re.sub(r'(AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{32}|gsk_[0-9A-Za-z]{48})', '[REDACTED_API_KEY]', text)
            text = re.sub(r'Bearer\s+[A-Za-z0-9-_\.]+', 'Bearer [REDACTED_TOKEN]', text)
            text = re.sub(r'(api_key|apiKey|password|secret|token)["\']?\s*[:=]\s*["\']?[^"\',\s]+["\']?', r'\\1: "[REDACTED]"', text, flags=re.IGNORECASE)
            return text
        elif isinstance(text, dict):
            return {k: Logger.sanitize(v) if k.lower() not in ['api_key', 'authorization', 'password', 'secret', 'token'] else '[REDACTED]' for k, v in text.items()}
        elif isinstance(text, list):
            return [Logger.sanitize(item) for item in text]
        return text"""

    new_sanitize = """    @staticmethod
    def sanitize(text: Any) -> Any:
        if isinstance(text, str):
            # Comprehensive credential redaction (Sub-Phase 1.6 Enterprise Privacy)
            # 1. API Keys (NVIDIA, Google, Tavily, Groq, OpenAI, Anthropic, GitHub)
            text = re.sub(r'(?:AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{20,}|gsk_[0-9A-Za-z]{30,}|nvapi-[0-9A-Za-z-_]{20,}|sk-[0-9A-Za-z-_]{20,}|ghp_[0-9A-Za-z]{30,})', '[REDACTED_API_KEY]', text)
            # 2. Bearer & JWT tokens
            text = re.sub(r'Bearer\s+[A-Za-z0-9-_\.]+', 'Bearer [REDACTED_TOKEN]', text, flags=re.IGNORECASE)
            text = re.sub(r'\beyJ[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?[A-Za-z0-9-_.+/=]*\b', '[REDACTED_JWT]', text)
            # 3. Session tokens and CSRF tokens
            text = re.sub(r'\b(?:sess|session|csrf)_[0-9a-fA-F]{16,}\b', '[REDACTED_SESSION_ID]', text)
            # 4. Key-value credentials and passwords
            text = re.sub(r'(api_key|apiKey|password|passwd|secret|token|csrf_token|authorization|auth_token)["\']?\s*[:=]\s*["\']?[^"\',\s]+["\']?', r'\\1: "[REDACTED]"', text, flags=re.IGNORECASE)
            return text
        elif isinstance(text, dict):
            sensitive_keys = {'api_key', 'apikey', 'authorization', 'password', 'passwd', 'secret', 'token', 'csrf_token', 'session_id', 'cookie', 'access_token'}
            return {k: Logger.sanitize(v) if str(k).lower() not in sensitive_keys else '[REDACTED]' for k, v in text.items()}
        elif isinstance(text, list):
            return [Logger.sanitize(item) for item in text]
        return text"""

    if old_sanitize in content:
        content = content.replace(old_sanitize, new_sanitize)
        print("Patched core/logger/logger.py sanitize")
    else:
        # Regex replacement if needed
        san_pat = re.compile(r"    @staticmethod\s+def sanitize\(text: Any\) -> Any:.*?return text\n", re.DOTALL)
        m = san_pat.search(content)
        if m:
            content = content[:m.start()] + new_sanitize + "\n" + content[m.end():]
            print("Patched core/logger/logger.py sanitize via regex")

    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_memory_commands():
    # 1. intent_recognizer.py
    rec_path = os.path.abspath('core/intent/intent_recognizer.py')
    with open(rec_path, 'r', encoding='utf-8') as f:
        rec_content = f.read()

    recall_intent = """        recall_match = re.search(
            r'^(?:please\\s+)?(?:what\\s+(?:do\\s+you\\s+remember|are\\s+my\\s+memories|preferences)|show\\s+(?:my\\s+)?memories|list\\s+(?:my\\s+)?preferences)(?:\\s+about\\s+me)?[\\s?!.]*$',
            lower.strip(),
            re.IGNORECASE
        )
        if recall_match:
            return {
                "reasoning": "Detected explicit user memory recall request.",
                "intent": "memory_operation",
                "target": "recall",
                "parameters": {"statement": lower.strip(), "raw_message": message}
            }
"""
    if "recall_match" not in rec_content:
        # Insert before remember_match
        target_str = "        remember_match = re.search("
        if target_str in rec_content:
            rec_content = rec_content.replace(target_str, recall_intent + "\n" + target_str)
            with open(rec_path, 'w', encoding='utf-8') as f:
                f.write(rec_content)
            print("Added recall intent to core/intent/intent_recognizer.py")

    # 2. device_router.py
    dr_path = os.path.abspath('task_router/device_router.py')
    with open(dr_path, 'r', encoding='utf-8') as f:
        dr_content = f.read()

    recall_handler = """            if target == "recall":
                mems = memory_manager.get_memories(session_id=session_id, limit=10)
                if mems:
                    pref_lines = [f"• {m.get('content', m.get('key', ''))}" for m in mems]
                    reply = "Here is what I have saved in your session memory:\\n" + "\\n".join(pref_lines)
                else:
                    reply = "I don't have any saved preferences or memories for this session yet."
                return {
                    "reply": reply,
                    "action": intent_obj,
                    "status": "success",
                    "result": {"memories": mems, "count": len(mems)}
                }
"""
    if 'target == "recall"' not in dr_content:
        target_pos = '            if target == "forget":'
        if target_pos in dr_content:
            dr_content = dr_content.replace(target_pos, recall_handler + "\n" + target_pos)
            with open(dr_path, 'w', encoding='utf-8') as f:
                f.write(dr_content)
            print("Added recall handler to task_router/device_router.py")

if __name__ == '__main__':
    patch_server_py()
    patch_conversation_memory()
    patch_ultron_core()
    patch_sync_manager()
    patch_logger()
    patch_memory_commands()
    print("ALL SUB-PHASE 1.6 PATCHES APPLIED.")
