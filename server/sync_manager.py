import threading
import os
import json
import time
import random
import string
import uuid
import copy

CONVERSATIONS_FILE = os.path.join(os.path.dirname(__file__), '../data/conversations.json')

def get_conversations_file():
    conv_file = os.environ.get('NEXUS_CONVERSATIONS_FILE')
    if conv_file:
        return conv_file
    if os.environ.get('NEXUS_TEST_MODE') == '1':
        raise RuntimeError(
            "NEXUS_TEST_MODE is active but NEXUS_CONVERSATIONS_FILE is not configured. "
            "Failing closed to prevent accidental modification of production conversation storage."
        )
    return CONVERSATIONS_FILE

class _CrossProcessFileLock:
    """
    A re-entrant cross-thread and cross-process file lock.
    Uses threading.RLock for thread safety within a process,
    and OS file locking (msvcrt on Windows, fcntl on POSIX) for safety across processes.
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

def load_conversations():
    global _cached_target_file, _cached_mtime, _cached_size, _cached_data
    with _conversations_lock:
        target_file = get_conversations_file()
        if not os.path.exists(target_file):
            default_data = {
                "default_session": {
                    "id": "default_session",
                    "updated_at": int(time.time() * 1000),
                    "messages": []
                }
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

            with _cache_lock:
                _cached_target_file = target_file
                _cached_mtime = st.st_mtime
                _cached_size = st.st_size
                _cached_data = data

            return copy.deepcopy(data)
        except Exception as e:
            print(f"[sync_manager] Failed to parse conversations: {e}")
            return {}

def save_conversations(data):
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
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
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
        except Exception as e:
            print(f"[sync_manager] Failed to save conversations: {e}")
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass

def get_session_history(session_id="default_session"):
    with _conversations_lock:
        data = load_conversations()
        if session_id not in data or not isinstance(data[session_id], dict):
            return []
        return data[session_id].get("messages", [])

def append_message(role, content, message_id=None, timestamp=None, device="pc", session_id="default_session", message_type="text", request_id=None):
    with _conversations_lock:
        data = load_conversations()
        if session_id not in data or not isinstance(data[session_id], dict):
            data[session_id] = {
                "id": session_id,
                "updated_at": int(time.time() * 1000),
                "messages": []
            }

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

        # Prevent duplicate messages by ID, request_id + role, or recent identical content
        for m in messages:
            if m.get("message_id") == m_id or m.get("id") == m_id:
                print(f"[CHAT DEBUG] requestId={request_id} messageId={m_id} role={role} source=sync_manager action=DUPLICATE_ID_IGNORED")
                return False
            # If same request_id and same role, ignore
            if request_id and m.get("request_id") == request_id and m.get("role") == role:
                print(f"[CHAT DEBUG] requestId={request_id} messageId={m_id} role={role} source=sync_manager action=DUPLICATE_REQ_ROLE_IGNORED")
                return False
            # If unassigned request_id or same request_id, ignore identical content within 3s window
            if (not request_id or m.get("request_id") == request_id) and m.get("role") == role and m.get("content") == content and abs(m.get("timestamp", 0) - m_time) < 3000:
                print(f"[CHAT DEBUG] requestId={request_id} messageId={m_id} role={role} source=sync_manager action=DUPLICATE_CONTENT_WINDOW_IGNORED")
                return False

        print(f"[CHAT DEBUG] requestId={request_id} messageId={m_id} role={role} source=sync_manager action=ADD timestamp={m_time}")

        messages.append({
            "conversation_id": session_id,
            "message_id": m_id,
            "request_id": request_id,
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
    with _conversations_lock:
        data = load_conversations()
        if session_id in data:
            data[session_id]["messages"] = []
            data[session_id]["updated_at"] = int(time.time() * 1000)
            save_conversations(data)

def delete_session(session_id):
    with _conversations_lock:
        data = load_conversations()
        if session_id in data:
            del data[session_id]
            save_conversations(data)
            return True
        return False
