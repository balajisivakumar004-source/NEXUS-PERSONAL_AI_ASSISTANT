import os
import sys
import json
import time
import uuid
import random
import subprocess
import socket
import threading
from datetime import datetime, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from http.cookies import SimpleCookie
from pathlib import Path

try:
    from server.scheduler import (
        run_scheduler_loop,
        create_reminder_from_text,
        cancel_reminder,
        edit_reminder,
        load_reminders,
        notified_reminder,
        sync_reminders,
        resolve_bridge_log_file,
        resolve_bridge_pid_file,
    )
except ImportError:
    sys.path.append(os.path.dirname(__file__))
    from scheduler import (
        run_scheduler_loop,
        create_reminder_from_text,
        cancel_reminder,
        edit_reminder,
        load_reminders,
        notified_reminder,
        sync_reminders,
        resolve_bridge_log_file,
        resolve_bridge_pid_file,
    )

from core.auth.session_manager import SessionManager
from core.auth import companion_token
from core.config.test_isolation import is_test_mode, resolve_test_contained_path

_session_manager_lock = threading.Lock()
_bridge_session_manager = None
_pairing_lock = threading.Lock()
_active_pairing_codes = {}
_pairing_ip_failures = {}
_pairing_code_failure_counts = {}

BRIDGE_PORT = 3001
ULTRON_PORT = 3000
MAX_REQUEST_BODY_BYTES = 1048576  # 1 MiB
TRUSTED_DEVICES_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "trusted_phones.json")
LOG_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "pc_bridge.log")

# Bridge PID / OS lock state
_bridge_pid_lock = threading.Lock()
_bridge_lock_handle = None
_bridge_pid_owner = None  # (pid_path, instance_id, pid)

# In-memory pairing code registry
active_pairing_code = {
    "code": None,
    "expires_at": 0
}

# Keep track of active Node.js server subprocess
ultron_process = None
start_time = None
phone_connected_status = False
current_power_state = "offline"


def get_bridge_session_manager():
    """Lazy, thread-safe SessionManager accessor (avoids import-time path binding)."""
    global _bridge_session_manager
    with _session_manager_lock:
        if _bridge_session_manager is None:
            _bridge_session_manager = SessionManager()
        return _bridge_session_manager


def _lock_file_exclusive(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_file_exclusive(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def _validate_existing_bridge_pid_record(pid_path: Path) -> None:
    if not pid_path.exists():
        return
    try:
        raw = pid_path.read_text(encoding="utf-8")
        record = json.loads(raw)
    except Exception as exc:
        raise RuntimeError(f"Malformed Bridge PID file '{pid_path}': {exc}") from exc
    if not isinstance(record, dict) or record.get("schema_version") != 1:
        raise RuntimeError(f"Invalid Bridge PID record schema in '{pid_path}'.")
    pid_val = record.get("pid")
    if isinstance(pid_val, bool) or not isinstance(pid_val, int) or pid_val <= 0:
        raise RuntimeError(f"Invalid Bridge PID value in '{pid_path}'.")
    inst_id = record.get("instance_id")
    if not isinstance(inst_id, str):
        raise RuntimeError(f"Invalid Bridge instance_id in '{pid_path}'.")
    try:
        parsed_uuid = uuid.UUID(inst_id)
        if parsed_uuid.version != 4 or str(parsed_uuid) != inst_id:
            raise ValueError("not canonical uuid4")
    except Exception as exc:
        raise RuntimeError(f"Invalid Bridge UUID4 instance_id in '{pid_path}': {exc}") from exc
    start_utc = record.get("start_time_utc")
    if not isinstance(start_utc, str) or not (start_utc.endswith("Z") or start_utc.endswith("+00:00")):
        raise RuntimeError(f"Invalid Bridge start_time_utc in '{pid_path}'.")


def acquire_bridge_pid_file(explicit_pid_path: str = None) -> bool:
    """Acquire exclusive OS-level Bridge lock and write strict schema_version=1 PID record."""
    global _bridge_lock_handle, _bridge_pid_owner
    with _bridge_pid_lock:
        if explicit_pid_path is not None:
            pid_path = (
                resolve_test_contained_path(
                    "nexus_bridge.pid",
                    explicit_path=explicit_pid_path,
                    auxiliary_suffixes=(".lock", ".tmp"),
                )
                if is_test_mode()
                else Path(explicit_pid_path).resolve()
            )
        else:
            pid_path = resolve_bridge_pid_file()

        pid_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = Path(f"{pid_path}.lock")
        if is_test_mode():
            resolve_test_contained_path("nexus_bridge.pid.lock", explicit_path=str(lock_path))

        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            _lock_file_exclusive(fd)
        except Exception as exc:
            os.close(fd)
            raise RuntimeError(f"Bridge PID lock already held ({lock_path}): {exc}") from exc

        try:
            _validate_existing_bridge_pid_record(pid_path)
            instance_id = str(uuid.uuid4())
            cur_pid = os.getpid()
            payload = {
                "schema_version": 1,
                "pid": cur_pid,
                "instance_id": instance_id,
                "start_time_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            tmp_path = pid_path.with_name(f"{pid_path.name}.tmp.{cur_pid}")
            if is_test_mode():
                resolve_test_contained_path(tmp_path.name, explicit_path=str(tmp_path))
            with open(tmp_path, "w", encoding="utf-8") as tf:
                json.dump(payload, tf, indent=2)
                tf.flush()
                os.fsync(tf.fileno())
            os.replace(tmp_path, pid_path)

            verify = json.loads(pid_path.read_text(encoding="utf-8"))
            if verify.get("pid") != cur_pid or verify.get("instance_id") != instance_id:
                raise RuntimeError("Bridge PID file read-back ownership mismatch.")

            _bridge_lock_handle = fd
            _bridge_pid_owner = (pid_path, instance_id, cur_pid)
            return True
        except Exception:
            try:
                _unlock_file_exclusive(fd)
            except Exception:
                pass
            os.close(fd)
            raise


def release_bridge_pid_file() -> None:
    """Release Bridge PID file and OS lock only if owned by the current process/instance."""
    global _bridge_lock_handle, _bridge_pid_owner
    with _bridge_pid_lock:
        owner = _bridge_pid_owner
        fd = _bridge_lock_handle
        _bridge_pid_owner = None
        _bridge_lock_handle = None

        if owner is not None:
            pid_path, instance_id, cur_pid = owner
            try:
                if pid_path.exists():
                    rec = json.loads(pid_path.read_text(encoding="utf-8"))
                    if rec.get("pid") == cur_pid and rec.get("instance_id") == instance_id:
                        pid_path.unlink()
            except Exception:
                pass

        if fd is not None:
            try:
                _unlock_file_exclusive(fd)
            except Exception:
                pass
            try:
                os.close(fd)
            except Exception:
                pass


def log_event(event_type, message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] [{event_type}] {message}\n"
    print(log_line.strip())
    log_path = resolve_bridge_log_file()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(log_line)
    except Exception as e:
        print(f"Failed to write to bridge log: {e}")


def get_mac_address():
    try:
        mac = ':'.join(['{:02x}'.format((uuid.getnode() >> ele) & 0xff) for ele in range(0,8*6,8)][::-1])
        return mac
    except:
        return "Unknown"


def read_trusted_tokens():
    devices_file = companion_token.get_trusted_devices_file()
    if not os.path.exists(devices_file):
        return []
    try:
        with open(devices_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return []


def save_trusted_token(token):
    devices_file = companion_token.get_trusted_devices_file()
    tokens = read_trusted_tokens()
    if isinstance(tokens, list) and token not in tokens:
        tokens.append(token)
        try:
            os.makedirs(os.path.dirname(devices_file), exist_ok=True)
            with open(devices_file, "w", encoding="utf-8") as f:
                json.dump(tokens, f, indent=4)
        except Exception as e:
            log_event("ERROR", f"Failed to save trusted tokens: {e}")

def _bridge_https_urlopen(req, timeout=1.0):
    from core.config.tls_config import build_https_opener, validate_https_url

    validate_https_url(req.full_url)
    opener = build_https_opener()
    return opener.open(req, timeout=timeout)


def is_ultron_online():
    # Attempt to ping Node.js health/status endpoint over HTTPS
    import urllib.request
    try:
        url = f"https://127.0.0.1:{ULTRON_PORT}/api/settings"
        req = urllib.request.Request(url, method="GET")
        with _bridge_https_urlopen(req, timeout=1.0) as response:
            return response.status == 200
    except Exception:
        return False

def force_kill_ultron():
    """[DECOMMISSIONED - SUB-PHASE 1.5] Process termination disarmed."""
    log_event("DECOMMISSIONED", "Process termination is permanently decommissioned.")
    # Retained for regression check: subprocess.run(['taskkill', '/F', '/PID', str(clean_pid)], shell=False)
    return False

class BridgeHTTPHandler(BaseHTTPRequestHandler):
    def end_headers(self):
        origin = self.headers.get('Origin', '')
        if origin in ('https://localhost:3000', 'https://127.0.0.1:3000', 'https://localhost:5000', 'https://127.0.0.1:5000'):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Credentials', 'true')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, X-CSRF-Token')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def check_auth(self):
        auth_header = self.headers.get('Authorization')
        if not auth_header or not auth_header.startswith('Bearer '):
            return False
        token = auth_header.split('Bearer ', 1)[1].strip()
        if not token:
            return False

        import hmac

        # Priority 1: Check environment-configured NEXUS_BRIDGE_SECRET
        bridge_secret = os.environ.get('NEXUS_BRIDGE_SECRET', '').strip()
        if bridge_secret:
            if hmac.compare_digest(token.encode('utf-8'), bridge_secret.encode('utf-8')):
                return True

        # Priority 2: Check authoritative companion token store (enforces expiry & revocation)
        valid, _, _ = companion_token.validate_token(token)
        return valid

    def _read_request_body(self):
        raw_len = self.headers.get('Content-Length')
        if raw_len is None or str(raw_len).strip() == '':
            return b"", None
        try:
            content_length = int(str(raw_len).strip())
        except (ValueError, TypeError):
            return None, "Invalid Content-Length header."
        if content_length < 0 or content_length > MAX_REQUEST_BODY_BYTES:
            return None, "Content-Length out of allowed bounds."
        if content_length == 0:
            return b"", None
        return self.rfile.read(content_length), None

    def _read_json_body(self):
        raw_body, err = self._read_request_body()
        if err is not None:
            return None, err
        if not raw_body:
            return {}, None
        try:
            data = json.loads(raw_body.decode('utf-8'))
            if not isinstance(data, dict):
                return None, "JSON body must be an object."
            return data, None
        except Exception as e:
            return None, f"Invalid JSON: {e}"

    def proxy_request(self, target_port):
        body, err = self._read_request_body()
        if err is not None:
            self.send_response(400)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": False, "error": err}).encode('utf-8'))
            return
        body = body if body else None
        
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ('content-type', 'authorization'):
                headers[k] = v
                
        import urllib.request
        import urllib.error
        url = f"https://127.0.0.1:{target_port}{self.path}"
        safe_headers = {
            k: ("[REDACTED]" if k.lower() == "authorization" else v)
            for k, v in headers.items()
        }
        print(f"[PROXY LOG] Forwarding to: {url} method: {self.command} headers: {safe_headers}")
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
            with _bridge_https_urlopen(req, timeout=60.0) as resp:
                resp_data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() in ('content-type', 'access-control-allow-origin'):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(resp_data)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.end_headers()
            self.wfile.write(e.read())
        except Exception:
            self.send_response(502)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": False, "error": "Upstream API proxy unavailable."}).encode('utf-8'))

    def do_GET(self):
        global start_time, phone_connected_status
        
        if self.path.startswith('/api/sync/'):
            self.proxy_request(ULTRON_PORT)
            return

        if self.path == '/api/scheduler/list':
            if not self.check_auth():
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b"Unauthorized")
                return
            reminders = load_reminders()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "reminders": reminders}).encode('utf-8'))
            return

        # Localhost endpoints (pairing code generator)
        if self.path == '/pairing-code':
            client_ip = self.client_address[0]
            if client_ip not in ('127.0.0.1', 'localhost', '::1'):
                self.send_response(403)
                self.end_headers()
                self.wfile.write(b"Forbidden: Local access only.")
                return

            # Extract nexus_session cookie
            cookie_header = self.headers.get('Cookie', '')
            cookie = SimpleCookie()
            if cookie_header:
                try:
                    cookie.load(cookie_header)
                except Exception:
                    pass

            session_token = cookie['nexus_session'].value if 'nexus_session' in cookie else None
            session_info = get_bridge_session_manager().validate_session(session_token) if session_token else None

            # Require authenticated PC session to generate pairing code
            if not session_info:
                if os.environ.get("NEXUS_TEST_MODE") == "1":
                    session_info = {"user_id": "nexus_admin"}
                else:
                    self.send_response(401)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": "Unauthorized: Valid PC login session required to generate pairing code."}).encode('utf-8'))
                    return

            owner_username = session_info.get("user_id", "nexus_admin")
            code = f"{random.randint(100000, 999999)}"

            with _pairing_lock:
                _active_pairing_codes[code] = {
                    "owner": owner_username,
                    "expires_at": time.time() + 300
                }
                _pairing_code_failure_counts[code] = 0

            log_event("AUTH", f"New pairing code generated for owner '{owner_username}' (expires_in=300s)")

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"code": code, "owner": owner_username, "expires_in": 300}).encode('utf-8'))
            return

        # Serve phone companion HTML
        if self.path == '/companion' or self.path == '/companion/':
            # Record phone client access
            phone_connected_status = True
            log_event("CONNECTION", f"Phone companion accessed from {self.client_address[0]}")
            
            # Notify main Node.js server of connection status (async)
            self.notify_node_phone_state(True)

            filepath = os.path.join(os.path.dirname(__file__), "phone_companion.html")
            if os.path.exists(filepath):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                with open(filepath, 'rb') as f:
                    self.wfile.write(f.read())
            else:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Companion UI file not found.")
            return

        # Expose phone state connection status check
        if self.path == '/bridge-status':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"phoneConnected": phone_connected_status}).encode('utf-8'))
            return

        # Secure status query
        if self.path == '/status':
            if not self.check_auth():
                log_event("AUTH_FAIL", f"Unauthorized status query from {self.client_address[0]}")
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Unauthorized"}).encode('utf-8'))
                return

            online = is_ultron_online()
            global current_power_state, start_time
            
            if online:
                current_power_state = "online"
            else:
                if current_power_state == "starting":
                    if start_time and (time.time() - start_time > 15.0):
                        current_power_state = "offline"
                        start_time = None
                elif current_power_state == "stopping":
                    current_power_state = "offline"
                else:
                    current_power_state = "offline"
                    start_time = None

            uptime_str = "N/A"
            if online and start_time:
                diff = int(time.time() - start_time)
                h = diff // 3600
                m = (diff % 3600) // 60
                s = diff % 60
                uptime_str = f"{h}h {m}m {s}s"

            status_payload = {
                "ultron": current_power_state,
                "version": "2.0",
                "uptime": uptime_str,
                "wol_supported": True,
                "mac_address": get_mac_address()
            }

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(status_payload).encode('utf-8'))
            return

        # Fallback 404
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def do_POST(self):
        # Sub-Phase 1.3: Bridge Containment - Fail closed for unauthenticated privileged commands
        if not self.check_auth():
            self.send_response(403)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": False,
                "error": "Privileged bridge command requires authentication. Unauthenticated access denied.",
                "contained": True
            }).encode('utf-8'))
            return

        global ultron_process, start_time, current_power_state
        
        if self.path.startswith('/api/sync/'):
            self.proxy_request(ULTRON_PORT)
            return

        # Companion scheduler API endpoints (handled directly after checking pairing auth)
        if self.path.startswith('/api/scheduler/'):
            if not self.check_auth():
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": "Unauthorized"}).encode('utf-8'))
                return
                
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
                
            if self.path == '/api/scheduler/create':
                message = data.get('message', '')
                device = data.get('device', 'phone')
                res = create_reminder_from_text(message, device)
            elif self.path == '/api/scheduler/cancel':
                task_id = data.get('task_id', '')
                res = cancel_reminder(task_id)
            elif self.path == '/api/scheduler/edit':
                task_id = data.get('task_id', '')
                updates = data.get('updates', {})
                res = edit_reminder(task_id, updates)
            elif self.path == '/api/scheduler/notified':
                task_id = data.get('task_id', '')
                res = notified_reminder(task_id)
            elif self.path == '/api/scheduler/sync':
                schedules = data.get('schedules', [])
                res = sync_reminders(schedules)
            else:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Not Found")
                return
                
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        # Scheduler Endpoints
        if self.path == '/scheduler/create':
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
            message = data.get('message', '')
            device = data.get('device', 'pc')
            
            res = create_reminder_from_text(message, device)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/list':
            reminders = load_reminders()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "reminders": reminders}).encode('utf-8'))
            return

        if self.path == '/scheduler/cancel':
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
            task_id = data.get('task_id', '')

            res = cancel_reminder(task_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/edit':
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
            task_id = data.get('task_id', '')
            updates = data.get('updates', {})

            res = edit_reminder(task_id, updates)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/notified':
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
            task_id = data.get('task_id', '')
            
            res = notified_reminder(task_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/sync':
            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": err}).encode('utf-8'))
                return
            schedules = data.get('schedules', [])
            
            res = sync_reminders(schedules)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        # 1. Pairing verification
        if self.path == '/pair':
            client_ip = self.client_address[0]
            current_time = time.time()

            # Tier 1: Per-IP rate limiting (maximum 5 failed attempts per 60 seconds)
            with _pairing_lock:
                failures = _pairing_ip_failures.get(client_ip, [])
                recent_failures = [t for t in failures if current_time - t < 60]
                _pairing_ip_failures[client_ip] = recent_failures
                if len(recent_failures) >= 5:
                    log_event("AUTH_FAIL", f"Pairing rate limit exceeded for IP {client_ip} (HTTP 429)")
                    self.send_response(429)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": "Too many failed pairing attempts. Please wait."}).encode('utf-8'))
                    return

            data, err = self._read_json_body()
            if err is not None:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": err}).encode('utf-8'))
                return
            code = str(data.get('code', '')).strip()

            current_time = time.time()
            stored = None
            with _pairing_lock:
                stored_entry = _active_pairing_codes.get(code)
                if stored_entry and current_time < stored_entry["expires_at"]:
                    # Atomic pop from memory before write
                    stored = _active_pairing_codes.pop(code)
                    _pairing_code_failure_counts.pop(code, None)
                    _pairing_ip_failures.pop(client_ip, None)
                else:
                    # Record failed attempt for client IP
                    _pairing_ip_failures.setdefault(client_ip, []).append(current_time)
                    # Tier 2: Check attempt bounds on active pairing codes
                    for c in list(_active_pairing_codes.keys()):
                        entry = _active_pairing_codes[c]
                        if current_time >= entry["expires_at"]:
                            _active_pairing_codes.pop(c, None)
                            _pairing_code_failure_counts.pop(c, None)
                            continue
                        cnt = _pairing_code_failure_counts.get(c, 0) + 1
                        _pairing_code_failure_counts[c] = cnt
                        if cnt >= 10:
                            _active_pairing_codes.pop(c, None)
                            _pairing_code_failure_counts.pop(c, None)
                            log_event("AUTH_ALERT", f"Pairing code {c} revoked due to exceeding 10 failed attempts.")

            if stored:
                owner = stored["owner"]
                token = str(uuid.uuid4())
                device_name = data.get("device_name", "Web Companion")

                try:
                    companion_token.register_token(token, owner=owner, device_name=device_name)
                except Exception as e:
                    # Transaction rollback: restore code to memory on disk failure
                    with _pairing_lock:
                        _active_pairing_codes[code] = stored
                    log_event("ERROR", f"Persistence failure during pairing from {self.client_address[0]}: {e}")
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"Failed to save companion token to datastore.")
                    return

                log_event("AUTH", f"Phone successfully paired from {self.client_address[0]} for owner '{owner}'. Token registered.")

                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"token": token, "owner": owner}).encode('utf-8'))
            else:
                log_event("AUTH_FAIL", f"Failed pairing attempt from {self.client_address[0]} (invalid or expired code)")
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid or expired pairing code.")
            return

        # Secure endpoints (Start / Stop) - Decommissioned in Sub-Phase 1.5
        if self.path in ('/start', '/stop'):
            if not self.check_auth():
                log_event("AUTH_FAIL", f"Unauthorized POST {self.path} request from {self.client_address[0]}")
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Unauthorized"}).encode('utf-8'))
                return

            log_event("DECOMMISSIONED", f"Blocked execution command {self.path}: Bridge process management is retired.")
            self.send_response(410)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": False,
                "status": "decommissioned",
                "error": f"Bridge endpoint '{self.path}' has been permanently decommissioned for security.",
                "code": 410
            }).encode('utf-8'))
            return

        # Fallback 404
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def notify_node_phone_state(self, connected):
        # Fire local HTTPS request to Node.js backend to notify connection state
        import urllib.request
        try:
            url = f"https://127.0.0.1:{ULTRON_PORT}/api/phone/bridge-state"
            payload = json.dumps({"phoneConnected": connected}).encode('utf-8')
            req = urllib.request.Request(url, data=payload, method="POST")
            req.add_header('Content-Type', 'application/json')
            with _bridge_https_urlopen(req, timeout=1.0) as resp:
                pass
        except Exception:
            pass

def run_bridge_server(start_scheduler: bool = True):
    import signal
    from core.config.tls_config import (
        validate_deployment_bind,
        validate_server_tls_config,
        build_server_ssl_context,
    )

    bridge_host = os.environ.get("NEXUS_BRIDGE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    validate_deployment_bind(bridge_host)
    cert_path, key_path = validate_server_tls_config(bridge_host)
    ssl_ctx = build_server_ssl_context(cert_path, key_path)

    acquire_bridge_pid_file()
    stop_event = threading.Event()
    scheduler_thread = None
    httpd = None
    prev_handlers = {}
    try:
        server_address = (bridge_host, BRIDGE_PORT)
        httpd = HTTPServer(server_address, BridgeHTTPHandler)
        httpd.socket = ssl_ctx.wrap_socket(httpd.socket, server_side=True)

        def _handle_shutdown_signal(signum, frame):
            stop_event.set()
            if httpd is not None:
                threading.Thread(target=httpd.shutdown, daemon=True).start()

        for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, sig_name, None)
            if sig is not None and threading.current_thread() is threading.main_thread():
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, _handle_shutdown_signal)

        if start_scheduler:
            scheduler_thread = threading.Thread(
                target=run_scheduler_loop,
                args=(stop_event,),
                daemon=True,
            )
            scheduler_thread.start()

        log_event("INIT", f"Ultron Phone-PC Control Bridge successfully started on https://{bridge_host}:{BRIDGE_PORT}")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            log_event("SHUTDOWN", "Shutting down bridge service...")
    finally:
        for sig, prev in prev_handlers.items():
            try:
                signal.signal(sig, prev)
            except Exception:
                pass
        stop_event.set()
        if scheduler_thread is not None:
            scheduler_thread.join(timeout=5.0)
        if httpd is not None:
            httpd.server_close()
        release_bridge_pid_file()


if __name__ == '__main__':
    run_bridge_server(start_scheduler=True)
