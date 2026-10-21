import os
import sys
import json
import time
import uuid
import random
import subprocess
import socket
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler

sys.path.append(os.path.dirname(__file__))
from scheduler import run_scheduler_loop, create_reminder_from_text, cancel_reminder, edit_reminder, load_reminders, notified_reminder, sync_reminders

BRIDGE_PORT = 3001
ULTRON_PORT = 3000
TRUSTED_DEVICES_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "trusted_phones.json")
LOG_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "pc_bridge.log")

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

# Ensure data directory exists
os.makedirs(os.path.dirname(TRUSTED_DEVICES_FILE), exist_ok=True)

def log_event(event_type, message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] [{event_type}] {message}\n"
    print(log_line.strip())
    try:
        with open(LOG_FILE, "a") as f:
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
    if not os.path.exists(TRUSTED_DEVICES_FILE):
        return []
    try:
        with open(TRUSTED_DEVICES_FILE, "r") as f:
            return json.load(f)
    except:
        return []

def save_trusted_token(token):
    tokens = read_trusted_tokens()
    if token not in tokens:
        tokens.append(token)
        try:
            with open(TRUSTED_DEVICES_FILE, "w") as f:
                json.dump(tokens, f, indent=4)
        except Exception as e:
            log_event("ERROR", f"Failed to save trusted tokens: {e}")

def is_ultron_online():
    # Attempt to ping Node.js health/status endpoint
    import urllib.request
    try:
        url = f"http://127.0.0.1:{ULTRON_PORT}/api/settings"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as response:
            return response.status == 200
    except:
        return False

def force_kill_ultron():
    global ultron_process
    if ultron_process:
        try:
            ultron_process.terminate()
            ultron_process.wait(timeout=3)
            log_event("STOP", "Spawned Node subprocess terminated gracefully.")
        except:
            try:
                ultron_process.kill()
                log_event("STOP", "Spawned Node subprocess force killed.")
            except:
                pass
        ultron_process = None

    # Kill any process listening on ULTRON_PORT (3000)
    if sys.platform.startswith('win'):
        try:
            # Find PID using port 3000
            output = subprocess.check_output(f'netstat -ano | findstr :{ULTRON_PORT}', shell=True).decode('utf-8', errors='ignore')
            pids = set()
            for line in output.splitlines():
                if f":{ULTRON_PORT}" in line and "LISTENING" in line:
                    parts = line.strip().split()
                    if len(parts) >= 5:
                        pids.add(parts[-1])
            for pid in pids:
                log_event("STOP", f"Terminating process PID {pid} bound to port {ULTRON_PORT}")
                try:
                    clean_pid = int(pid)
                    subprocess.run(['taskkill', '/F', '/PID', str(clean_pid)], shell=False)
                except Exception as e:
                    log_event("ERROR", f"Safe taskkill failed for PID {pid}: {e}")
        except Exception as e:
            pass
    else:
        try:
            subprocess.run(f'fuser -k {ULTRON_PORT}/tcp', shell=True)
        except:
            pass

class BridgeHTTPHandler(BaseHTTPRequestHandler):
    def end_headers(self):
        origin = self.headers.get('Origin', '')
        if origin in ('http://localhost:3000', 'http://127.0.0.1:3000'):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Credentials', 'true')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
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

        # Priority 2: Check trusted tokens store with constant-time comparison
        trusted = read_trusted_tokens()
        for t in trusted:
            if isinstance(t, str) and hmac.compare_digest(token.encode('utf-8'), t.encode('utf-8')):
                return True

        return False

    def proxy_request(self, target_port):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length) if content_length > 0 else None
        
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ('content-type', 'authorization'):
                headers[k] = v
                
        import urllib.request
        import urllib.error
        url = f"http://127.0.0.1:{target_port}{self.path}"
        print(f"[PROXY LOG] Forwarding to: {url} method: {self.command} headers: {headers}")
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
            with urllib.request.urlopen(req, timeout=60.0) as resp:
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
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(f"Proxy error: {e}".encode('utf-8'))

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

            code = f"{random.randint(100000, 999999)}"
            active_pairing_code["code"] = code
            active_pairing_code["expires_at"] = time.time() + 300 # 5 minutes
            
            log_event("AUTH", f"New pairing code generated: {code}")
            
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"code": code}).encode('utf-8'))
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
                
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
            except:
                data = {}
                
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
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                message = data.get('message', '')
                device = data.get('device', 'pc')
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": f"Invalid JSON: {e}"}).encode('utf-8'))
                return
            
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
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                task_id = data.get('task_id', '')
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": f"Invalid JSON: {e}"}).encode('utf-8'))
                return

            res = cancel_reminder(task_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/edit':
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                task_id = data.get('task_id', '')
                updates = data.get('updates', {})
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": f"Invalid JSON: {e}"}).encode('utf-8'))
                return

            res = edit_reminder(task_id, updates)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/notified':
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                task_id = data.get('task_id', '')
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": f"Invalid JSON: {e}"}).encode('utf-8'))
                return
            
            res = notified_reminder(task_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        if self.path == '/scheduler/sync':
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                schedules = data.get('schedules', [])
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "reply": f"Invalid JSON: {e}"}).encode('utf-8'))
                return
            
            res = sync_reminders(schedules)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(res).encode('utf-8'))
            return

        # 1. Pairing verification
        if self.path == '/pair':
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            try:
                data = json.loads(body)
                code = str(data.get('code')).strip()
            except:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid JSON body")
                return

            current_time = time.time()
            if active_pairing_code["code"] and code == active_pairing_code["code"] and current_time < active_pairing_code["expires_at"]:
                token = str(uuid.uuid4())
                save_trusted_token(token)
                
                # Invalidate used pairing code
                active_pairing_code["code"] = None
                
                log_event("AUTH", f"Phone successfully paired from {self.client_address[0]}. Token registered.")
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"token": token}).encode('utf-8'))
            else:
                log_event("AUTH_FAIL", f"Failed pairing attempt from {self.client_address[0]} using code: {code}")
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid or expired pairing code.")
            return

        # Secure endpoints (Start / Stop)
        if self.path in ('/start', '/stop'):
            if not self.check_auth():
                log_event("AUTH_FAIL", f"Unauthorized POST {self.path} request from {self.client_address[0]}")
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Unauthorized"}).encode('utf-8'))
                return

            if self.path == '/start':
                if is_ultron_online():
                    current_power_state = "online"
                    log_event("START", "Ultron is already running. Ignoring start command.")
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "already_running"}).encode('utf-8'))
                    return
                
                current_power_state = "starting"
                log_event("START", f"Start requested by phone client from {self.client_address[0]}")
                
                # Spawn main Ultron Node process
                project_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
                server_js = os.path.join(project_dir, "server", "server.js")
                
                try:
                    # Run npm start or node server/server.js
                    ultron_process = subprocess.Popen(
                        ["node", "server/server.js"],
                        cwd=project_dir,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
                    start_time = time.time()
                    log_event("START", "Node server successfully spawned in background.")
                    
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "starting"}).encode('utf-8'))
                except Exception as e:
                    log_event("ERROR", f"Failed to start Ultron Node server: {e}")
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(f"Failed to start Node server: {e}".encode('utf-8'))
                return

            if self.path == '/stop':
                current_power_state = "stopping"
                log_event("STOP", f"Graceful shutdown requested by phone client from {self.client_address[0]}")
                
                # Try calling Node graceful shutdown first
                import urllib.request
                try:
                    req_shutdown = urllib.request.Request(
                        f"http://127.0.0.1:{ULTRON_PORT}/api/shutdown",
                        method="POST"
                    )
                    with urllib.request.urlopen(req_shutdown, timeout=3.0) as resp:
                        log_event("STOP", f"Node server graceful shutdown response: {resp.read().decode('utf-8')}")
                except Exception as e:
                    log_event("STOP", f"Could not contact Node shutdown endpoint: {e}")
                
                time.sleep(1.0)
                force_kill_ultron()
                start_time = None
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "stopped"}).encode('utf-8'))
                return

        # Fallback 404
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def notify_node_phone_state(self, connected):
        # Fire local HTTP request to Node.js backend to notify connection state
        import urllib.request
        try:
            url = f"http://127.0.0.1:{ULTRON_PORT}/api/phone/bridge-state"
            payload = json.dumps({"phoneConnected": connected}).encode('utf-8')
            req = urllib.request.Request(url, data=payload, method="POST")
            req.add_header('Content-Type', 'application/json')
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                pass
        except:
            pass

def run_bridge_server():
    server_address = ('127.0.0.1', BRIDGE_PORT)
    httpd = HTTPServer(server_address, BridgeHTTPHandler)
    log_event("INIT", f"Ultron Phone-PC Control Bridge successfully started on port {BRIDGE_PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log_event("SHUTDOWN", "Shutting down bridge service...")
    finally:
        httpd.server_close()

if __name__ == '__main__':
    # Start background scheduler loop
    t = threading.Thread(target=run_scheduler_loop, daemon=True)
    t.start()
    
    run_bridge_server()
