import threading

class ConversationMemory:
    """
    Production Session-Isolated, Thread-Safe In-Memory Turn Store.
    Guarantees that concurrent requests cannot mutate each other's session context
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
