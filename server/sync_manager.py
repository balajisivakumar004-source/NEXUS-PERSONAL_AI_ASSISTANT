import threading
import os
import json
import time
import random
import string
import uuid
import copy
from typing import Dict, Any, Optional, Tuple, List

CONVERSATIONS_FILE = os.path.join(os.path.dirname(__file__), '../data/conversations.json')

def get_conversations_file():
    from core.config.test_isolation import resolve_path_for_mode
    return str(
        resolve_path_for_mode(
            CONVERSATIONS_FILE,
            "conversations.json",
            "NEXUS_CONVERSATIONS_FILE",
            auxiliary_suffixes=(".lock", ".tmp"),
        )
    )

class _CrossProcessFileLock:
    """
    A re-entrant cross-thread and cross-process file lock.
    Uses threading.RLock for thread safety within a process,
    and OS file locking (msvcrt on Windows, fcntl on POSIX) for safety across processes.
    Tracks depth via threading.local to provide complete re-entrancy without OS lock contention.
    """
    def __init__(self):
        self._thread_lock = threading.RLock()
        self._local = threading.local()

    def _get_lock_path(self):
        return f"{get_conversations_file()}.lock"

    def __enter__(self):
        self._thread_lock.acquire()
        depth = getattr(self._local, 'depth', 0)
        if depth == 0:
            lock_path = self._get_lock_path()
            os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
            self._local.fd = os.open(lock_path, os.O_RDWR | os.O_CREAT)
            if os.name == 'nt':
                import msvcrt
                start_time = time.time()
                locked = False
                while time.time() - start_time < 10.0:
                    try:
                        os.lseek(self._local.fd, 0, os.SEEK_SET)
                        msvcrt.locking(self._local.fd, msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except (BlockingIOError, OSError):
                        time.sleep(0.002)
                if not locked:
                    os.lseek(self._local.fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._local.fd, msvcrt.LK_LOCK, 1)
            else:
                try:
                    import fcntl
                    fcntl.flock(self._local.fd, fcntl.LOCK_EX)
                except ImportError:
                    pass
        self._local.depth = depth + 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            depth = getattr(self._local, 'depth', 1) - 1
            self._local.depth = depth
            if depth == 0:
                fd = getattr(self._local, 'fd', None)
                if fd is not None:
                    try:
                        if os.name == 'nt':
                            import msvcrt
                            os.lseek(fd, 0, os.SEEK_SET)
                            try:
                                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                            except Exception:
                                pass
                        else:
                            try:
                                import fcntl
                                fcntl.flock(fd, fcntl.LOCK_UN)
                            except ImportError:
                                pass
                        os.close(fd)
                    except Exception:
                        pass
                    self._local.fd = None
        finally:
            self._thread_lock.release()

_conversations_lock = _CrossProcessFileLock()

_cache_lock = threading.Lock()
_cached_target_file = None
_cached_mtime = 0.0
_cached_size = -1
_cached_data = None

def load_conversations() -> Dict[str, Any]:
    global _cached_target_file, _cached_mtime, _cached_size, _cached_data
    with _conversations_lock:
        target_file = get_conversations_file()
        if not os.path.exists(target_file):
            default_data = {
                "default_session": {
                    "id": "default_session",
                    "updated_at": int(time.time() * 1000),
                    "messages": []
                },
                "__tombstones__": {}
            }
            os.makedirs(os.path.dirname(os.path.abspath(target_file)), exist_ok=True)
            save_conversations(default_data)
            return default_data
        try:
            st = os.stat(target_file)
            with _cache_lock:
                if (
                    _cached_target_file == target_file
                    and _cached_mtime == st.st_mtime
                    and _cached_size == st.st_size
                    and _cached_data is not None
                ):
                    return copy.deepcopy(_cached_data)

            with open(target_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            if "__tombstones__" not in data:
                data["__tombstones__"] = {}

            with _cache_lock:
                _cached_target_file = target_file
                _cached_mtime = st.st_mtime
                _cached_size = st.st_size
                _cached_data = data

            return copy.deepcopy(data)
        except Exception as e:
            print(f"[sync_manager] Failed to parse conversations: {e}")
            return {"__tombstones__": {}}

def save_conversations(data: Dict[str, Any]) -> bool:
    """
    D1: Propagates persistence and fsync failures truthfully.
    Guarantees atomic temp-file replace and flushes buffers before rename.
    Returns True only upon verified durability; returns False on write or replace failure.
    """
    global _cached_target_file, _cached_mtime, _cached_size, _cached_data
    with _conversations_lock:
        target_file = get_conversations_file()
        temp_path = None
        try:
            os.makedirs(os.path.dirname(os.path.abspath(target_file)), exist_ok=True)
            temp_path = f"{target_file}.tmp.{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex}"
            payload = json.dumps(data, indent=4)
            with open(temp_path, 'w', encoding='utf-8') as f:
                f.write(payload)
                f.flush()
                # Do NOT swallow fsync errors
                os.fsync(f.fileno())

            os.replace(temp_path, target_file)
            temp_path = None

            try:
                st = os.stat(target_file)
                with _cache_lock:
                    _cached_target_file = target_file
                    _cached_mtime = st.st_mtime
                    _cached_size = st.st_size
                    _cached_data = copy.deepcopy(data)
            except Exception:
                pass

            return True
        except Exception as e:
            print(f"[sync_manager] Failed to save conversations: {e}")
            return False
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass

def get_session_owner(session_id: str = "default_session") -> Optional[str]:
    """Returns the bound owner username for a session, or None."""
    if session_id.startswith("__"):
        return None
    with _conversations_lock:
        data = load_conversations()
        if session_id in data and isinstance(data[session_id], dict):
            return data[session_id].get("owner")
        return None

def is_tombstoned(session_id: str) -> bool:
    """Checks if a session ID has been deleted and recorded in tombstones."""
    with _conversations_lock:
        data = load_conversations()
        return session_id in data.get("__tombstones__", {})

def get_tombstones() -> Dict[str, Any]:
    """Returns a copy of all persistent tombstones."""
    with _conversations_lock:
        data = load_conversations()
        return copy.deepcopy(data.get("__tombstones__", {}))

def check_session_access(
    session_id: str = "default_session",
    principal: Optional[str] = None,
    is_admin: bool = False
) -> Tuple[bool, bool]:
    """
    Checks if a principal is authorized to access a session.
    Returns (exists: bool, authorized: bool).
    Rejects tombstoned sessions (exists=False, authorized=False).
    Under Strategy A (Quarantine), legacy unowned sessions (owner: None) are
    accessible only to authenticated administrators.
    """
    if session_id.startswith("__"):
        return False, False

    with _conversations_lock:
        data = load_conversations()
        if session_id in data.get("__tombstones__", {}):
            return False, False

        if session_id not in data or not isinstance(data[session_id], dict):
            return False, False

        if not is_admin:
            if not principal:
                return True, False
            owner = data[session_id].get("owner")
            if owner is not None and owner == principal:
                return True, True
            return True, False

        return True, True

def get_session_history(
    session_id: str = "default_session",
    principal: Optional[str] = None,
    is_admin: bool = False
) -> Optional[List[Dict[str, Any]]]:
    """
    Returns session messages. If principal is provided, enforces tenant
    ownership checks fail-closed, returning None if unauthorized or tombstoned.
    """
    if session_id.startswith("__"):
        return None if principal else []

    with _conversations_lock:
        data = load_conversations()
        if session_id in data.get("__tombstones__", {}):
            return None

        if session_id not in data or not isinstance(data[session_id], dict):
            return [] if principal is None else None

        if not is_admin:
            if not principal:
                return None
            owner = data[session_id].get("owner")
            if not owner or owner != principal:
                return None

        return data[session_id].get("messages", [])

def get_assistant_reply_by_request_id(
    session_id: str = "default_session",
    request_id: Optional[str] = None,
    principal: Optional[str] = None,
    is_admin: bool = False
) -> Optional[Dict[str, Any]]:
    """
    D3: Tenant-safe idempotent replay lookup.
    Finds a previously completed assistant response for a given request_id in durable storage.
    Enforces tenant ownership checks:
    - If request_id matches a turn belonging to another tenant and caller is not admin,
      returns an explicit forbidden dictionary {"error": "forbidden", "status": "forbidden", "code": 403}.
    - If found and authorized, returns the matching turn dictionary.
    - If not found anywhere, returns None (safe cache miss).
    """
    if not request_id:
        return None

    with _conversations_lock:
        data = load_conversations()

        # 1. Search in target session first
        if session_id in data and isinstance(data[session_id], dict):
            session_owner = data[session_id].get("owner")
            messages = data[session_id].get("messages", [])
            for m in reversed(messages):
                if m.get("request_id") == request_id and (m.get("role") == "assistant" or m.get("sender") == "assistant"):
                    if not is_admin:
                        if not principal or not session_owner or session_owner != principal:
                            return {"error": "forbidden", "status": "forbidden", "code": 403}
                    return m

        # 2. Check across all other sessions for cross-tenant / cross-session collisions
        for s_id, s_data in data.items():
            if s_id.startswith("__") or not isinstance(s_data, dict):
                continue
            if s_id == session_id:
                continue

            messages = s_data.get("messages", [])
            for m in reversed(messages):
                if m.get("request_id") == request_id and (m.get("role") == "assistant" or m.get("sender") == "assistant"):
                    s_owner = s_data.get("owner")
                    if not is_admin:
                        if not principal or not s_owner or s_owner != principal:
                            return {"error": "forbidden", "status": "forbidden", "code": 403}
                    return m

    return None

def commit_staged_turn(
    session_id: str = "default_session",
    user_content: str = "",
    assistant_content: str = "",
    owner: Optional[str] = None,
    request_id: Optional[str] = None,
    device: str = "pc",
    is_admin: bool = False
) -> bool:
    """
    D2 & D5: Atomic staged turn commit.
    - Validates that session is not tombstoned (refuses resurrection).
    - Atomically writes both the user prompt and assistant response in a single filesystem flush.
    - Returns True ONLY after save_conversations() succeeds; returns False on persistence failure.
    """
    if session_id.startswith("__"):
        return False

    with _conversations_lock:
        data = load_conversations()

        # D5: Refuse resurrection of tombstoned sessions
        if session_id in data.get("__tombstones__", {}):
            print(f"[sync_manager] Refusing to commit turn to tombstoned session '{session_id}'")
            return False

        if session_id not in data or not isinstance(data[session_id], dict):
            data[session_id] = {
                "id": session_id,
                "owner": owner,
                "updated_at": int(time.time() * 1000),
                "messages": []
            }
        else:
            if owner is not None:
                existing_owner = data[session_id].get("owner")
                if existing_owner is None:
                    data[session_id]["owner"] = owner
                elif existing_owner != owner and not is_admin:
                    return False

        messages = data[session_id].setdefault("messages", [])
        now_ms = int(time.time() * 1000)

        # Check if already committed under this request_id
        if request_id:
            for m in messages:
                if m.get("request_id") == request_id and (m.get("role") == "assistant" or m.get("sender") == "assistant"):
                    return True

        user_id = f"msg-user-{request_id}" if request_id else f"msg-{now_ms}-user"
        user_msg = {
            "conversation_id": session_id,
            "message_id": user_id,
            "id": user_id,
            "request_id": request_id,
            "user_id": owner or "authenticated_user",
            "device_id": device,
            "device": device,
            "sender": "user",
            "role": "user",
            "message_content": user_content,
            "content": user_content,
            "timestamp": now_ms,
            "message_type": "text",
            "sync_status": "synced"
        }

        asst_id = f"msg-assistant-{request_id}" if request_id else f"msg-{now_ms+1}-asst"
        asst_msg = {
            "conversation_id": session_id,
            "message_id": asst_id,
            "id": asst_id,
            "request_id": request_id,
            "user_id": owner or "authenticated_user",
            "device_id": device,
            "device": device,
            "sender": "assistant",
            "role": "assistant",
            "message_content": assistant_content,
            "content": assistant_content,
            "timestamp": now_ms + 1,
            "message_type": "text",
            "sync_status": "synced"
        }

        messages.append(user_msg)
        messages.append(asst_msg)
        messages.sort(key=lambda x: x.get("timestamp", 0))

        data[session_id]["updated_at"] = now_ms + 1
        # D2: Truthful commit - return status of save_conversations
        return save_conversations(data)

def append_message(
    role: str,
    content: str,
    message_id: Optional[str] = None,
    timestamp: Optional[int] = None,
    device: str = "pc",
    session_id: str = "default_session",
    message_type: str = "text",
    request_id: Optional[str] = None,
    owner: Optional[str] = None
) -> bool:
    """
    D5: Appends a single message.
    Refuses resurrection if session_id is in persistent tombstones.
    """
    if session_id.startswith("__"):
        return False

    with _conversations_lock:
        data = load_conversations()

        # D5: Refuse resurrection of tombstoned sessions
        if session_id in data.get("__tombstones__", {}):
            print(f"[sync_manager] Refusing to append message to tombstoned session '{session_id}'")
            return False

        if session_id not in data or not isinstance(data[session_id], dict):
            data[session_id] = {
                "id": session_id,
                "owner": owner,
                "updated_at": int(time.time() * 1000),
                "messages": []
            }
        else:
            if owner is not None and not data[session_id].get("owner"):
                data[session_id]["owner"] = owner

        messages = data[session_id].get("messages", [])

        if not message_id:
            if request_id:
                m_id = f"msg-{role}-{request_id}"
            else:
                random_suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=9))
                m_id = f"msg-{int(time.time() * 1000)}-{random_suffix}"
        else:
            m_id = message_id

        m_time = timestamp if timestamp is not None else int(time.time() * 1000)

        for m in messages:
            if m.get("message_id") == m_id or m.get("id") == m_id:
                return False
            if request_id and m.get("request_id") == request_id and m.get("role") == role:
                return False
            if (not request_id or m.get("request_id") == request_id) and m.get("role") == role and m.get("content") == content and abs(m.get("timestamp", 0) - m_time) < 3000:
                return False

        messages.append({
            "conversation_id": session_id,
            "message_id": m_id,
            "request_id": request_id,
            "user_id": owner or "authenticated_user",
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
        return save_conversations(data)

def clear_session(
    session_id: str = "default_session",
    principal: Optional[str] = None,
    is_admin: bool = False
) -> bool:
    if session_id.startswith("__"):
        return False

    with _conversations_lock:
        data = load_conversations()
        if session_id in data.get("__tombstones__", {}):
            return False

        if session_id in data:
            if principal is not None:
                exists, authorized = check_session_access(session_id, principal, is_admin=is_admin)
                if not exists or not authorized:
                    return False
            data[session_id]["messages"] = []
            data[session_id]["updated_at"] = int(time.time() * 1000)
            return save_conversations(data)
        return False

def delete_session(
    session_id: str,
    principal: Optional[str] = None,
    is_admin: bool = False
) -> bool:
    """
    D4: Deletes a session and writes a persistent tombstone record under '__tombstones__'.
    Atomic within the shared _conversations_lock.
    """
    if session_id.startswith("__"):
        return False

    with _conversations_lock:
        data = load_conversations()
        if session_id in data:
            if principal is not None:
                exists, authorized = check_session_access(session_id, principal, is_admin=is_admin)
                if not exists or not authorized:
                    return False

            tombstones = data.setdefault("__tombstones__", {})
            tombstones[session_id] = {
                "deleted_at": int(time.time() * 1000),
                "deleted_by": principal or "unknown",
                "owner": data[session_id].get("owner")
            }
            del data[session_id]
            return save_conversations(data)
        return False

def get_all_sessions(
    principal: Optional[str] = None,
    is_admin: bool = False
) -> List[Dict[str, Any]]:
    """
    D6: Returns list of sessions accessible to the requesting principal.
    Strictly filters out reserved private namespaces such as '__tombstones__'.
    """
    with _conversations_lock:
        data = load_conversations()
        result = []
        for s_id, s_data in data.items():
            # D6: Exclude reserved internal keys
            if s_id.startswith("__") or not isinstance(s_data, dict) or "messages" not in s_data:
                continue

            owner = s_data.get("owner")
            if not is_admin:
                if not principal or not owner or owner != principal:
                    continue

            result.append({
                "id": s_id,
                "owner": owner,
                "updated_at": s_data.get("updated_at", 0),
                "message_count": len(s_data.get("messages", []))
            })
        return result
