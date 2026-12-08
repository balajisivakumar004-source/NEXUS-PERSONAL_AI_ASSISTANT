import threading
from typing import Optional, List, Dict, Any

class ConversationMemory:
    """
    Production Session-Isolated, Thread-Safe In-Memory Turn Store.
    Guarantees that concurrent requests cannot mutate each other's session context
    or leak private conversation history across sessions.
    Supports request-scoped tagging and atomic rollback for in-flight/provisional turns.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self._sessions: Dict[str, List[Dict[str, Any]]] = {}
        self._local = threading.local()

    def set_session(self, session_id: Optional[str], request_id: Optional[str] = None):
        sid = str(session_id or "default_session")
        self._local.session_id = sid
        self._local.request_id = str(request_id) if request_id else None
        with self._lock:
            if sid not in self._sessions:
                self._sessions[sid] = []

    def set_request_id(self, request_id: Optional[str]):
        self._local.request_id = str(request_id) if request_id else None

    def get_request_id(self) -> Optional[str]:
        return getattr(self._local, "request_id", None)

    def clear_thread_local(self):
        self._local.session_id = None
        self._local.request_id = None

    def _get_active_session_id(self, explicit_session_id: Optional[str] = None) -> str:
        if explicit_session_id:
            return str(explicit_session_id)
        return getattr(self._local, "session_id", "default_session") or "default_session"

    def add_message(self, role: str, content: Any, session_id: Optional[str] = None, request_id: Optional[str] = None):
        if not content or not str(content).strip():
            return
        sid = self._get_active_session_id(session_id)
        req_id = request_id or getattr(self._local, "request_id", None)
        entry = {
            "role": role,
            "content": str(content).strip()
        }
        if req_id:
            entry["_request_id"] = req_id

        with self._lock:
            if sid not in self._sessions:
                self._sessions[sid] = []
            self._sessions[sid].append(entry)
            if len(self._sessions[sid]) > 15:
                self._sessions[sid].pop(0)

    def rollback_request(self, request_id: str, session_id: Optional[str] = None) -> int:
        """
        Atomically purges all messages tagged with `request_id` from the specified session
        (or across all sessions if session_id is omitted). Returns number of evicted turns.
        """
        if not request_id:
            return 0
        evicted = 0
        with self._lock:
            target_sessions = [session_id] if session_id else list(self._sessions.keys())
            for sid in target_sessions:
                if sid in self._sessions:
                    before_len = len(self._sessions[sid])
                    self._sessions[sid] = [
                        m for m in self._sessions[sid]
                        if m.get("_request_id") != request_id
                    ]
                    evicted += (before_len - len(self._sessions[sid]))
        return evicted

    def get_history(self, session_id: Optional[str] = None, include_metadata: bool = False) -> List[Dict[str, Any]]:
        """
        Returns conversation history for session. By default, strips internal metadata keys
        (such as _request_id) to maintain byte-clean compatibility with LLM model prompts.
        """
        sid = self._get_active_session_id(session_id)
        with self._lock:
            if sid in self._sessions:
                history = []
                for m in self._sessions[sid]:
                    if include_metadata:
                        history.append(dict(m))
                    else:
                        history.append({
                            "role": m.get("role", "user"),
                            "content": m.get("content", "")
                        })
                return history
            return []

    def clear(self, session_id: Optional[str] = None):
        with self._lock:
            target_id = session_id or self._get_active_session_id()
            if target_id:
                sid = str(target_id)
                self._sessions[sid] = []
            else:
                self._sessions = {}

    def clear_all(self):
        """Explicitly clear all sessions across all threads (e.g., test fixtures)."""
        with self._lock:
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
