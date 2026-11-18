import os

import sys



# ---------------------------------------------------------

# UTF-8 OUTPUT SUPPORT

# ---------------------------------------------------------



if hasattr(sys.stdout, 'reconfigure'):

    try:

        sys.stdout.reconfigure(

            encoding='utf-8',

            errors='replace'

        )

        sys.stderr.reconfigure(

            encoding='utf-8',

            errors='replace'

        )

    except Exception:

        pass





# ---------------------------------------------------------

# STANDARD IMPORTS

# ---------------------------------------------------------



import json

import time

import requests

import threading

import uuid



# Sliding in-memory request idempotency cache

_processed_requests = {}

_processed_requests_lock = threading.Lock()

# Thread-safe cancellation registry for in-flight chat requests
_canceled_chat_requests = set()
_canceled_chat_requests_lock = threading.Lock()



def _clean_expired_requests():

    now = time.time()

    with _processed_requests_lock:

        expired = [k for k, v in _processed_requests.items() if now - v.get("timestamp", 0) > 120]

        for k in expired:

            del _processed_requests[k]



from flask import (

    Flask,

    request,

    jsonify,

    make_response,

    send_from_directory,

    Response,

    stream_with_context

)



from flask_cors import CORS





# ---------------------------------------------------------

# PROJECT PATH

# ---------------------------------------------------------



# Add root directory to sys.path

sys.path.insert(

    0,

    os.path.abspath(

        os.path.join(

            os.path.dirname(__file__),

            '..'

        )

    )

)





# Add server directory to sys.path

sys.path.insert(0, os.path.dirname(__file__))



import sync_manager





# ---------------------------------------------------------

# FLASK APP

# ---------------------------------------------------------



app = Flask(

    __name__,

    static_folder=os.path.abspath(

        os.path.join(

            os.path.dirname(__file__),

            '..'

        )

    )

)



# ---------------------------------------------------------
# HARDENED NETWORK CONFIGURATION (Sub-Phase 1.3)
# ---------------------------------------------------------
# Enforce strict CORS whitelist to block unauthorized cross-origin requests
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8080",
    "http://127.0.0.1:8080"
]

CORS(
    app,
    resources={r"/*": {"origins": ALLOWED_ORIGINS}},
    supports_credentials=True,
    allow_headers=["Content-Type", "Authorization", "x-goog-api-key", "X-Requested-With", "Accept", "X-CSRF-Token"],
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"]
)

# Debug & Error Security
app.config['DEBUG'] = False
app.config['ENV'] = 'production'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB max payload limit

@app.errorhandler(400)
def handle_bad_request(e):
    return jsonify({
        "success": False,
        "error": "Bad Request: The server could not understand the request.",
        "code": 400
    }), 400

@app.errorhandler(403)
def handle_forbidden(e):
    return jsonify({
        "success": False,
        "error": "Forbidden: Access to this resource is denied.",
        "code": 403
    }), 403

@app.errorhandler(404)
def handle_not_found(e):
    return jsonify({
        "success": False,
        "error": "Not Found: The requested endpoint does not exist.",
        "code": 404
    }), 404

@app.errorhandler(413)
def handle_payload_too_large(e):
    return jsonify({
        "success": False,
        "error": "Payload Too Large: Maximum allowed content length is 16MB",
        "code": 413
    }), 413

@app.errorhandler(500)
def handle_server_error(e):
    return jsonify({
        "success": False,
        "error": "An internal server error occurred.",
        "code": 500
    }), 500

# ==============================================================================
# SECURE AUTHENTICATION, AUTHORIZATION & CSRF FILTER (Sub-Phase 1.4)
# ==============================================================================
from core.auth import (
    credential_store,
    session_manager,
    rate_limiter,
    auth_audit,
    get_request_session,
    set_session_cookie,
    clear_session_cookie,
    validate_csrf_token,
    validate_origin,
    validate_host_header,
    is_local_dev_auth_bypass_configured,
    evaluate_dev_bypass,
    DEV_PRINCIPAL,
)

@app.before_request
def enforce_security_and_auth():
    # 0. Payload size validation (DoS / resource exhaustion defense)
    if request.content_length and request.content_length > app.config['MAX_CONTENT_LENGTH']:
        return jsonify({
            "success": False,
            "error": "Payload Too Large: Maximum allowed content length is 16MB",
            "code": 413
        }), 413

    # 1. Host header validation (DNS Rebinding protection)
    if not validate_host_header(request.host):
        auth_audit.log_event("DNS_REBIND_ATTEMPT", "unknown", request.remote_addr or "127.0.0.1", False, {"host": request.host})
        return jsonify({
            "success": False,
            "error": "Bad Request: Invalid Host header",
            "code": 400
        }), 400

    # 2. CORS Preflight OPTIONS requests pass through
    if request.method == "OPTIONS":
        return None

    # 3. Explicit Public Routes Allowlist
    PUBLIC_PATHS = {
        "/",
        "/login",
        "/health",
        "/api/health",
        "/api/status",
        "/api/auth/status",
        "/api/auth/setup",
        "/api/auth/login",
    }
    if request.path in PUBLIC_PATHS:
        return None

    # 4. Sensitive Path Protection & Static Asset Requests (Sub-Phase 1.6 Hardened)
    norm_path = os.path.normpath(request.path).replace('\\', '/').lower().lstrip('/')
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
        return None

    # 5. Contained Legacy Routes Fail-Closed (Decommissioned Sub-Phase 1.5)
    if (request.path.startswith("/api/pc/action") or 
        request.path.startswith("/api/pc/open-app") or 
        request.path.startswith("/api/phone/")):
        return jsonify({
            "success": False,
            "status": "decommissioned",
            "error": "Forbidden: Generic PC control and phone actions are permanently contained and decommissioned.",
            "contained": True,
            "code": 403
        }), 403

    # 6. Session Extraction & Verification
    session, auth_method = get_request_session()
    if not session:
        # Check for controlled local development authentication bypass
        is_bypass, reason, dev_principal = evaluate_dev_bypass(request, NEXUS_HOST)
        if is_bypass:
            session = dev_principal
            auth_method = "local_dev_bypass"
            auth_audit.log_event(
                "LOCAL_DEV_AUTH_BYPASS_ACCESS",
                session["username"],
                request.remote_addr or "127.0.0.1",
                True,
                {"path": request.path, "method": request.method, "mode": "LOCAL DEVELOPMENT ACCESS"}
            )
        else:
            if reason and is_local_dev_auth_bypass_configured():
                auth_audit.log_event(
                    "LOCAL_DEV_AUTH_BYPASS_REJECTED",
                    "anonymous",
                    request.remote_addr or "127.0.0.1",
                    False,
                    {"reason": reason, "path": request.path, "method": request.method}
                )
            auth_audit.log_event(
                "UNAUTHORIZED_ACCESS",
                "anonymous",
                request.remote_addr or "127.0.0.1",
                False,
                {"path": request.path, "method": request.method}
            )
            return jsonify({
                "success": False,
                "error": "Authentication required. Please log in.",
                "code": 401,
                "setup_required": not credential_store.is_configured()
            }), 401

    # 7. CSRF / Origin Protection for Mutating Requests
    if request.method in ["POST", "PUT", "DELETE", "PATCH"]:
        if auth_method == "cookie":
            origin = request.headers.get("Origin")
            referer = request.headers.get("Referer")
            if not validate_origin(origin, referer):
                auth_audit.log_event(
                    "CSRF_ORIGIN_REJECTED",
                    session.get("username", "unknown"),
                    request.remote_addr or "127.0.0.1",
                    False,
                    {"origin": origin, "referer": referer}
                )
                return jsonify({
                    "success": False,
                    "error": "Forbidden: Untrusted cross-origin request rejected.",
                    "code": 403
                }), 403

            csrf_token = request.headers.get("X-CSRF-Token")
            expected_csrf = session.get("csrf_token")
            if not validate_csrf_token(csrf_token, expected_csrf):
                auth_audit.log_event(
                    "CSRF_VIOLATION",
                    session.get("username", "unknown"),
                    request.remote_addr or "127.0.0.1",
                    False,
                    {"path": request.path}
                )
                return jsonify({
                    "success": False,
                    "error": "Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.",
                    "code": 403
                }), 403
        elif auth_method == "local_dev_bypass":
            # 1. For local dev bypass, ensure any supplied Origin/Referer is strictly loopback
            origin = request.headers.get("Origin")
            referer = request.headers.get("Referer")
            if origin or referer:
                if not validate_origin(origin, referer):
                    auth_audit.log_event(
                        "CSRF_ORIGIN_REJECTED",
                        session.get("username", "unknown"),
                        request.remote_addr or "127.0.0.1",
                        False,
                        {"origin": origin, "referer": referer, "mode": "LOCAL DEVELOPMENT ACCESS"}
                    )
                    return jsonify({
                        "success": False,
                        "error": "Forbidden: Untrusted cross-origin request rejected.",
                        "code": 403
                    }), 403

            # 2. Strict CSRF token validation: mandatory for all mutating requests under dev bypass
            csrf_token = request.headers.get("X-CSRF-Token")
            expected_csrf = session.get("csrf_token")
            if not validate_csrf_token(csrf_token, expected_csrf):
                auth_audit.log_event(
                    "CSRF_VIOLATION",
                    session.get("username", "unknown"),
                    request.remote_addr or "127.0.0.1",
                    False,
                    {"path": request.path, "mode": "LOCAL DEVELOPMENT ACCESS"}
                )
                return jsonify({
                    "success": False,
                    "error": "Forbidden: CSRF verification failed. Missing or invalid X-CSRF-Token header.",
                    "code": 403
                }), 403

    # 8. Elevated Authorization Check for Security Administration Endpoints
    ADMIN_PREFIXES = [
        "/api/shield/policies",
        "/api/shield/actions",
        "/api/shield/trust",
        "/api/shield/devices/enroll",
        "/api/shield/devices/revoke",
        "/api/shield/mode",
        "/api/auth/revoke-all",
    ]
    if any(request.path.startswith(prefix) for prefix in ADMIN_PREFIXES):
        if session.get("role") != "ADMIN":
            auth_audit.log_event(
                "PERMISSION_DENIED",
                session.get("username", "unknown"),
                request.remote_addr or "127.0.0.1",
                False,
                {
                    "path": request.path,
                    "mode": "LOCAL DEVELOPMENT ACCESS" if session.get("is_dev_bypass") else "NORMAL",
                    "required_role": "ADMIN",
                    "user_role": session.get("role")
                }
            )
            return jsonify({
                "success": False,
                "error": "Forbidden: Administrative privileges required.",
                "code": 403
            }), 403

    # 9. Attach session to request context
    request.current_session = session
    request.current_user = session.get("username")
    return None


# ------------------------------------------------------------------------------
# AUTHENTICATION API ROUTES
# ------------------------------------------------------------------------------

@app.route('/api/auth/status', methods=['GET'])
def auth_status():
    """Returns current authentication configuration and session state."""
    configured = credential_store.is_configured()
    session, auth_method = get_request_session()
    if session:
        return jsonify({
            "success": True,
            "configured": configured,
            "authenticated": True,
            "dev_bypass": False,
            "user": {
                "username": session.get("username"),
                "role": session.get("role")
            },
            "csrf_token": session.get("csrf_token")
        }), 200

    # Check for controlled local development authentication bypass
    is_bypass, reason, dev_principal = evaluate_dev_bypass(request, NEXUS_HOST)
    if is_bypass:
        auth_audit.log_event(
            "LOCAL_DEV_AUTH_BYPASS_STATUS",
            dev_principal["username"],
            request.remote_addr or "127.0.0.1",
            True,
            {"mode": "LOCAL DEVELOPMENT ACCESS", "path": request.path}
        )
        return jsonify({
            "success": True,
            "configured": configured,
            "authenticated": True,
            "dev_bypass": True,
            "user": {
                "username": dev_principal["username"],
                "role": dev_principal["role"]
            },
            "csrf_token": dev_principal["csrf_token"]
        }), 200
    elif reason and is_local_dev_auth_bypass_configured():
        auth_audit.log_event(
            "LOCAL_DEV_AUTH_BYPASS_REJECTED",
            "anonymous",
            request.remote_addr or "127.0.0.1",
            False,
            {"reason": reason, "path": request.path}
        )

    return jsonify({
        "success": True,
        "configured": configured,
        "authenticated": False,
        "bootstrap_pending": not configured,
        "dev_bypass": False,
        "user": None,
        "csrf_token": None
    }), 200


@app.route('/api/auth/setup', methods=['POST'])
def auth_setup():
    """Initializes the first-time owner account using the one-time bootstrap token."""
    client_ip = request.remote_addr or "127.0.0.1"
    if rate_limiter.is_rate_limited(client_ip):
        auth_audit.log_event("AUTH_RATE_LIMITED", "setup", client_ip, False)
        return jsonify({"success": False, "error": "Too many failed attempts. Please wait.", "code": 429}), 429

    data = request.get_json(silent=True) or {}
    bootstrap_token = data.get("bootstrap_token", "")
    username = data.get("username", "nexus_admin")
    password = data.get("password", "")

    result = credential_store.complete_setup(bootstrap_token, username, password)
    if not result.get("success"):
        rate_limiter.record_failure(client_ip)
        auth_audit.log_event("AUTH_SETUP_FAILURE", username, client_ip, False, {"error": result.get("error")})
        return jsonify(result), result.get("code", 400)

    rate_limiter.record_success(client_ip)
    auth_audit.log_event("AUTH_SETUP_SUCCESS", username, client_ip, True)

    session_id, csrf_token = session_manager.create_session(username, role="ADMIN")
    resp = make_response(jsonify({
        "success": True,
        "message": "First-time setup completed successfully.",
        "user": {"username": username, "role": "ADMIN"},
        "csrf_token": csrf_token
    }), 200)
    set_session_cookie(resp, session_id)
    return resp


@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    """Authenticates the owner and issues a session cookie and CSRF token."""
    client_ip = request.remote_addr or "127.0.0.1"
    if rate_limiter.is_rate_limited(client_ip):
        auth_audit.log_event("AUTH_RATE_LIMITED", "login", client_ip, False)
        return jsonify({"success": False, "error": "Too many failed attempts. Please wait 5 minutes.", "code": 429}), 429

    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")

    user = credential_store.authenticate(username, password)
    if not user:
        rate_limiter.record_failure(client_ip)
        auth_audit.log_event("AUTH_LOGIN_FAILURE", username, client_ip, False)
        return jsonify({"success": False, "error": "Invalid username or password.", "code": 401}), 401

    rate_limiter.record_success(client_ip)
    session_id, csrf_token = session_manager.create_session(user["username"], role=user.get("role", "ADMIN"))
    auth_audit.log_event("AUTH_LOGIN_SUCCESS", user["username"], client_ip, True)

    resp = make_response(jsonify({
        "success": True,
        "message": "Login successful.",
        "user": user,
        "csrf_token": csrf_token
    }), 200)
    set_session_cookie(resp, session_id)
    return resp


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    """Revokes the current session and clears the session cookie."""
    raw_token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        raw_token = auth_header.split("Bearer ", 1)[1].strip()
    if not raw_token:
        raw_token = request.cookies.get("nexus_session")

    if raw_token:
        session_manager.revoke_session(raw_token)
        auth_audit.log_event("AUTH_LOGOUT", getattr(request, "current_user", "unknown"), request.remote_addr or "127.0.0.1", True)

    resp = make_response(jsonify({
        "success": True,
        "message": "Logged out successfully."
    }), 200)
    clear_session_cookie(resp)
    return resp


@app.route('/api/auth/revoke-all', methods=['POST'])
def auth_revoke_all():
    """Revokes all active sessions for the user."""
    username = getattr(request, "current_user", None)
    count = session_manager.revoke_all_user_sessions(username)
    auth_audit.log_event("AUTH_REVOKED_ALL", username or "unknown", request.remote_addr or "127.0.0.1", True, {"count": count})
    resp = make_response(jsonify({
        "success": True,
        "message": f"All {count} active sessions revoked.",
        "revoked_count": count
    }), 200)
    clear_session_cookie(resp)
    return resp




NEXUS_API_VERSION = "2.4.0-search-failover"

SEARCH_ROUTER_VERSION = "2.0.0-multi-provider"





# ---------------------------------------------------------

# ENVIRONMENT FILE

# ---------------------------------------------------------



ENV_PATH = os.path.join(

    os.path.dirname(__file__),

    '../.env'

)





# ---------------------------------------------------------

# LOAD .ENV

# ---------------------------------------------------------



if os.path.exists(ENV_PATH):



    try:



        with open(

            ENV_PATH,

            'r',

            encoding='utf-8'

        ) as f:



            for line in f:



                line = line.strip()



                if (

                    line

                    and not line.startswith('#')

                    and '=' in line

                ):



                    k, v = line.split(

                        '=',

                        1

                    )



                    key = k.strip()



                    if (

                        key not in os.environ

                        or not os.environ[key]

                    ):



                        os.environ[key] = v.strip()



    except Exception as e:



        print(

            f"[server.py] Error loading .env: {e}"

        )





# ---------------------------------------------------------

# SERVER PORT

# ---------------------------------------------------------



try:
    from core.utils.config_validator import validate_port, validate_host
    PORT, _port_warnings = validate_port(os.environ.get("PORT", 3000))
    NEXUS_HOST, _host_warnings = validate_host(os.environ.get("NEXUS_HOST", "127.0.0.1"))
except Exception:
    try:
        PORT = int(os.environ.get("PORT", 3000))
    except (ValueError, TypeError):
        PORT = 3000
    NEXUS_HOST = os.environ.get("NEXUS_HOST", "127.0.0.1")





# ---------------------------------------------------------

# COMPANION STATUS

# ---------------------------------------------------------



last_companion_active_time = 0





# ---------------------------------------------------------

# COMPANION AUTHENTICATION

# ---------------------------------------------------------



def check_companion_auth():



    auth_header = request.headers.get(

        'Authorization',

        ''

    )



    if (

        not auth_header

        or not auth_header.startswith('Bearer ')

    ):



        return (

            False,

            jsonify({

                "error":

                    "Unauthorized: Missing or invalid token"

            }),

            401

        )





    token = auth_header.split(

        'Bearer ',

        1

    )[1].strip()





    trusted_file = os.path.join(

        os.path.dirname(__file__),

        '../data/trusted_phones.json'

    )





    if not os.path.exists(trusted_file):



        return (

            False,

            jsonify({

                "error":

                    "Unauthorized: No trusted devices paired yet"

            }),

            401

        )





    try:



        with open(

            trusted_file,

            'r',

            encoding='utf-8'

        ) as f:



            tokens = json.load(f)





            if token in tokens:



                global last_companion_active_time



                last_companion_active_time = int(

                    time.time() * 1000

                )



                return (

                    True,

                    None,

                    200

                )





    except Exception as e:



        print(

            f"[server.py] Token auth check error: {e}"

        )





    return (

        False,

        jsonify({

            "error":

                "Unauthorized: Invalid token"

        }),

        401

    )





# ---------------------------------------------------------

# HOME PAGE

# ---------------------------------------------------------



@app.route(
    '/',
    methods=['GET']
)
@app.route(
    '/login',
    methods=['GET']
)
def index():



    hud_path = os.path.join(

        os.path.dirname(__file__),

        '../ultron_hud.html'

    )





    if os.path.exists(hud_path):

        resp = send_from_directory(

            os.path.dirname(hud_path),

            'ultron_hud.html'

        )

        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"

        resp.headers["Pragma"] = "no-cache"

        resp.headers["Expires"] = "0"

        return resp





    return (

        "NEXUS Python Server Running",

        200

    )





@app.route('/api/health', methods=['GET'])

@app.route('/health', methods=['GET'])

def health_check():

    return jsonify({

        "status": "ok",

        "healthy": True,

        "service": "NEXUS Core Python Server",

        "version": NEXUS_API_VERSION if 'NEXUS_API_VERSION' in globals() else "2.4.0",

        "search_router_version": SEARCH_ROUTER_VERSION if 'SEARCH_ROUTER_VERSION' in globals() else "2.0.0",

        "timestamp": time.time()

    }), 200







# ---------------------------------------------------------

# DEVICE STATUS

# ---------------------------------------------------------



cached_device_status = {

    "phoneConnected": False,

    "model": "Unknown Device"

}





def update_device_status_bg():

    global cached_device_status

    while True:

        try:

            from adb_controller.adb_manager import adb_manager

            st = adb_manager.get_device_status(force_refresh=True)

            cached_device_status["phoneConnected"] = bool(st.get("connected"))

            cached_device_status["model"] = st.get("device", {}).get("model", "Unknown Device")

            cached_device_status["status"] = st.get("status", "OFFLINE")

            cached_device_status["battery"] = st.get("device", {}).get("battery", "--")

            cached_device_status["wifi"] = st.get("device", {}).get("wifi", "Disconnected")

        except Exception:

            cached_device_status["phoneConnected"] = False

            cached_device_status["model"] = "No Device Detected"

            cached_device_status["status"] = "OFFLINE"

        time.sleep(5.0)





if os.environ.get("NEXUS_TEST_MODE") != "1":
    threading.Thread(
        target=update_device_status_bg,
        daemon=True
    ).start()





# ---------------------------------------------------------

# PHONE CONTROL & ADB MANAGEMENT APIS

# ---------------------------------------------------------



@app.route('/api/phone/status', methods=['GET'])

def get_phone_status():

    try:

        from adb_controller.adb_manager import adb_manager

        force = request.args.get('refresh', 'false').lower() == 'true'

        st = adb_manager.get_device_status(force_refresh=force)

        return jsonify({

            "success": True,

            **st

        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "connected": False,

            "status": "OFFLINE",

            "state_label": "OFFLINE",

            "error": str(e),

            "device": {

                "model": "No Device Detected",

                "battery": "--",

                "wifi": "Disconnected"

            }

        }), 200





@app.route('/api/phone/apps', methods=['GET'])

def get_phone_apps():

    try:

        from adb_controller.adb_manager import adb_manager

        serial = request.args.get('serial')

        apps = adb_manager.get_installed_apps(serial=serial)

        return jsonify({

            "success": True,

            "status": "decommissioned",

            "message": "Generic PC application launching is decommissioned in favor of NEXUS Shield.",

            "count": len(apps),

            "apps": apps

        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "apps": [],

            "error": str(e)

        }), 200





@app.route('/api/phone/action', methods=['POST'])

def execute_phone_action():

    try:

        from adb_controller.adb_manager import adb_manager

        data = request.get_json(silent=True) or {}

        action = data.get("action")

        serial = data.get("serial")

        if not action:

            return jsonify({

                "success": False,

                "error": "Missing 'action' parameter."

            }), 400



        result = adb_manager.execute_action(action, serial=serial)

        status_code = 200 if result.get("success") else 400

        return jsonify(result), status_code

    except Exception as e:

        return jsonify({

            "success": False,

            "error": str(e)

        }), 500





@app.route('/api/phone/open-app', methods=['POST'])

def open_phone_app():

    try:

        from adb_controller.adb_manager import adb_manager

        data = request.get_json(silent=True) or {}

        package = data.get("package") or data.get("app")

        serial = data.get("serial")

        if not package:

            return jsonify({

                "success": False,

                "error": "Missing 'package' or 'app' parameter."

            }), 400



        result = adb_manager.open_app(package, serial=serial)

        status_code = 200 if result.get("success") else 400

        return jsonify(result), status_code

    except Exception as e:

        return jsonify({

            "success": False,

            "error": str(e)

        }), 500





@app.route('/api/phone/refresh', methods=['POST'])

def refresh_phone_status():

    try:

        from adb_controller.adb_manager import adb_manager

        st = adb_manager.get_device_status(force_refresh=True)

        return jsonify({

            "success": True,

            **st

        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "error": str(e)

        }), 500





# ---------------------------------------------------------

# PC CONTROL & SYSTEM TELEMETRY APIS

# ---------------------------------------------------------



@app.route('/api/pc/status', methods=['GET'])

def get_pc_status():

    try:

        from laptop_controller.laptop_controller import laptop_controller

        telem = laptop_controller.get_telemetry()

        return jsonify({

            "success": True,

            "status": telem.get("status", "ONLINE"),

            "connected": telem.get("connected", True),

            "hostname": telem.get("hostname", "Host PC"),

            "os": telem.get("os", "Windows")

        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "status": "OFFLINE",

            "connected": False,

            "error": str(e)

        }), 200





@app.route('/api/pc/telemetry', methods=['GET'])

def get_pc_telemetry():

    try:

        from laptop_controller.laptop_controller import laptop_controller

        telem = laptop_controller.get_telemetry()

        return jsonify(telem), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "status": "OFFLINE",

            "connected": False,

            "error": str(e)

        }), 200





@app.route('/api/pc/apps', methods=['GET'])

def get_pc_apps():

    try:

        from laptop_controller.laptop_controller import laptop_controller

        apps = laptop_controller.get_allowlisted_apps()

        return jsonify({
            'success': True,
            'status': 'decommissioned',
            'message': 'Generic PC application launching is decommissioned in favor of NEXUS Shield.',
            'count': len(apps),
            'apps': apps
        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "apps": [],

            "error": str(e)

        }), 200





@app.route('/api/pc/processes', methods=['GET'])

def get_pc_processes():

    try:

        from laptop_controller.laptop_controller import laptop_controller

        limit = request.args.get('limit', 10, type=int)

        procs = laptop_controller.get_processes(limit=limit)

        return jsonify({

            "success": True,

            "count": len(procs),

            "processes": procs

        }), 200

    except Exception as e:

        return jsonify({

            "success": False,

            "processes": [],

            "error": str(e)

        }), 200





@app.route('/api/pc/action', methods=['POST'])
def execute_pc_action():
    # Sub-Phase 1.5: Generic PC Control Decommissioning
    # Remote surveillance & OS manipulation endpoints fail closed and are decommissioned.
    data = request.get_json(silent=True) or {}
    action = data.get("action", "unknown")
    return jsonify({
        "success": False,
        "status": "decommissioned",
        "error": f"Privileged PC Control action '{action}' has been permanently decommissioned and contained for security hardening. Defensive responses must route through /api/shield/actions.",
        "action": action,
        "contained": True,
        "code": 403
    }), 403

@app.route('/api/pc/open-app', methods=['POST'])
def open_pc_app():
    # Sub-Phase 1.5: Generic PC Control Decommissioning
    # Remote application launching endpoints fail closed and are decommissioned.
    data = request.get_json(silent=True) or {}
    app_name = data.get("app") or data.get("app_name") or data.get("name") or "unknown"
    return jsonify({
        "success": False,
        "status": "decommissioned",
        "error": f"Privileged application launching for '{app_name}' has been permanently decommissioned and contained for security hardening.",
        "app": app_name,
        "contained": True,
        "code": 403
    }), 403

@app.route('/api/tasks', methods=['GET'])

def get_tasks_endpoint():

    try:

        from core.task_service import task_service

        filter_type = request.args.get('filter')

        res = task_service.get_tasks(filter_type=filter_type)

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "tasks": [], "error": str(e)}), 500





@app.route('/api/tasks', methods=['POST'])

def create_task_endpoint():

    try:

        from core.task_service import task_service

        data = request.get_json(silent=True) or {}

        title = data.get("title", "")

        due_date = data.get("dueDate") or data.get("due_date") or ""

        priority = data.get("priority", "Medium")

        

        res = task_service.create_task(title=title, due_date=due_date, priority=priority)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/tasks/<task_id>', methods=['PUT'])

def update_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        data = request.get_json(silent=True) or {}

        res = task_service.update_task(task_id, data)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/tasks/<task_id>/toggle', methods=['PATCH', 'POST'])

def toggle_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        res = task_service.toggle_task(task_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/tasks/<task_id>', methods=['DELETE'])

def delete_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        res = task_service.delete_task(task_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS CALENDAR & EVENTS API

# ---------------------------------------------------------



@app.route('/api/calendar', methods=['GET'])

@app.route('/api/calendar/events', methods=['GET'])

def get_calendar_events():

    try:

        from core.calendar_service import calendar_service

        filter_type = request.args.get('filter')

        res = calendar_service.get_events(filter_type=filter_type)

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "events": [], "error": str(e)}), 500





@app.route('/api/calendar/events', methods=['POST'])

def create_calendar_event():

    try:

        from core.calendar_service import calendar_service

        data = request.get_json(silent=True) or {}

        title = data.get("title", "")

        start = data.get("start", "")

        end = data.get("end")

        all_day = data.get("allDay", False) or data.get("all_day", False)

        description = data.get("description", "")

        location = data.get("location", "")

        reminder_minutes = data.get("reminderMinutes", data.get("reminder_minutes", 0))



        res = calendar_service.create_event(

            title=title,

            start=start,

            end=end,

            all_day=all_day,

            description=description,

            location=location,

            reminder_minutes=reminder_minutes

        )

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/calendar/events/<event_id>', methods=['PUT'])

def update_calendar_event(event_id):

    try:

        from core.calendar_service import calendar_service

        data = request.get_json(silent=True) or {}

        res = calendar_service.update_event(event_id, data)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/calendar/events/<event_id>', methods=['DELETE'])

def delete_calendar_event(event_id):

    try:

        from core.calendar_service import calendar_service

        res = calendar_service.delete_event(event_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/calendar/reminders/pending', methods=['GET'])

def get_pending_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        reminders = calendar_service.get_pending_reminders()

        return jsonify({"success": True, "reminders": reminders}), 200

    except Exception as e:

        return jsonify({"success": False, "reminders": [], "error": str(e)}), 500





@app.route('/api/calendar/reminders/ack', methods=['POST'])

def acknowledge_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        data = request.get_json(silent=True) or {}

        ids = data.get("ids", [])

        calendar_service.acknowledge_reminders(ids)

        return jsonify({"success": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/calendar/reminders/check', methods=['GET', 'POST'])

def check_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        fired = calendar_service.check_and_trigger_reminders()

        return jsonify({"success": True, "fired": fired}), 200

    except Exception as e:

        return jsonify({"success": False, "fired": [], "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS UNIFIED LOCATION API

# ---------------------------------------------------------



@app.route('/api/location/current', methods=['GET'])

def get_current_location_endpoint():

    try:

        from core.location_service import location_service

        loc = location_service.get_current_location()

        if not loc:

            return jsonify({

                "success": False,

                "location": None,

                "message": "Location access is unavailable. Please enable location or choose a location."

            }), 200

        return jsonify({

            "success": True,

            "location": loc

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/location/update', methods=['POST'])

def update_location_endpoint():

    try:

        from core.location_service import location_service

        data = request.get_json(silent=True) or {}

        lat = data.get("latitude") or data.get("lat")

        lon = data.get("longitude") or data.get("lon") or data.get("lng")

        source = data.get("source", "browser-geolocation")

        name = data.get("name")

        city = data.get("city")

        region = data.get("region") or data.get("state")

        country = data.get("country")



        if lat is None or lon is None:

            return jsonify({"success": False, "error": "Missing latitude or longitude."}), 400



        loc = location_service.update_location(

            latitude=float(lat),

            longitude=float(lon),

            source=source,

            name=name,

            city=city,

            region=region,

            country=country

        )

        return jsonify({"success": True, "location": loc}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/location/manual', methods=['POST'])

def manual_location_endpoint():

    try:

        from core.location_service import location_service

        data = request.get_json(silent=True) or {}

        query = data.get("query") or data.get("city") or data.get("location")

        if not query:

            return jsonify({"success": False, "error": "Missing query parameter."}), 400



        loc = location_service.set_manual_location(query)

        if not loc:

            return jsonify({"success": False, "error": f"Could not resolve location for '{query}'."}), 400

        return jsonify({"success": True, "location": loc}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/location/clear', methods=['POST'])

def clear_location_endpoint():

    try:

        from core.location_service import location_service

        location_service.clear_location()

        return jsonify({"success": True, "message": "Location cleared."}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS REAL-TIME WEATHER API

# ---------------------------------------------------------



@app.route('/api/weather', methods=['GET'])

@app.route('/api/weather/current', methods=['GET'])

def get_weather():

    try:

        from core.weather_service import weather_service

        from core.location_service import location_service

        lat_str = request.args.get('lat') or request.args.get('latitude')

        lon_str = request.args.get('lon') or request.args.get('lng') or request.args.get('longitude')

        city = request.args.get('city') or request.args.get('q') or request.args.get('location')



        if lat_str is not None and lon_str is not None:

            try:

                lat = float(lat_str)

                lon = float(lon_str)

                res = weather_service.get_weather_by_coords(latitude=lat, longitude=lon)

                return jsonify(res), 200

            except ValueError:

                return jsonify({"success": False, "error": "Invalid coordinates format."}), 400



        if city:

            res = weather_service.get_weather_by_city(city_name=city)

            status_code = 200 if res.get("success") else 400

            return jsonify(res), status_code



        # If neither provided, use the unified LocationService

        res = weather_service.get_weather_for_current_location()

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS REAL-TIME NEWS API

# ---------------------------------------------------------



@app.route('/api/news', methods=['GET', 'POST'])

@app.route('/api/news/latest', methods=['GET'])

def get_latest_news_api():

    try:

        from core.news_service import news_service

        if request.method == 'POST':

            data = request.json or {}

            category = data.get('category') or data.get('topic') or 'general'

            topic = data.get('topic')

            location_name = data.get('location') or data.get('location_name')

            use_location = data.get('use_location', False)

            bypass_cache = data.get('refresh', False) or data.get('bypass_cache', False)

        else:

            category = request.args.get('category') or request.args.get('topic') or 'general'

            topic = request.args.get('topic') or request.args.get('q')

            location_name = request.args.get('location') or request.args.get('city')

            use_location = request.args.get('use_location', '').lower() in ['true', '1', 'yes']

            bypass_cache = request.args.get('refresh', '').lower() in ['true', '1', 'yes'] or request.args.get('bypass_cache', '').lower() in ['true', '1', 'yes']



        res = news_service.get_latest_news(

            category=category,

            topic=topic,

            location_name=location_name,

            use_location=use_location,

            bypass_cache=bypass_cache

        )

        status_code = 200 if res.get("success") else (400 if res.get("status") != "LOCATION_UNAVAILABLE" else 200)

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "articles": []}), 500





@app.route('/api/news/refresh', methods=['POST', 'GET'])

def refresh_news_api():

    try:

        from core.news_service import news_service

        category = request.args.get('category') or 'general'

        if request.is_json and request.json:

            category = request.json.get('category') or category

        res = news_service.get_latest_news(category=category, bypass_cache=True)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "articles": []}), 500





@app.route('/api/news/categories', methods=['GET'])

def get_news_categories():

    categories = [

        {"id": "general", "label": "General News"},

        {"id": "technology", "label": "Technology"},

        {"id": "ai", "label": "Artificial Intelligence"},

        {"id": "business", "label": "Business & Finance"},

        {"id": "science", "label": "Science"},

        {"id": "india", "label": "India"},

        {"id": "tamil nadu", "label": "Tamil Nadu"},

        {"id": "world", "label": "World"}

    ]

    return jsonify({"success": True, "categories": categories}), 200





# ---------------------------------------------------------

# STATUS API

# ---------------------------------------------------------





# ---------------------------------------------------------

# API PROVIDER HEALTH & MONITORING

# ---------------------------------------------------------





# ---------------------------------------------------------

# FAST RESEARCH ENGINE ENDPOINT

# ---------------------------------------------------------



@app.route(
    '/api/research/fast',
    methods=['POST']
)
def fast_research():
    data = request.json or {}
    query = data.get("query") or data.get("message") or ""
    history = data.get("history") or []
    if not query.strip():
        return jsonify({"success": False, "error": "Query cannot be empty"}), 400

    # Extract incoming X-Search-Timeout request header and forward safely to SearchProviderRouter
    raw_timeout = request.headers.get("X-Search-Timeout")

    from core.providers import provider_manager
    from core.providers.search_router import clamp_search_timeout
    from core.research import fast_research_engine
    from core.utils.json_safe import to_json_safe

    router = getattr(provider_manager, "search_router", None)
    if router is not None and hasattr(router, "set_request_timeout"):
        clamped_timeout = clamp_search_timeout(raw_timeout)
        router.set_request_timeout(clamped_timeout)

    try:
        result = fast_research_engine.research_and_synthesize(
            query,
            conversation_history=history
        )
        return jsonify(to_json_safe(result))
    finally:
        if router is not None and hasattr(router, "clear_request_timeout"):
            router.clear_request_timeout()





# ---------------------------------------------------------

# DEEP RESEARCH ENGINE ENDPOINT (XKIRO POWERED)

# ---------------------------------------------------------



@app.route('/api/research', methods=['POST'])

@app.route('/api/research/run', methods=['POST'])

def api_run_research():

    data = request.json or {}

    question = (data.get("question") or data.get("query") or data.get("message") or "").strip()

    raw_depth = data.get("depth")

    request_id = data.get("requestId") or data.get("request_id") or f"req-{int(time.time()*1000)}"



    if not question:

        return jsonify({"success": False, "error": "Research question cannot be empty.", "requestId": request_id}), 400



    if raw_depth is not None:

        if not isinstance(raw_depth, str) or raw_depth.lower().strip() not in ["quick", "standard", "deep"]:

            return jsonify({"success": False, "error": "Invalid research depth.", "requestId": request_id}), 400

        depth = raw_depth.lower().strip()

    else:

        depth = "standard"



    try:

        from services.research import run_research

        from core.utils.json_safe import to_json_safe

        result = run_research(question=question, depth=depth)

        result["requestId"] = request_id

        if "metadata" in result and isinstance(result["metadata"], dict):

            result["metadata"]["requestId"] = request_id

        safe_result = to_json_safe(result)

        return jsonify(safe_result)

    except Exception as err:

        err_msg = str(err)

        print(f"[Research Engine Error] {err_msg}")

        user_error = "Research couldn't complete due to an internal response-format error." if ("JSON serializable" in err_msg or "is not JSON serializable" in err_msg) else f"Research Engine error: {err_msg}"

        return jsonify({

            "success": False,

            "error": user_error,

            "report": None,

            "sources": [],

            "requestId": request_id,

            "metadata": {"warnings": [err_msg], "requestId": request_id, "internal_error": err_msg}

        }), 500





@app.route(

    '/health',

    methods=['GET']

)

def get_health_root():

    from core.providers import provider_manager

    return jsonify({

        "status": "HEALTHY",

        "system": "NEXUS",

        "timestamp": time.strftime('%Y-%m-%d %H:%M:%S'),

        "providers": provider_manager.get_all_health()

    }), 200





@app.route(

    '/api/health/providers',

    methods=['GET']

)

def get_provider_health():

    from core.providers import provider_manager

    return jsonify(provider_manager.get_all_health())





@app.route(

    '/api/diagnostics/routing',

    methods=['GET']

)

def get_routing_diagnostics():

    from core.routing import model_router

    return jsonify(model_router.get_diagnostics())





@app.route(

    '/api/diagnostics/system-check',

    methods=['GET']

)

def run_system_check_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_system_check())





@app.route(

    '/api/diagnostics/quick-check',

    methods=['GET']

)

def run_quick_check_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_check())





@app.route(

    '/api/diagnostics/health/full',

    methods=['GET']

)

def run_full_health_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_health_check())





@app.route(

    '/api/diagnostics/performance',

    methods=['GET']

)

def run_performance_report_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_performance_benchmark())









@app.route(

    '/api/status',

    methods=['GET']

)

def get_status():



    global last_companion_active_time

    global cached_device_status





    companion_connected = (

        int(time.time() * 1000)

        - last_companion_active_time

    ) < 15000





    phone_connected = cached_device_status.get(

        "phoneConnected",

        False

    )





    model = cached_device_status.get(

        "model",

        "Unknown Device"

    )





    return jsonify({



        "phoneConnected":

            phone_connected,



        "companionConnected":

            companion_connected,



        "model":

            model,



        "status":

            "CONNECTED"

            if phone_connected

            else "DISCONNECTED",



        "error":

            None,



        "activeApp":

            "None",



        "mode":

            "CHAT",



        "ollamaOnline":

            True,



        "researchActive":

            False,



        "timestamp":

            int(time.time() * 1000)

    })





# ---------------------------------------------------------

# TAVILY UPDATES

# ---------------------------------------------------------



@app.route(

    '/api/tavily/updates',

    methods=['GET', 'POST']

)

def tavily_updates():

    try:

        data = (

            request.json or {}

            if request.method == 'POST'

            else {}

        )

        query = (

            data.get("query")

            or request.args.get("query")

            or "latest technology world news updates"

        )



        from core.providers import provider_manager

        search_res = provider_manager.search_web(query, max_results=5)



        raw_results = search_res.get("results", [])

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



        if updates:

            return jsonify({

                "success": True,

                "updates": updates,

                "provider": search_res.get("provider", "search_router")

            })

        else:

            return jsonify({

                "success": False,

                "updates": [],

                "error": "Live web updates are temporarily unavailable."

            }), 200



    except Exception as e:

        print(f"[server.py] Tavily updates error: {e}")

        return jsonify({

            "success": False,

            "updates": [],

            "error": "Live web updates are temporarily unavailable."

        }), 200





# ---------------------------------------------------------

# BRAIN CONFIG

# ---------------------------------------------------------



@app.route(

    '/api/brain/config',

    methods=['GET']

)

def get_brain_config():



    # IMPORTANT:

    # Never send API secret values to the frontend.



    return jsonify({



        "geminiConfigured":

            bool(

                os.environ.get(

                    "GEMINI_API_KEY",

                    ""

                )

            ),



        "tavilyConfigured":

            bool(

                os.environ.get(

                    "TAVILY_API_KEY",

                    ""

                )

            ),



        "ollamaHost":

            os.environ.get(

                "OLLAMA_HOST",

                "localhost"

            ),



        "ollamaPort":

            int(

                os.environ.get(

                    "OLLAMA_PORT",

                    11434

                )

            ),



        "ollamaModel":

            os.environ.get(

                "OLLAMA_MODEL",

                "qwen3:4b"

            ),



        "llmProvider":

            os.environ.get(

                "LLM_PROVIDER",

                "gemini"

                if os.environ.get(

                    "GEMINI_API_KEY"

                )

                else "local"

            ),



        "ollamaOnline":

            True

    })





# ---------------------------------------------------------

# UPDATE BRAIN CONFIG

# ---------------------------------------------------------



@app.route(

    '/api/brain/config',

    methods=['POST']

)

def update_brain_config():



    try:



        data = request.json or {}





        gemini_api_key = data.get(

            "geminiApiKey"

        )



        tavily_api_key = data.get(

            "tavilyApiKey"

        )



        ollama_model = data.get(

            "ollamaModel"

        )



        llm_provider = data.get(

            "llmProvider"

        )





        env_content = ""





        if os.path.exists(ENV_PATH):



            with open(

                ENV_PATH,

                'r',

                encoding='utf-8'

            ) as f:



                env_content = f.read()





        if gemini_api_key is not None:



            os.environ[

                "GEMINI_API_KEY"

            ] = gemini_api_key





            if "GEMINI_API_KEY=" in env_content:



                import re



                env_content = re.sub(

                    r'GEMINI_API_KEY=.*',

                    f'GEMINI_API_KEY={gemini_api_key}',

                    env_content

                )



            else:



                env_content += (

                    f"\nGEMINI_API_KEY={gemini_api_key}"

                )





        if tavily_api_key is not None:



            os.environ[

                "TAVILY_API_KEY"

            ] = tavily_api_key





            if "TAVILY_API_KEY=" in env_content:



                import re



                env_content = re.sub(

                    r'TAVILY_API_KEY=.*',

                    f'TAVILY_API_KEY={tavily_api_key}',

                    env_content

                )



            else:



                env_content += (

                    f"\nTAVILY_API_KEY={tavily_api_key}"

                )





        if ollama_model is not None:



            os.environ[

                "OLLAMA_MODEL"

            ] = ollama_model





            if "OLLAMA_MODEL=" in env_content:



                import re



                env_content = re.sub(

                    r'OLLAMA_MODEL=.*',

                    f'OLLAMA_MODEL={ollama_model}',

                    env_content

                )



            else:



                env_content += (

                    f"\nOLLAMA_MODEL={ollama_model}"

                )





        if llm_provider is not None:



            os.environ[

                "LLM_PROVIDER"

            ] = llm_provider





            if "LLM_PROVIDER=" in env_content:



                import re



                env_content = re.sub(

                    r'LLM_PROVIDER=.*',

                    f'LLM_PROVIDER={llm_provider}',

                    env_content

                )



            else:



                env_content += (

                    f"\nLLM_PROVIDER={llm_provider}"

                )





        with open(

            ENV_PATH,

            'w',

            encoding='utf-8'

        ) as f:



            f.write(env_content)





        return jsonify({



            "success":

                True,



            "message":

                "AI Brain & Gemini / Tavily API settings updated successfully."

        })





    except Exception as e:



        return jsonify({



            "success":

                False,



            "error":

                str(e)

        }), 500





# ---------------------------------------------------------

# MAPS / PLACES

# ---------------------------------------------------------



@app.route(

    '/api/places/nearby',

    methods=['GET', 'POST']

)

@app.route(

    '/api/maps/places',

    methods=['GET', 'POST']

)

@app.route(

    '/api/nearby',

    methods=['GET', 'POST']

)

def get_maps_places():



    try:



        from core.maps_places_service import (

            maps_places_service

        )





        data = (

            request.json or {}

            if request.method == 'POST'

            else {}

        )





        query = (

            data.get("query")

            or request.args.get("query")

            or "coffee shop"

        )





        category = (

            data.get("category")

            or request.args.get("category")

            or "place"

        )





        location_name = (

            data.get("location_name")

            or request.args.get("location_name")

        )





        lat = (

            data.get("latitude")

            or (

                float(

                    request.args.get(

                        "latitude"

                    )

                )

                if request.args.get(

                    "latitude"

                )

                else None

            )

        )





        lon = (

            data.get("longitude")

            or (

                float(

                    request.args.get(

                        "longitude"

                    )

                )

                if request.args.get(

                    "longitude"

                )

                else None

            )

        )





        is_nearest = (

            data.get(

                "is_nearest",

                False

            )

            or request.args.get(

                "is_nearest"

            ) == "true"

        )





        is_directions = (

            data.get(

                "is_directions",

                False

            )

            or request.args.get(

                "is_directions"

            ) == "true"

        )



        location_source = (

            data.get("location_source")

            or request.args.get("location_source")

        )



        if lat is not None and lon is not None:

            print("----------------------------------------")

            print(f"[NEARBY REQUEST]\nquery = {query}\nlatitude = {lat}\nlongitude = {lon}\nlocation_source = {location_source}")

            print("----------------------------------------")



        result = maps_places_service.search_places(

            query=query,

            category=category,

            location_name=location_name,

            latitude=lat,

            longitude=lon,

            location_source=location_source,

            is_nearest=is_nearest,

            is_directions=is_directions

        )





        return jsonify(result)





    except Exception as e:



        print(

            f"[server.py] Maps/Places error: {e}"

        )





        return jsonify({



            "success":

                False,



            "error":

                str(e),



            "places":

                [],



            "reply":

                "Failed to search places."

        }), 500





# ---------------------------------------------------------

# DOCUMENT UNDERSTANDING & OCR

# ---------------------------------------------------------



@app.route(

    '/api/document/understand',

    methods=['GET', 'POST']

)

def process_document_understanding():

    try:

        from core.document_service import document_service



        data = (request.json or {}) if request.method == 'POST' else {}

        file_data = data.get("file_data") or data.get("file") or data.get("image_data") or data.get("image") or request.args.get("file_data")

        file_name = data.get("file_name") or data.get("name") or request.args.get("file_name")

        file_type = data.get("file_type") or data.get("type") or request.args.get("file_type")

        question = data.get("question") or data.get("message") or request.args.get("question") or request.args.get("message") or ""

        conversation_id = data.get("conversationId") or data.get("conversation_id") or request.args.get("conversationId")



        if not file_data and not question:

            return jsonify({

                "success": False,

                "error": "No file data or question provided in request.",

                "reply": "Please provide a document or image for me to understand."

            }), 400



        result = document_service.process_file_query(

            file_data=file_data,

            file_name=file_name,

            file_type=file_type,

            user_question=question,

            conversation_id=conversation_id

        )



        return jsonify(result)



    except Exception as e:

        print(f"[server.py] Document understanding endpoint error: {e}")

        return jsonify({

            "success": False,

            "error": str(e),

            "reply": f"Sorry, I had trouble processing that document: {e}"

        }), 500





@app.route(

    '/api/ocr',

    methods=['GET', 'POST']

)

def process_ocr():

    try:

        from core.document_service import document_service



        data = request.json or {}

        image_data = (

            data.get("image_data")

            or data.get("image")

            or data.get("file_data")

            or data.get("file")

        )

        file_name = data.get("file_name") or data.get("name")

        question = (

            data.get("question")

            or data.get("message")

            or ""

        )

        conversation_id = data.get("conversationId") or data.get("conversation_id")



        if not image_data and not question:

            return jsonify({

                "success": False,

                "error": "No image or document data provided in request.",

                "reply": "Please provide an image or document."

            }), 400



        result = document_service.process_file_query(

            file_data=image_data,

            file_name=file_name,

            file_type="image",

            user_question=question,

            conversation_id=conversation_id

        )



        return jsonify(result)



    except Exception as e:

        print(f"[server.py] OCR endpoint error: {e}")

        return jsonify({

            "success": False,

            "error": str(e),

            "reply": f"OCR processing failed: {e}"

        }), 500





# ---------------------------------------------------------

# NEXUS DOCUMENT INTELLIGENCE API (RESTful Endpoints)

# ---------------------------------------------------------



@app.route('/api/documents/upload', methods=['POST'])

def api_documents_upload():

    try:

        from core.document_service import document_service

        data = request.json or {}

        file_data = data.get("file_data") or data.get("file")

        file_name = data.get("file_name") or data.get("filename") or "document"

        file_type = data.get("file_type") or data.get("mime_type")

        conversation_id = data.get("conversationId") or data.get("conversation_id")

        question = data.get("question") or data.get("message") or ""



        if not file_data:

            return jsonify({"success": False, "error": "No file_data provided."}), 400



        result = document_service.process_file_query(

            file_data=file_data,

            file_name=file_name,

            file_type=file_type,

            user_question=question,

            conversation_id=conversation_id

        )

        return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/documents/query', methods=['POST'])

def api_documents_query():

    try:

        from core.document_service import document_service

        data = request.json or {}

        question = data.get("question") or data.get("message") or ""

        file_id = data.get("file_id") or data.get("fileId")

        file_ids = data.get("file_ids") or ([file_id] if file_id else None)

        conversation_id = data.get("conversationId") or data.get("conversation_id")



        if not question:

            return jsonify({"success": False, "error": "No question provided."}), 400



        if file_ids:

            qa_res = document_service.query_files(file_ids=file_ids, question=question, session_id=conversation_id)

            return jsonify(qa_res.to_dict())

        else:

            result = document_service.process_file_query(

                user_question=question,

                conversation_id=conversation_id

            )

            return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/documents/summarize', methods=['POST'])

def api_documents_summarize():

    try:

        from core.document_service import document_service

        data = request.json or {}

        file_id = data.get("file_id") or data.get("fileId")

        conversation_id = data.get("conversationId") or data.get("conversation_id")



        if file_id:

            res = document_service.summarize_file(file_id=file_id, session_id=conversation_id)

            return jsonify(res.to_dict())

        else:

            result = document_service.process_file_query(

                user_question="Summarize this document and list key findings",

                conversation_id=conversation_id

            )

            return jsonify(result)

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/documents/clear', methods=['POST'])

def api_documents_clear():

    try:

        from core.document_service import document_service

        data = request.json or {}

        conversation_id = data.get("conversationId") or data.get("conversation_id")

        document_service.clear_session_document(conversation_id)

        return jsonify({"success": True, "message": "Document session cleared."})

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SECURE FILES & VAULT API

# ---------------------------------------------------------



@app.route('/api/vault/files', methods=['GET'])

@app.route('/api/files', methods=['GET'])

def get_vault_files():

    try:

        from core.vault_service import vault_service

        q = request.args.get('q') or request.args.get('query') or request.args.get('search')

        category = request.args.get('category')

        sort_by = request.args.get('sort_by') or 'uploaded_at'

        order = request.args.get('order') or 'desc'

        files = vault_service.list_files(query=q, category=category, sort_by=sort_by, order=order)

        stats = vault_service.get_file_stats()

        return jsonify({"success": True, "files": files, "count": len(files), "stats": stats}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "files": []}), 500





@app.route('/api/vault/stats', methods=['GET'])

def get_vault_stats():

    try:

        from core.vault_service import vault_service

        stats = vault_service.get_file_stats()

        return jsonify({"success": True, "stats": stats}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/upload', methods=['POST'])

@app.route('/api/upload', methods=['POST'])

def upload_vault_file():

    try:

        from core.vault_service import vault_service

        import base64



        # 1. Multi-part form-data

        if 'file' in request.files:

            uploaded_f = request.files['file']

            if not uploaded_f.filename:

                return jsonify({"success": False, "error": "No file selected."}), 400

            file_bytes = uploaded_f.read()

            mime_type = uploaded_f.mimetype or 'application/octet-stream'

            file_meta = vault_service.save_file(file_bytes, uploaded_f.filename, mime_type=mime_type)

            return jsonify({"success": True, "file": file_meta, "message": "File uploaded to Vault successfully."}), 201



        # 2. JSON Payload (Base64 data or Data URI)

        data = request.json or {}

        file_data = data.get("file_data") or data.get("file") or data.get("data")

        file_name = data.get("file_name") or data.get("name") or "uploaded_file"

        mime_type = data.get("file_type") or data.get("mime_type")



        if not file_data:

            return jsonify({"success": False, "error": "No file content provided."}), 400



        # Decode base64

        if isinstance(file_data, str) and file_data.startswith("data:"):

            header, b64_str = file_data.split(",", 1)

            if not mime_type and ";" in header:

                mime_type = header.split(";", 1)[0].replace("data:", "")

            file_bytes = base64.b64decode(b64_str)

        elif isinstance(file_data, str):

            file_bytes = base64.b64decode(file_data)

        else:

            return jsonify({"success": False, "error": "Invalid file data format."}), 400



        file_meta = vault_service.save_file(file_bytes, file_name, mime_type=mime_type)

        return jsonify({"success": True, "file": file_meta, "message": "File uploaded to Vault successfully."}), 201



    except ValueError as ve:

        return jsonify({"success": False, "error": str(ve)}), 400

    except PermissionError as pe:

        return jsonify({"success": False, "error": str(pe)}), 403

    except Exception as e:

        print(f"[server.py] Vault upload error: {e}")

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/files/<file_id>', methods=['GET'])

def get_vault_file_meta(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        return jsonify({"success": True, "file": meta}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/files/<file_id>/content', methods=['GET'])

def get_vault_file_content(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.get_file_content(file_id)

        status_code = 200 if res.get("success") else 404

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/view/<file_id>', methods=['GET'])

def view_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        target_path = vault_service._validate_safe_path(meta['storage_filename'])

        if not os.path.exists(target_path):

            return jsonify({"success": False, "error": "File missing on disk."}), 404

        return send_from_directory(

            vault_service.vault_dir,

            meta['storage_filename'],

            mimetype=meta.get('mime_type', 'application/octet-stream'),

            as_attachment=False

        )

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/download/<file_id>', methods=['GET'])

def download_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        meta = vault_service.get_file(file_id)

        if not meta:

            return jsonify({"success": False, "error": "File not found."}), 404

        target_path = vault_service._validate_safe_path(meta['storage_filename'])

        if not os.path.exists(target_path):

            return jsonify({"success": False, "error": "File missing on disk."}), 404

        return send_from_directory(

            vault_service.vault_dir,

            meta['storage_filename'],

            mimetype=meta.get('mime_type', 'application/octet-stream'),

            as_attachment=True,

            download_name=meta.get('name', 'download')

        )

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/files/<file_id>', methods=['PUT', 'PATCH'])

def rename_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        data = request.json or {}

        new_name = data.get("name") or data.get("filename")

        if not new_name:

            return jsonify({"success": False, "error": "New name required."}), 400

        res = vault_service.rename_file(file_id, new_name)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/files/<file_id>', methods=['DELETE'])

def delete_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.delete_file(file_id)

        status_code = 200 if res.get("success") else 404

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/vault/files/<file_id>/summarize', methods=['POST'])

def summarize_vault_file(file_id):

    try:

        from core.vault_service import vault_service

        res = vault_service.summarize_file(file_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# =========================================================

# AI IMAGE GENERATION & VAULT ENDPOINTS

# =========================================================



@app.route('/api/image/generate', methods=['POST'])

@app.route('/api/generate-image', methods=['POST'])

def api_generate_image():

    try:

        data = request.json or {}

        prompt = data.get("prompt") or data.get("query") or data.get("message") or ""

        width = int(data.get("width") or 1024)

        height = int(data.get("height") or 1024)

        model = data.get("model") or "flux"

        style = data.get("style") or None



        from core.image_service import image_service

        result = image_service.generate_image(

            prompt=prompt,

            width=width,

            height=height,

            model=model,

            style=style

        )

        status_code = 200 if result.get("success") else 500

        return jsonify(result), status_code

    except Exception as e:

        print(f"[server.py] Image generation endpoint error: {e}")

        return jsonify({

            "success": False,

            "status": "error",

            "error": str(e),

            "reply": f"Image generation error: {e}"

        }), 500





@app.route('/api/image/history', methods=['GET'])

def api_image_history():

    try:

        limit = int(request.args.get("limit", 50))

        from core.image_service import image_service

        history = image_service.get_history(limit=limit)

        return jsonify({

            "success": True,

            "history": history

        })

    except Exception as e:

        return jsonify({

            "success": False,

            "error": str(e),

            "history": []

        }), 500





@app.route('/api/image/view/<path:filename>', methods=['GET'])

def api_image_view(filename):

    try:

        images_dir = os.path.abspath(

            os.path.join(os.path.dirname(__file__), '..', 'data', 'generated_images')

        )

        return send_from_directory(images_dir, filename)

    except Exception as e:

        return jsonify({"error": f"Image not found: {e}"}), 404





# =========================================================

# POSTGRESQL CHAT HELPERS

# =========================================================



def save_chat_to_postgres(

    message,

    conversation_id=None

):

    """

    Save a user message into PostgreSQL.



    Returns:

        conversation_id or None

    """



    if os.environ.get('NEXUS_TEST_MODE') == '1' or app.config.get('TESTING'):
        return None

    try:



        from db_session import (

            get_or_create_user,

            get_or_create_conversation

        )



        from db_chat import (

            save_message

        )





        user_id = get_or_create_user()





        db_conversation_id = (

            get_or_create_conversation(

                user_id,

                conversation_id

            )

        )





        save_message(

            db_conversation_id,

            "user",

            message

        )





        print(

            "[PostgreSQL] User message saved "

            f"conversation={db_conversation_id}"

        )





        return db_conversation_id





    except Exception as e:



        print(

            "[PostgreSQL] User message save failed: "

            f"{e}"

        )





        # Database problems should not stop

        # the existing NEXUS chat system.



        return None





def save_assistant_to_postgres(

    conversation_id,

    reply_text

):

    """

    Save assistant response into PostgreSQL.

    """



    if not conversation_id:

        return





    if os.environ.get('NEXUS_TEST_MODE') == '1' or app.config.get('TESTING'):
        return

    try:



        from db_chat import (

            save_message

        )





        save_message(

            conversation_id,

            "assistant",

            reply_text

        )





        print(

            "[PostgreSQL] Assistant message saved "

            f"conversation={conversation_id}"

        )





    except Exception as e:



        print(

            "[PostgreSQL] Assistant message save failed: "

            f"{e}"

        )





# =========================================================

# CHAT / ULTRON API

# =========================================================



@app.route('/api/chat/cancel', methods=['POST'])
def cancel_chat_request():
    try:
        data = request.json or {}
        req_id = data.get('requestId') or data.get('request_id')
        if not req_id:
            return jsonify({'error': 'Missing requestId parameter.'}), 400

        session_id = data.get('conversationId') or data.get('sessionId') or data.get('session_id')
        from core.concurrency import cancellation_registry
        success, status_code = cancellation_registry.cancel_request(req_id, session_id=session_id)
        if not success and status_code == "cross_session_rejected":
            return jsonify({
                'error': 'Forbidden: Cannot cancel a request originating from another session.',
                'status': 'rejected'
            }), 403

        with _canceled_chat_requests_lock:
            _canceled_chat_requests.add(req_id)
            if len(_canceled_chat_requests) > 2000:
                _canceled_chat_requests.clear()

        print(f'[CHAT CANCEL] Registered cancellation for requestId: {req_id}')
        return jsonify({
            'success': True,
            'status': 'canceled',
            'requestId': req_id
        }), 200
    except Exception as e:
        print(f'[server.py] Cancel chat error: {e}')
        return jsonify({'error': str(e)}), 500


@app.route(

    '/api/ultron',

    methods=['POST']

)

@app.route(

    '/api/chat',

    methods=['POST']

)

def process_chat():

    t_chat_start = time.time()

    try:



        data = request.json or {}





        message = data.get(

            "message",

            ""

        )





        image_data = (

            data.get("image_data")

            or data.get("image")

        )



        file_data = (

            data.get("file_data")

            or data.get("file")

            or image_data

        )



        file_name = (

            data.get("file_name")

            or data.get("name")

        )



        file_type = (

            data.get("file_type")

            or data.get("type")

        )



        file_id = (

            data.get("file_id")

            or data.get("fileId")

        )



        # Parse structured attachment payload if passed

        attachment = data.get("attachment")

        if isinstance(attachment, dict):

            if not file_id:

                file_id = attachment.get("file_id") or attachment.get("fileId") or attachment.get("id")

            if not file_name:

                file_name = attachment.get("name") or attachment.get("file_name") or attachment.get("fileName")

            if not file_type:

                file_type = attachment.get("type") or attachment.get("file_type") or attachment.get("mime_type")

            if not file_data:

                file_data = attachment.get("data") or attachment.get("file_data")



        stream = data.get(

            "stream",

            False

        )



        page = data.get(

            "page",

            "home"

        )



        provider = data.get(

            "provider",

            None

        )



        intent = data.get("intent")

        latitude = data.get("latitude")

        longitude = data.get("longitude")

        lat_val = None

        lon_val = None

        if latitude is not None and latitude != "":

            try:

                lat_val = float(latitude)

            except (ValueError, TypeError):

                lat_val = None

        if longitude is not None and longitude != "":

            try:

                lon_val = float(longitude)

            except (ValueError, TypeError):

                lon_val = None



        location_source = data.get("location_source")



        if lat_val is not None and lon_val is not None:

            try:

                from core.location_service import location_service

                location_service.update_location(lat_val, lon_val, source=location_source or "browser-geolocation")

            except Exception as e:

                print(f"[server.py] Location sync note: {e}")

            print("----------------------------------------")

            print(f"[LOCATION-AWARE REQUEST]\nquery = {message}\nlatitude = {lat_val}\nlongitude = {lon_val}\nlocation_source = {location_source}")

            print("----------------------------------------")

        else:

            try:

                from core.location_service import location_service

                shared_loc = location_service.get_current_location()

                if shared_loc and shared_loc.get("latitude") is not None and shared_loc.get("longitude") is not None:

                    lat_val = shared_loc["latitude"]

                    lon_val = shared_loc["longitude"]

                    if not location_source:

                        location_source = shared_loc.get("source", "saved-location")

            except Exception:

                pass



        conversation_id = data.get("conversationId")



        # Extract or generate stable request and message IDs

        req_id = data.get("requestId") or data.get("request_id") or f"req-{uuid.uuid4().hex[:12]}"

        user_msg_id = data.get("messageId") or data.get("message_id") or f"msg-user-{req_id}"

        assistant_msg_id = f"msg-assistant-{req_id}"



        # -----------------------------------------------------

        # BACKEND IDEMPOTENCY CHECK & CANCELLATION REGISTRY

        # -----------------------------------------------------

        _clean_expired_requests()

        from core.concurrency import cancellation_registry, session_lock_manager
        cancellation_registry.register_request(req_id, session_id=conversation_id)

        with _canceled_chat_requests_lock:
            if req_id in _canceled_chat_requests or cancellation_registry.is_canceled(req_id):
                print(f'[CHAT CANCEL] requestId={req_id} was pre-canceled by operator. Aborting execution.')
                return jsonify({
                    'status': 'canceled',
                    'reply': 'Operation halted by operator. Standing by.',
                    'requestId': req_id,
                    'userMessageId': user_msg_id,
                    'assistantMessageId': assistant_msg_id
                }), 200

        with _processed_requests_lock:
            if req_id in _processed_requests:

                cached_data = _processed_requests[req_id].get("response")

                if cached_data:

                    print(f"[CHAT DEBUG] requestId={req_id} messageId={assistant_msg_id} role=assistant source=server-idempotency action=RETURN_CACHED")

                    return jsonify(cached_data)



        if (

            not message

            and not file_data

            and not image_data

        ):

            return jsonify({

                "error": "Missing message or file parameter."

            }), 400



                # Security Guard: Prevent accidental credentials/usernames from being stored in chat or forwarded to AI
        clean_text_check = (message or "").strip()
        lower_text_check = clean_text_check.lower()
        if lower_text_check in ["nexus_admin", "admin"] or (len(clean_text_check) == 64 and all(c in "0123456789abcdefABCDEF" for c in clean_text_check)):
            print(f"[CHAT SECURITY] Blocked accidental submission of authentication credential/username: {req_id}")
            response_payload = {
                "reply": "Operator session verified. What would you like NEXUS to do?",
                "action": None,
                "places": None,
                "status": "success",
                "actionId": None,
                "routingResult": {"route": "system_guard"},
                "conversationId": conversation_id,
                "requestId": req_id,
                "userMessageId": user_msg_id,
                "assistantMessageId": assistant_msg_id
            }
            return jsonify(response_payload)

        display_msg = (

            message

            if message

            else (f"[Attached File: {file_name}]" if file_name else "[Attached Document/Image]")

        )



        # -----------------------------------------------------

        # EXISTING SYNC MANAGER - USER

        # -----------------------------------------------------

        sync_manager.append_message(

            "user",

            display_msg,

            user_msg_id,

            int(time.time() * 1000),

            "pc",

            request_id=req_id

        )



        # -----------------------------------------------------

        # POSTGRESQL USER MESSAGE

        # -----------------------------------------------------

        db_conversation_id = (

            save_chat_to_postgres(

                display_msg,

                conversation_id

            )

        )



        workspace = data.get("workspace") or page or "chat"

        selected_place = data.get("selected_place") or data.get("selectedPlace")



        # -----------------------------------------------------

        # EXISTING NEXUS AI ENGINE

        # -----------------------------------------------------

        result = {}

        try:

            # Shield Phase 5: Security Intent Routing (Requirements 8, 56)

            # Route security-specific questions to Shield intelligence first instead of generic Gemini chat

            handled_by_shield = False

            if message and not file_data and not image_data and workspace not in ("research", "document", "vault"):

                try:

                    from core.system_protection.intelligence import security_intent_classifier, shield_intelligence_service

                    if security_intent_classifier.is_security_query(message):

                        explanation = shield_intelligence_service.ask(

                            message,

                            session_id=str(db_conversation_id or "default")

                        )

                        result = {

                            "reply": explanation.answer,

                            "status": "success",

                            "security_intelligence": True,

                            "grounded": explanation.grounded,

                            "confidence": explanation.confidence,

                            "intent": explanation.intent,

                            "evidence": explanation.evidence_items,

                            "recommended_actions": explanation.recommended_actions

                        }

                        handled_by_shield = True

                except Exception as sec_e:

                    print(f"[server.py] Security routing note: {sec_e}")



            if not handled_by_shield:

                global _engine_instance

                if (

                    '_engine_instance' not in globals()

                    or _engine_instance is None

                ):

                    from core.ultron_core import UltronCore

                    _engine_instance = UltronCore()

                result = _engine_instance.process_message(

                message,

                page=page,

                provider=provider,

                latitude=lat_val,

                longitude=lon_val,

                location_source=location_source,

                image_data=image_data,

                file_data=file_data,

                file_name=file_name,

                file_type=file_type,

                conversation_id=db_conversation_id,

                intent=intent,

                file_id=file_id,

                workspace=workspace,

                selected_place=selected_place,

                request_id=req_id

            )



            reply_text = result.get(

                "reply",

                "Standing by. Operations halted. How can NEXUS assist you?"

            )

            action = result.get("action")

            routing_result = result.get("routingResult")



        except Exception as e:

            print(f"[server.py] Engine process error: {e}")

            from ai.brain_manager import brain_manager

            reply_text = (

                brain_manager.generate_chat_response(

                    [{"role": "user", "content": message}],

                    page=page,

                    provider=provider,

                    allow_search=False

                )

            )

            action = None

            routing_result = None

            result = {"reply": reply_text, "status": "success"}



        # -----------------------------------------------------

        # Check if request was canceled during AI processing
        from core.concurrency import cancellation_registry
        with _canceled_chat_requests_lock:
            is_req_canceled = (
                req_id in _canceled_chat_requests
                or cancellation_registry.is_canceled(req_id)
                or (isinstance(result, dict) and result.get("status") == "canceled")
                or reply_text == "Operation halted by operator. Standing by."
            )

        if is_req_canceled:
            print(f'[CHAT CANCEL] Request {req_id} was canceled during processing. Discarding output and skipping persistence.')
            return jsonify({
                'status': 'canceled',
                'reply': 'Operation halted by operator. Standing by.',
                'requestId': req_id,
                'userMessageId': user_msg_id,
                'assistantMessageId': assistant_msg_id
            }), 200

        # EXISTING SYNC MANAGER - ASSISTANT

        # -----------------------------------------------------

        sync_manager.append_message(

            "assistant",

            reply_text,

            assistant_msg_id,

            int(time.time() * 1000),

            "pc",

            request_id=req_id

        )



        # -----------------------------------------------------

        # POSTGRESQL ASSISTANT MESSAGE

        # -----------------------------------------------------

        save_assistant_to_postgres(

            db_conversation_id,

            reply_text

        )



        op_status = result.get("status", "success") if (isinstance(result, dict) and result.get("status")) else "success"

        response_payload = {

            "reply": reply_text,

            "action": action,

            "places": result.get("places") if isinstance(result, dict) else None,

            "status": op_status,

            "actionId": None,

            "routingResult": routing_result,

            "conversationId": db_conversation_id,

            "requestId": req_id,

            "userMessageId": user_msg_id,

            "assistantMessageId": assistant_msg_id

        }



        # Cache response for backend idempotency

        with _processed_requests_lock:

            _processed_requests[req_id] = {

                "timestamp": time.time(),

                "response": response_payload

            }



        # -----------------------------------------------------

        # STREAMING RESPONSE

        # -----------------------------------------------------

        if stream:

            def generate():

                yield json.dumps({

                    "type": "chunk",

                    "text": reply_text,

                    "requestId": req_id,

                    "messageId": assistant_msg_id

                }) + "\n"



                final_stream_payload = dict(response_payload)

                final_stream_payload["type"] = "final"

                yield json.dumps(final_stream_payload) + "\n"



            return Response(

                stream_with_context(generate()),

                mimetype="application/x-ndjson"

            )



        # -----------------------------------------------------

        # NORMAL RESPONSE

        # -----------------------------------------------------

        total_time_sec = round(time.time() - t_chat_start, 2)

        print(f"[CHAT] Total time: {total_time_sec}s")

        return jsonify(response_payload)





    except Exception as e:



        print(

            f"[server.py] Chat endpoint error: {e}"

        )





        return jsonify({



            "error":

                str(e),



            "reply":

                "An error occurred."

        }), 500





# =========================================================

# POSTGRESQL CHAT HISTORY API

# =========================================================



@app.route(

    '/api/database/chat-history',

    methods=['GET']

)

def get_database_chat_history():
    if os.environ.get("NEXUS_TEST_MODE") == "1" or app.config.get("TESTING"):
        return jsonify({"success": True, "conversations": []})

    try:



        from db_session import (

            get_or_create_user

        )



        from database import (

            get_db_connection

        )





        user_id = get_or_create_user()





        conn = get_db_connection()





        try:



            with conn.cursor() as cur:



                cur.execute(

                    """

                    SELECT

                        c.id,

                        c.title,

                        c.created_at,

                        m.id,

                        m.role,

                        m.content,

                        m.created_at

                    FROM conversations c

                    LEFT JOIN messages m

                        ON m.conversation_id = c.id

                    WHERE c.user_id = %s

                    ORDER BY

                        c.created_at ASC,

                        m.created_at ASC

                    """,

                    (user_id,)

                )





                rows = cur.fetchall()





        finally:



            conn.close()





        conversations = {}





        for row in rows:



            conversation_id = str(

                row[0]

            )





            if conversation_id not in conversations:



                conversations[

                    conversation_id

                ] = {



                    "id":

                        conversation_id,



                    "title":

                        row[1]

                        or "NEXUS Conversation",



                    "created_at":

                        row[2].isoformat()

                        if row[2]

                        else None,



                    "messages":

                        []

                }





            if row[3] is not None:



                conversations[

                    conversation_id

                ]["messages"].append({



                    "id":

                        str(row[3]),



                    "role":

                        row[4],



                    "content":

                        row[5],



                    "created_at":

                        row[6].isoformat()

                        if row[6]

                        else None

                })





        return jsonify({



            "success":

                True,



            "conversations":

                list(

                    conversations.values()

                )

        })





    except Exception as e:



        print(

            "[PostgreSQL] Chat history error: "

            f"{e}"

        )





        return jsonify({



            "success":

                False,



            "error":

                str(e),



            "conversations":

                []

        }), 500





# =========================================================

# EXISTING SYNC & COMPANION ENDPOINTS

# =========================================================



@app.route(

    '/api/sync/ping',

    methods=['GET']

)

def sync_ping():



    authorized, err_resp, code = (

        check_companion_auth()

    )





    if not authorized:



        return (

            err_resp,

            code

        )





    return jsonify({



        "success":

            True,



        "status":

            "online"

    })





@app.route(

    '/api/sync/verify-token',

    methods=['POST']

)

def verify_token():



    data = request.json or {}





    token = data.get(

        "token"

    )





    if not token:



        return jsonify({



            "valid":

                False,



            "error":

                "Missing token"



        }), 400





    trusted_file = os.path.join(



        os.path.dirname(__file__),



        '../data/trusted_phones.json'

    )





    if not os.path.exists(

        trusted_file

    ):



        return jsonify({



            "valid":

                False

        })





    try:



        with open(

            trusted_file,

            'r',

            encoding='utf-8'

        ) as f:



            tokens = json.load(f)





            if token in tokens:



                return jsonify({



                    "valid":

                        True

                })





    except Exception as e:



        print(

            f"[server.py] Token verify error: {e}"

        )





    return jsonify({



        "valid":

            False

    })





# ---------------------------------------------------------

# EXISTING SYNC HISTORY

# ---------------------------------------------------------



@app.route(

    '/api/sync/history',

    methods=['GET']

)

@app.route(

    '/api/chat/history',

    methods=['GET']

)

def sync_history():



    session_id = request.args.get(

        "sessionId",

        "default_session"

    )





    history = (

        sync_manager.get_session_history(

            session_id

        )

    )





    return jsonify({



        "success":

            True,



        "history":

            history

    })





# ---------------------------------------------------------

# EXISTING CONVERSATIONS

# ---------------------------------------------------------



@app.route(

    '/api/sync/conversations',

    methods=['GET']

)

def sync_conversations():



    try:



        data = (

            sync_manager.load_conversations()

        )





        conversations = []





        for c in data.values():



            title = (

                "New Conversation"

            )





            msgs = c.get(

                "messages",

                []

            )





            first_user = next(



                (

                    m

                    for m in msgs

                    if m.get(

                        "sender"

                    ) == "user"

                ),



                None

            )





            if first_user:



                t = (

                    first_user.get(

                        "content"

                    )

                    or first_user.get(

                        "message_content"

                    )

                    or "New Conversation"

                )





                title = (

                    t[:30] + "..."

                    if len(t) > 30

                    else t

                )





            conversations.append({



                "id":

                    c.get("id"),



                "title":

                    title,



                "updated_at":

                    c.get(

                        "updated_at",

                        int(time.time() * 1000)

                    )

            })





        conversations.sort(



            key=lambda x:

                x["updated_at"],



            reverse=True

        )





        return jsonify({



            "success":

                True,



            "conversations":

                conversations

        })





    except Exception as e:



        return jsonify({



            "error":

                str(e)



        }), 500





# ---------------------------------------------------------

# DELETE CONVERSATION

# ---------------------------------------------------------



@app.route(

    '/api/sync/conversation',

    methods=['DELETE']

)

def delete_conversation():



    session_id = request.args.get(

        "sessionId"

    )





    if not session_id:



        return jsonify({



            "error":

                "Missing sessionId parameter"



        }), 400





    success = (

        sync_manager.delete_session(

            session_id

        )

    )





    return jsonify({



        "success":

            success

    })





# ---------------------------------------------------------

# CLEAR SESSION

# ---------------------------------------------------------



@app.route(

    '/api/chat/clear',

    methods=['POST']

)

@app.route(

    '/api/chat/new',

    methods=['POST']

)

@app.route(

    '/api/sync/new-session',

    methods=['POST']

)

@app.route(

    '/api/chat/new-session',

    methods=['POST']

)

def clear_session_endpoint():

    try:

        data = request.json or {}

        conv_id = data.get("conversationId") or data.get("conversation_id")

        from core.document_service import document_service

        document_service.clear_session_document(conv_id)

        document_service.clear_session_document("default_session")

        from ai.conversation_memory import conversation_memory

        conversation_memory.clear()

    except Exception as e:

        print(f"[server.py] Clear session note: {e}")



    sync_manager.clear_session(

        "default_session"

    )



    return jsonify({

        "success":

            True,

        "message":

            "Chat history and active file session cleared successfully."

    })





# ---------------------------------------------------------

# PHONE → PC MESSAGE SYNC

# ---------------------------------------------------------



@app.route(

    '/api/sync/message',

    methods=['POST']

)

def sync_message():



    data = request.json or {}





    message = data.get(

        "message",

        ""

    )





    message_id = data.get(

        "messageId"

    )





    timestamp = data.get(

        "timestamp"

    )





    device = data.get(

        "device",

        "phone"

    )





    session_id = (

        data.get(

            "sessionId"

        )

        or data.get(

            "conversationId"

        )

        or ("test_isolated_session" if (os.environ.get('NEXUS_TEST_MODE') == '1' or app.config.get('TESTING')) else "default_session")

    )





    if not message:



        return jsonify({



            "error":

                "Missing message."



        }), 400





    saved = sync_manager.append_message(



        "user",



        message,



        message_id,



        timestamp,



        device,



        session_id

    )





    if not saved:



        return jsonify({



            "success":

                True,



            "reply":

                "Message already synced."

        })





    # -----------------------------------------------------

    # SHORT CIRCUIT TEST QUERY

    # -----------------------------------------------------



    clean_msg = (

        message.strip().lower()

    )





    if clean_msg == (

        "hello from ultron phone"

    ):



        reply = (

            "Hello from Nexus PC"

        )





        reply_id = (

            f"msg-reply-{int(time.time() * 1000)}"

        )





        sync_manager.append_message(



            "assistant",



            reply,



            reply_id,



            int(time.time() * 1000),



            "pc",



            session_id

        )





        return jsonify({



            "success":

                True,



            "reply":

                reply,



            "status":

                "SUCCESS"

        })





    # -----------------------------------------------------

    # OFFLINE RESPONSE

    # -----------------------------------------------------



    from ai.brain_manager import (

        brain_manager

    )





    reply = (

        brain_manager.generate_offline_friendly_response(

            message

        )

    )





    reply_id = (

        f"msg-reply-{int(time.time() * 1000)}"

    )





    sync_manager.append_message(



        "assistant",



        reply,



        reply_id,



        int(time.time() * 1000),



        "pc",



        session_id

    )





    return jsonify({



        "success":

            True,



        "reply":

            reply,



        "status":

            "SUCCESS"

    })





# =========================================================

# =========================================================

# SCHEDULER & SCHEDULE INTELLIGENCE SYSTEM

# =========================================================



def _execute_local_scheduler_fallback(path: str, post_data: dict):

    """Fallback handler using canonical ScheduleService when pc_bridge is unavailable."""

    from core.schedule import schedule_service, ScheduleItem, ItemStatus

    try:

        if path == "/scheduler/list":

            items = schedule_service.db.list_items()

            return jsonify({

                "success": True,

                "reminders": [it.to_legacy_dict() for it in items]

            }), 200



        elif path == "/scheduler/create":

            cmd = post_data.get("queryText") or post_data.get("title") or post_data.get("message")

            if not cmd and post_data.get("date") and post_data.get("time"):

                # Structured creation

                title = post_data.get("title") or post_data.get("message") or "Reminder"

                dt_str = f"{post_data['date']} {post_data['time']}"

                from core.schedule.datetime_parser import DateTimeParser

                parsed = DateTimeParser.parse(f"on {post_data['date']} at {post_data['time']}")

                new_it = ScheduleItem(

                    title=title,

                    start_at_utc=parsed.target_dt_utc if parsed else None,

                    recurrence_rule=post_data.get("recurrence"),

                    source=post_data.get("created_by_device", "pc")

                )

                saved = schedule_service.db.create_item(new_it)

                return jsonify({

                    "success": True,

                    "reply": f"Reminder created: '{title}'",

                    "result": saved.to_legacy_dict()

                }), 200

            elif cmd:

                res = schedule_service.handle_natural_command(cmd)

                return jsonify(res), (200 if res.get("success") else 400)

            return jsonify({"success": False, "reply": "Missing title or schedule parameters."}), 400



        elif path == "/scheduler/cancel":

            s_id = post_data.get("scheduleId") or post_data.get("id") or post_data.get("taskId")

            if s_id:

                res = schedule_service.db.cancel_item(s_id, reason="Companion app cancel")

                if res:

                    return jsonify({"success": True, "reply": "Reminder cancelled successfully."}), 200

            return jsonify({"success": False, "reply": "Reminder not found."}), 404



        elif path == "/scheduler/edit":

            s_id = post_data.get("scheduleId") or post_data.get("id") or post_data.get("taskId")

            updates = post_data.get("updates", {})

            if s_id:

                item = schedule_service.db.get_item(s_id)

                if item:

                    if "title" in updates:

                        item.title = updates["title"]

                    if "status" in updates:

                        item.status = updates["status"]

                    schedule_service.db.update_item(item)

                    return jsonify({"success": True, "reply": "Reminder updated successfully."}), 200

            return jsonify({"success": False, "reply": "Reminder not found."}), 404



        elif path == "/scheduler/notified":

            s_id = post_data.get("scheduleId") or post_data.get("id") or post_data.get("taskId")

            if s_id:

                schedule_service.scheduler.acknowledge_notifications([s_id])

            return jsonify({"success": True}), 200



        elif path == "/scheduler/sync":

            client_schedules = post_data.get("schedules", [])

            items = schedule_service.db.list_items()

            return jsonify({

                "success": True,

                "reminders": [it.to_legacy_dict() for it in items]

            }), 200



        return jsonify({"success": False, "reply": f"Unknown scheduler endpoint: {path}"}), 404

    except Exception as e:

        return jsonify({"success": False, "reply": f"Scheduler error: {e}"}), 500





def forward_to_scheduler_bridge(path, post_data):

    """Sub-Phase 1.5: Port 3001 legacy bridge is decommissioned. Routes directly to local ScheduleService."""

    return _execute_local_scheduler_fallback(path, post_data)





# ---------------------------------------------------------

# LEGACY SCHEDULER COMPANION COMPATIBILITY ROUTES

# ---------------------------------------------------------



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





# ---------------------------------------------------------

# CANONICAL SCHEDULE INTELLIGENCE ENDPOINTS (Section 47)

# ---------------------------------------------------------



@app.route('/api/schedule/items', methods=['GET'])

def api_schedule_list_items():

    from core.schedule import schedule_service

    try:

        item_type = request.args.get('type')

        status = request.args.get('status')

        limit = int(request.args.get('limit', 100))

        items = schedule_service.db.list_items(item_type=item_type, status=status, limit=limit)

        return jsonify({

            "success": True,

            "items": [it.to_dict() for it in items],

            "count": len(items)

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/health', methods=['GET'])

def api_schedule_health():

    from core.schedule import schedule_service

    try:

        health_data = schedule_service.scheduler.get_health_status()

        return jsonify(health_data), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/items', methods=['POST'])

def api_schedule_create_item():

    from core.schedule import schedule_service, ScheduleItem

    data = request.json or {}

    try:

        # Natural Language input branch

        if "command" in data or "text" in data or "query" in data:

            cmd = data.get("command") or data.get("text") or data.get("query")

            tz = data.get("timezone")

            idem_key = data.get("idempotency_key")

            res = schedule_service.handle_natural_command(cmd, user_timezone=tz, idempotency_key=idem_key)

            if res.get("success"):

                res["persisted"] = True

                res["scheduler_registered"] = True

                res["scheduler_healthy"] = schedule_service.is_healthy()

            status_code = 200 if res.get("success") else (400 if not res.get("requires_confirmation") else 200)

            return jsonify(res), status_code



        # Structured Item branch

        title = data.get("title", "").strip()

        if not title:

            return jsonify({"success": False, "error": "Item title cannot be empty."}), 400



        item = ScheduleItem.from_dict(data)

        saved = schedule_service.db.create_item(item)

        return jsonify({

            "success": True,

            "persisted": True,

            "scheduler_registered": True,

            "scheduler_healthy": schedule_service.is_healthy(),

            "item": saved.to_dict(),

            "message": f"{saved.item_type} created successfully."

        }), 201

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/items/<item_id>', methods=['GET'])

def api_schedule_get_item(item_id):

    from core.schedule import schedule_service

    try:

        item = schedule_service.db.get_item(item_id)

        if not item:

            return jsonify({"success": False, "error": f"Schedule item '{item_id}' not found."}), 404

        return jsonify({"success": True, "item": item.to_dict()}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/items/<item_id>', methods=['PATCH', 'PUT'])

def api_schedule_update_item(item_id):

    from core.schedule import schedule_service, ItemStatus

    data = request.json or {}

    try:

        item = schedule_service.db.get_item(item_id)

        if not item:

            return jsonify({"success": False, "error": f"Schedule item '{item_id}' not found."}), 404



        if data.get("completed") is True or data.get("status") == ItemStatus.COMPLETED.value:

            updated = schedule_service.db.complete_item(item_id)

            return jsonify({"success": True, "item": updated.to_dict() if updated else None}), 200



        if data.get("cancelled") is True or data.get("status") == ItemStatus.CANCELLED.value:

            updated = schedule_service.db.cancel_item(item_id, reason=data.get("reason", ""))

            return jsonify({"success": True, "item": updated.to_dict() if updated else None}), 200



        # Update properties

        if "title" in data:

            item.title = str(data["title"]).strip()

        if "description" in data:

            item.description = str(data["description"]).strip()

        if "priority" in data:

            item.priority = str(data["priority"]).lower()

        if "location" in data:

            item.location = str(data["location"]).strip()

        if "start_at_utc" in data or "start_at" in data:

            from core.schedule.models import _parse_iso_utc

            item.start_at_utc = _parse_iso_utc(data.get("start_at_utc") or data.get("start_at"))

        if "due_at_utc" in data or "due_at" in data:

            from core.schedule.models import _parse_iso_utc

            item.due_at_utc = _parse_iso_utc(data.get("due_at_utc") or data.get("due_at"))

        if "end_at_utc" in data or "end_at" in data:

            from core.schedule.models import _parse_iso_utc

            item.end_at_utc = _parse_iso_utc(data.get("end_at_utc") or data.get("end_at"))



        updated = schedule_service.db.update_item(item, audit_action="api_updated", details=data)

        return jsonify({"success": True, "item": updated.to_dict()}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/items/<item_id>', methods=['DELETE'])

def api_schedule_delete_item(item_id):

    from core.schedule import schedule_service

    try:

        is_hard = request.args.get('hard', '').lower() == 'true'

        item = schedule_service.db.get_item(item_id)

        if not item:

            return jsonify({"success": False, "error": f"Schedule item '{item_id}' not found."}), 404



        if is_hard:

            schedule_service.db.delete_item_hard(item_id)

            return jsonify({"success": True, "message": f"Schedule item '{item_id}' permanently deleted."}), 200

        else:

            schedule_service.db.cancel_item(item_id, reason="API soft delete")

            return jsonify({"success": True, "message": f"Schedule item '{item_id}' cancelled."}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/agenda', methods=['GET'])

def api_schedule_agenda():

    from core.schedule import schedule_service

    try:

        timeframe = request.args.get('timeframe', 'today')

        date_str = request.args.get('date')

        tz = request.args.get('timezone', 'Asia/Kolkata')

        agenda = schedule_service.get_agenda(date_str=date_str, timeframe=timeframe, tz_name=tz)

        return jsonify(agenda), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/parse', methods=['POST'])

def api_schedule_parse_preview():

    from core.schedule import schedule_service

    data = request.json or {}

    text = data.get("text") or data.get("command") or ""

    if not text.strip():

        return jsonify({"success": False, "error": "Command text cannot be empty."}), 400

    try:

        tz = data.get("timezone", "Asia/Kolkata")

        res = schedule_service.parse_preview(text, user_timezone=tz)

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/snooze', methods=['POST'])

def api_schedule_snooze():

    from core.schedule import schedule_service

    data = request.json or {}

    item_id = data.get("id") or data.get("item_id")

    minutes = int(data.get("minutes", 10))

    if not item_id:

        return jsonify({"success": False, "error": "Missing item_id for snooze."}), 400

    try:

        item = schedule_service.scheduler.snooze_item(item_id, minutes=minutes)

        if not item:

            return jsonify({"success": False, "error": f"Item '{item_id}' not found."}), 404

        return jsonify({

            "success": True,

            "message": f"Snoozed '{item.title}' for {minutes} minutes.",

            "item": item.to_dict()

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/notifications/pending', methods=['GET'])

def api_schedule_notifications_pending():

    from core.schedule import schedule_service

    try:

        notifs = schedule_service.scheduler.get_pending_notifications()

        return jsonify({"success": True, "notifications": notifs}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/schedule/notifications/ack', methods=['POST'])

def api_schedule_notifications_ack():

    from core.schedule import schedule_service

    data = request.json or {}

    ids = data.get("ids", [])

    try:

        schedule_service.scheduler.acknowledge_notifications(ids)

        return jsonify({"success": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — SYSTEM PROTECTION ENDPOINTS (Phase 1: Read-Only)

# ---------------------------------------------------------



@app.route('/api/shield/status', methods=['GET'])

def api_shield_status():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        snapshot = system_protection_service.get_security_snapshot(force_refresh=force)

        data = snapshot.to_dict()

        data["success"] = snapshot.status in ("success", "partial")

        data["cached"] = snapshot.cache_hit

        data["timestamp"] = snapshot.checked_at

        data["health"] = data.get("health_evaluation") or {}

        data["threats"] = data.get("recent_threats") or []

        data["active_threat_count"] = len([t for t in data["threats"] if t.get("status") in ("Active", "Detected")])

        rate_limited = bool(snapshot.timings_ms.get("rate_limited", False))
        data["rate_limited"] = rate_limited

        return jsonify({

            "success": True,

            "status": snapshot.status,

            "cached": snapshot.cache_hit,

            "rate_limited": rate_limited,

            "data": data,

            **data

        }), 200

    except Exception as e:

        return jsonify({"success": False, "status": "error", "error": str(e)}), 500





@app.route('/api/shield/defender', methods=['GET'])

def api_shield_defender():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        def_status = system_protection_service.get_defender_status(force_refresh=force)

        return jsonify(def_status.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/firewall', methods=['GET'])

def api_shield_firewall():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        fw_status = system_protection_service.get_firewall_status(force_refresh=force)

        return jsonify(fw_status.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/threats', methods=['GET'])

def api_shield_threats():

    from core.system_protection import system_protection_service, threat_monitoring_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        status = request.args.get('status')

        level = request.args.get('level')

        limit = int(request.args.get('limit', 50))



        assessments = threat_monitoring_service.get_threat_assessments(status=status, level=level, limit=limit)

        def_threats = system_protection_service.get_recent_threats(force_refresh=force)

        def_threats_dict = [t.to_dict() for t in def_threats]



        # Use assessments if filtered by status/level or if populated; preserve defender_threats fallback

        if status or level or (assessments and not force):

            primary = assessments

        else:

            primary = def_threats_dict



        return jsonify({

            "success": True,

            "threats": primary,

            "assessments": assessments,

            "defender_threats": def_threats_dict,

            "count": len(primary),

            "total": len(primary)

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/health', methods=['GET'])

def api_shield_health():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        health = system_protection_service.get_security_health(force_refresh=force)

        return jsonify(health.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/refresh', methods=['POST'])

def api_shield_refresh():

    from core.system_protection import system_protection_service

    try:

        snapshot = system_protection_service.refresh_cache()

        data = snapshot.to_dict()

        data["success"] = snapshot.status in ("success", "partial")

        data["cached"] = snapshot.cache_hit

        data["timestamp"] = snapshot.checked_at

        data["health"] = data.get("health_evaluation") or {}

        data["threats"] = data.get("recent_threats") or []

        data["active_threat_count"] = len([t for t in data["threats"] if t.get("status") in ("Active", "Detected")])

        return jsonify({

            "success": True,

            "status": snapshot.status,

            "cached": snapshot.cache_hit,

            "data": data,

            **data

        }), 200

    except Exception as e:

        return jsonify({"success": False, "status": "error", "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 2: SECURITY MONITORING ENDPOINTS

# ---------------------------------------------------------



@app.route('/api/shield/events', methods=['GET'])

def api_shield_events():

    from core.system_protection import shield_monitor_service

    try:

        event_type = request.args.get('type')

        severity = request.args.get('severity')

        since = request.args.get('since')

        limit = int(request.args.get('limit', 50))

        evts = shield_monitor_service.get_events(

            event_type=event_type,

            severity=severity,

            since=since,

            limit=limit

        )

        return jsonify({"success": True, "events": evts, "count": len(evts)}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/events/recent', methods=['GET'])

def api_shield_events_recent():

    from core.system_protection import shield_monitor_service

    try:

        limit = int(request.args.get('limit', 20))

        evts = shield_monitor_service.get_recent_events(limit=limit)

        return jsonify({"success": True, "events": evts, "count": len(evts)}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/processes', methods=['GET'])
def api_shield_processes():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        procs = shield_monitor_service.get_running_processes(limit=limit)
        return jsonify({"success": True, "processes": procs, "count": len(procs), "data": {"processes": procs, "count": len(procs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/startup', methods=['GET'])
def api_shield_startup():
    from core.system_protection import shield_monitor_service
    try:
        entries = shield_monitor_service.get_startup_entries()
        return jsonify({"success": True, "entries": entries, "count": len(entries), "data": {"entries": entries, "count": len(entries)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/devices', methods=['GET'])
def api_shield_devices():
    from core.system_protection import shield_monitor_service
    try:
        devs = shield_monitor_service.get_connected_devices()
        return jsonify({"success": True, "devices": devs, "count": len(devs), "data": {"devices": devs, "count": len(devs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/sessions', methods=['GET'])
def api_shield_sessions():
    from core.system_protection import shield_monitor_service
    try:
        sessions = shield_monitor_service.get_recent_sessions()
        return jsonify({"success": True, "sessions": sessions, "count": len(sessions), "data": {"sessions": sessions, "count": len(sessions)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/monitor/health', methods=['GET'])
def api_shield_monitor_health():
    from core.system_protection import shield_monitor_service
    try:
        health_data = shield_monitor_service.get_health()
        return jsonify({"success": True, "data": health_data, **health_data}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/tasks', methods=['GET'])
def api_shield_tasks():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        tasks = shield_monitor_service.get_scheduled_tasks(limit=limit)
        status_info = {}
        if hasattr(shield_monitor_service, "task_monitor") and shield_monitor_service.task_monitor:
            status_info = shield_monitor_service.task_monitor.get_status_info()
        return jsonify({
            "success": True,
            "tasks": tasks,
            "count": len(tasks),
            "status_info": status_info,
            "data": {"tasks": tasks, "count": len(tasks), "status_info": status_info}
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/services', methods=['GET'])
def api_shield_services():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        services = shield_monitor_service.get_services(limit=limit)
        status_info = {}
        if hasattr(shield_monitor_service, "service_monitor") and shield_monitor_service.service_monitor:
            status_info = shield_monitor_service.service_monitor.get_status_info()
        return jsonify({
            "success": True,
            "services": services,
            "count": len(services),
            "status_info": status_info,
            "data": {"services": services, "count": len(services), "status_info": status_info}
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/devices/trusted', methods=['GET'])
def api_shield_trusted_devices():
    from core.system_protection import shield_monitor_service
    try:
        devs = shield_monitor_service.get_trusted_devices()
        return jsonify({"success": True, "trusted_devices": devs, "count": len(devs), "data": {"trusted_devices": devs, "count": len(devs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/devices/enroll', methods=['POST'])
def api_shield_enroll_device():
    from core.system_protection import shield_monitor_service
    try:
        data = request.get_json(silent=True) or {}
        device_id = data.get("device_id")
        if not device_id:
            return jsonify({"success": False, "error": "device_id is required"}), 400
        name = data.get("name", "Unknown USB Device")
        vendor_id = data.get("vendor_id")
        product_id = data.get("product_id")
        label = data.get("label")
        notes = data.get("notes")
        enrolled_by = request.current_user or "owner"

        ok, msg, dev_dict = shield_monitor_service.enroll_trusted_device(
            device_id=device_id,
            name=name,
            vendor_id=vendor_id,
            product_id=product_id,
            label=label,
            enrolled_by=enrolled_by,
            notes=notes
        )
        status_code = 200 if ok else 400
        return jsonify({"success": ok, "message": msg, "device": dev_dict}), status_code
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/devices/revoke', methods=['POST'])
def api_shield_revoke_device():
    from core.system_protection import shield_monitor_service
    try:
        data = request.get_json(silent=True) or {}
        device_id = data.get("device_id")
        if not device_id:
            return jsonify({"success": False, "error": "device_id is required"}), 400
        reason = data.get("reason", "Owner revocation")
        revoked_by = request.current_user or "owner"

        ok, msg = shield_monitor_service.revoke_trusted_device(
            device_id=device_id,
            revoked_by=revoked_by,
            reason=reason
        )
        status_code = 200 if ok else 400
        return jsonify({"success": ok, "message": msg, "device_id": device_id}), status_code
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 3: THREAT SCORING & ALERTS ENDPOINTS

# ---------------------------------------------------------



@app.route('/api/shield/threats/active', methods=['GET'])

def api_shield_threats_active():

    from core.system_protection import threat_monitoring_service

    try:

        limit = int(request.args.get('limit', 50))

        active_threats = threat_monitoring_service.get_active_threats(limit=limit)

        return jsonify({

            "success": True,

            "threats": active_threats,

            "assessments": active_threats,

            "count": len(active_threats),

            "total": len(active_threats),

            "data": {

                "threats": active_threats,

                "assessments": active_threats,

                "count": len(active_threats)

            }

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/threats/<threat_id>', methods=['GET'])

def api_shield_threat_detail(threat_id):

    from core.system_protection import threat_monitoring_service

    try:

        threat = threat_monitoring_service.get_threat_by_id(threat_id)

        if not threat:

            return jsonify({"success": False, "error": f"Threat assessment '{threat_id}' not found"}), 404

        return jsonify({

            "success": True,

            "threat": threat,

            "assessment": threat,

            "data": threat

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/alerts', methods=['GET'])

def api_shield_alerts():

    from core.system_protection import threat_monitoring_service

    try:

        ack_str = request.args.get('acknowledged')

        ack_filter = None

        if ack_str is not None:

            ack_filter = ack_str.lower() in ('true', '1')

        limit = int(request.args.get('limit', 50))

        alerts = threat_monitoring_service.get_alerts(acknowledged=ack_filter, limit=limit)

        active_count = sum(1 for a in alerts if not a.get("acknowledged"))

        return jsonify({

            "success": True,

            "alerts": alerts,

            "count": len(alerts),

            "active_count": active_count,

            "data": {

                "alerts": alerts,

                "count": len(alerts),

                "active_count": active_count

            }

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/alerts/<alert_id>/ack', methods=['POST'])

def api_shield_alert_ack(alert_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.acknowledge_alert(alert_id)

        if not updated:

            return jsonify({"success": False, "message": "Alert not found or already acknowledged"}), 404

        return jsonify({"success": True, "alert_id": alert_id, "acknowledged": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/risk-summary', methods=['GET'])

def api_shield_risk_summary():

    from core.system_protection import threat_monitoring_service

    try:

        summary = threat_monitoring_service.get_risk_summary()

        return jsonify({"success": True, "data": summary, **summary}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/scoring/health', methods=['GET'])

def api_shield_scoring_health():

    from core.system_protection import threat_monitoring_service

    try:

        health = threat_monitoring_service.get_health_status()

        return jsonify({"success": True, "data": health, **health}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 4: DEFENSIVE ACTIONS & POLICY APIS

# ---------------------------------------------------------



@app.route('/api/shield/policies', methods=['GET'])

def api_shield_policies():

    from core.system_protection import threat_monitoring_service

    try:

        policies = threat_monitoring_service.get_policies()

        return jsonify({"success": True, "policies": policies, "count": len(policies), "data": {"policies": policies, "count": len(policies)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/policies/<policy_id>/enable', methods=['POST'])

def api_shield_policy_enable(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.set_policy_enabled(policy_id, True)

        if not updated:

            return jsonify({"success": False, "error": f"Policy '{policy_id}' not found"}), 404

        return jsonify({"success": True, "policy_id": policy_id, "enabled": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/policies/<policy_id>/disable', methods=['POST'])

def api_shield_policy_disable(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.set_policy_enabled(policy_id, False)

        if not updated:

            return jsonify({"success": False, "error": f"Policy '{policy_id}' not found"}), 404

        return jsonify({"success": True, "policy_id": policy_id, "enabled": False}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/policies/<policy_id>/mode', methods=['POST'])

def api_shield_policy_set_mode(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        mode = data.get("mode") or request.form.get("mode")

        if not mode:

            return jsonify({"success": False, "error": "Mode parameter is required"}), 400

        updated = threat_monitoring_service.set_policy_mode(policy_id, mode)

        if not updated:

            return jsonify({"success": False, "error": f"Invalid mode or policy '{policy_id}' not found"}), 400

        return jsonify({"success": True, "policy_id": policy_id, "mode": mode}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions', methods=['GET'])

def api_shield_actions():

    from core.system_protection import threat_monitoring_service

    try:

        status = request.args.get('status')

        limit = int(request.args.get('limit', 50))

        actions = threat_monitoring_service.get_actions(status=status, limit=limit)

        return jsonify({"success": True, "actions": actions, "count": len(actions), "data": {"actions": actions, "count": len(actions)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/pending', methods=['GET'])

def api_shield_actions_pending():

    from core.system_protection import threat_monitoring_service

    try:

        pending = threat_monitoring_service.get_pending_actions()

        return jsonify({"success": True, "actions": pending, "count": len(pending), "data": {"actions": pending, "count": len(pending)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/<action_id>', methods=['GET'])

def api_shield_action_detail(action_id):

    from core.system_protection import threat_monitoring_service

    try:

        action = threat_monitoring_service.get_action_by_id(action_id)

        if not action:

            return jsonify({"success": False, "error": f"Action '{action_id}' not found"}), 404

        return jsonify({"success": True, "action": action, "data": action}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/<action_id>/challenge', methods=['POST'])
def api_shield_action_challenge(action_id):
    """Issues a cryptographically secure single-use approval challenge for an action."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash") or "owner_session") if session else ""
        owner_username = session.get("username", "owner") if session else "owner"

        ok, raw_token, chal_dict, msg = threat_monitoring_service.request_approval_challenge(
            action_id=action_id,
            session_id=session_id,
            owner_username=owner_username
        )
        if not ok or not chal_dict:
            return jsonify({"success": False, "error": msg}), 400

        return jsonify({
            "success": True,
            "action_id": action_id,
            "challenge_id": chal_dict.get("challenge_id"),
            "challenge_token": raw_token,
            "expires_at_utc": chal_dict.get("expires_at_utc"),
            "expires_in_sec": 300,
            "message": msg
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/actions/<action_id>/approve', methods=['POST'])
def api_shield_action_approve(action_id):
    """Approves a defensive action with mandatory cryptographic challenge token verification and TOCTOU revalidation."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash") or "owner_session") if session else ""
        owner_username = session.get("username", "owner") if session else "owner"

        data = request.get_json(silent=True) or {}
        challenge_token = data.get("challenge_token") or request.headers.get("X-Shield-Challenge-Token")

        if not challenge_token:
            return jsonify({
                "success": False,
                "error": "CHALLENGE_REQUIRED: Cryptographic approval challenge token is required."
            }), 400

        ok, req_dict, msg = threat_monitoring_service.approve_action(
            action_id=action_id,
            challenge_token=challenge_token,
            session_id=session_id,
            owner_username=owner_username
        )
        if not ok:
            return jsonify({"success": False, "error": msg, "action": req_dict}), 400

        return jsonify({"success": True, "message": msg, "action": req_dict}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/shield/actions/<action_id>/reject', methods=['POST'])
@app.route('/api/shield/actions/<action_id>/deny', methods=['POST'])
def api_shield_action_reject(action_id):
    """Denies a defensive action and burns all pending challenges."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash") or "owner_session") if session else ""
        owner_username = session.get("username", "owner") if session else "owner"

        data = request.get_json(silent=True) or {}
        reason = data.get("reason") or "Owner dismissed action"

        ok, req_dict, msg = threat_monitoring_service.reject_action(
            action_id=action_id,
            reason=reason,
            session_id=session_id,
            actor=owner_username
        )
        if not ok:
            return jsonify({"success": False, "error": msg, "action": req_dict}), 400

        return jsonify({"success": True, "message": msg, "action": req_dict}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/request-quick-scan', methods=['POST'])

def api_shield_actions_request_quick_scan():

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        requester = data.get("requester") or "user"

        ok, action_dict = threat_monitoring_service.request_manual_quick_scan(requester=requester)

        return jsonify({"success": ok, "action": action_dict}), 200 if ok else 500

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/audit', methods=['GET'])

def api_shield_actions_audit():

    from core.system_protection import threat_monitoring_service

    try:

        limit = int(request.args.get('limit', 100))

        history = threat_monitoring_service.get_audit_history(limit=limit)

        return jsonify({"success": True, "audit": history, "count": len(history), "data": {"audit": history, "count": len(history)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/trust/items', methods=['GET'])

def api_shield_trust_items():

    from core.system_protection import threat_monitoring_service

    try:

        items = threat_monitoring_service.get_trusted_items()

        return jsonify({"success": True, "trusted_items": items, "count": len(items), "data": {"trusted_items": items, "count": len(items)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/trust/suppress', methods=['POST'])

def api_shield_trust_suppress():

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        ident = data.get("identifier")

        item_type = data.get("item_type", "file_hash")

        scope = data.get("scope", "UNTIL_FILE_CHANGES")

        label = data.get("label", "User Suppressed Item")

        metadata = data.get("metadata", {})

        if not ident:

            return jsonify({"success": False, "error": "Identifier is required"}), 400

        saved = threat_monitoring_service.add_trusted_item(

            identifier=ident,

            item_type=item_type,

            scope=scope,

            label=label,

            metadata=metadata

        )

        return jsonify({"success": saved, "identifier": ident, "suppressed": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/trust/items/<item_id>/delete', methods=['POST', 'DELETE'])

def api_shield_trust_remove(item_id):

    from core.system_protection import threat_monitoring_service

    try:

        removed = threat_monitoring_service.remove_trusted_item(item_id)

        if not removed:

            return jsonify({"success": False, "error": f"Trusted item '{item_id}' not found"}), 404

        return jsonify({"success": True, "item_id": item_id, "removed": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/actions/audit/integrity', methods=['GET'])

def api_shield_actions_audit_integrity():

    """Read-only cryptographic audit chain verification endpoint (Requirement 12)."""

    from core.system_protection import threat_monitoring_service

    try:

        status = threat_monitoring_service.verify_audit_chain()

        return jsonify({

            "success": True,

            "valid": status.get("valid", False),

            "entries_checked": status.get("entries_checked", 0),

            "first_invalid_entry": status.get("first_invalid_entry"),

            "data": status

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/mode', methods=['GET', 'POST'])

def api_shield_mode():

    from core.system_protection import threat_monitoring_service

    try:

        if request.method == 'POST':

            data = request.get_json(silent=True) or {}

            mode = data.get("mode") or request.form.get("mode")

            if mode not in ("dry_run", "live"):

                return jsonify({"success": False, "error": "Mode must be 'dry_run' or 'live'"}), 400

            confirm = bool(data.get("confirm_live_protection", False))

            ok, msg = threat_monitoring_service.set_action_mode(mode, confirm_live_protection=confirm)

            if not ok:

                return jsonify({"success": False, "error": msg}), 400

        current_mode = threat_monitoring_service.get_action_mode()

        return jsonify({"success": True, "mode": current_mode, "dry_run": current_mode == "dry_run"}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# SHIELD PHASE 5: JARVIS-STYLE SECURITY INTELLIGENCE APIS

# ---------------------------------------------------------



@app.route('/api/shield/intelligence/ask', methods=['POST'])

def api_shield_intelligence_ask():

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        data = request.get_json(silent=True) or {}

        question = data.get("question") or data.get("message") or ""

        question = str(question).strip()

        if not question:

            return jsonify({"success": False, "error": "Question parameter is required"}), 400



        # Enforce question length clamping (<= 2000 chars, Section 81)

        clamped_question = question[:2000]

        context = data.get("context")

        detail = data.get("detail") or "standard"

        session_id = data.get("session_id") or "default"

        use_llm = data.get("use_llm", True)



        explanation = shield_intelligence_service.ask(

            question=clamped_question,

            context=context,

            detail=detail,

            session_id=session_id,

            use_llm=use_llm

        )

        res = explanation.to_dict()
        res["success"] = True
        res["data"] = explanation.to_dict()
        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/intelligence/briefing', methods=['GET'])

def api_shield_intelligence_briefing():

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        window_param = request.args.get("window", "60")

        try:

            window_mins = int(window_param)

        except ValueError:

            window_mins = 60

        detail = request.args.get("detail", "standard")



        briefing = shield_intelligence_service.get_briefing(window_minutes=window_mins, detail=detail)

        res = briefing.to_dict()

        res["success"] = True

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/intelligence/context/<assessment_id>', methods=['GET'])

def api_shield_intelligence_context(assessment_id: str):

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        if not assessment_id or not assessment_id.strip():

            return jsonify({"success": False, "error": "Assessment ID required"}), 400

        ctx_data = shield_intelligence_service.get_assessment_context(assessment_id.strip())

        ctx_data["success"] = True

        return jsonify(ctx_data), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@app.route('/api/shield/intelligence/evidence/<evidence_id>', methods=['GET'])

def api_shield_intelligence_evidence(evidence_id: str):

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        if not evidence_id or not evidence_id.strip():

            return jsonify({"success": False, "error": "Evidence ID required"}), 400

        item = shield_intelligence_service.get_evidence_item(evidence_id.strip())

        if not item:

            return jsonify({"success": False, "error": f"Evidence '{evidence_id}' not found"}), 404

        return jsonify({"success": True, "evidence": item}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# DIAGNOSTICS & REAL-WORLD QA ENDPOINTS

# ---------------------------------------------------------



@app.route('/api/diagnostics/system-check', methods=['GET'])

def diagnostics_system_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_health_check())



@app.route('/api/diagnostics/realworld-qa', methods=['GET'])

def diagnostics_realworld_qa():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_realworld_qa())



@app.route('/api/diagnostics/full-check', methods=['GET'])

def diagnostics_full_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_complete_diagnostics())



@app.route('/api/diagnostics/baseline/create', methods=['POST', 'GET'])

def diagnostics_create_baseline():

    from core.diagnostics import qa_agent

    data = request.get_json(silent=True) or {}

    label = data.get("label", "Known Good Baseline")

    return jsonify(qa_agent.create_baseline(label=label))



@app.route('/api/diagnostics/baseline', methods=['GET'])

def diagnostics_get_baseline():

    from core.diagnostics import qa_agent

    baseline = qa_agent.get_baseline()

    if not baseline:

        return jsonify({"success": False, "message": "No baseline exists yet"}), 404

    return jsonify(baseline)



@app.route('/api/diagnostics/regression/compare', methods=['GET'])

def diagnostics_regression_compare():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.compare_with_baseline())



@app.route('/api/diagnostics/regression/quick', methods=['GET'])

def diagnostics_regression_quick():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_check())



@app.route('/api/diagnostics/regression/full', methods=['GET'])

def diagnostics_regression_full():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_regression())



@app.route('/api/diagnostics/regression', methods=['GET'])

def diagnostics_regression():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_regression())



@app.route('/api/diagnostics/release-gate', methods=['GET'])

def diagnostics_release_gate():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_release_check())



@app.route('/api/diagnostics/continuous-monitor', methods=['GET'])

def diagnostics_continuous_monitor():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_continuous_monitoring())



@app.route('/api/diagnostics/quick-check', methods=['GET'])

def diagnostics_quick_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_startup_check())



@app.route('/api/diagnostics/incidents', methods=['GET'])

def diagnostics_incidents():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.get_incidents())



@app.route('/api/diagnostics/history', methods=['GET'])

def diagnostics_history():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.get_history())



@app.route('/api/diagnostics/explain-failure', methods=['GET'])

def diagnostics_explain_failure():

    from core.diagnostics import qa_agent

    return jsonify({"explanation": qa_agent.explain_latest_failure()})







# ---------------------------------------------------------

# STATIC FILES (CATCH-ALL)

# ---------------------------------------------------------



@app.route(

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
        'data', 'server', 'core', 'ai', 'scripts', 'tests', 'audit_reports',
        'services', 'backups', 'task_router', 'research_agent', 'node_modules', '.venv', '.git'
    )

    norm = os.path.normpath(filename).replace('\\', '/').lower().lstrip('/')
    if '..' in norm or norm.startswith('/') or any(norm == p or norm.startswith(f'{p}/') for p in FORBIDDEN_DIR_PREFIXES):
        return jsonify({'error': 'Access forbidden: protected directory'}), 403

    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_STATIC_EXTS:
        return jsonify({'error': 'Access forbidden: unsupported file type'}), 403

    file_path = os.path.join(root_dir, filename)
    if os.path.isfile(file_path):
        st = os.stat(file_path)
        etag = f'"W/{int(st.st_mtime)}-{st.st_size}"'
        if_none_match = request.headers.get('If-None-Match')
        if if_none_match and if_none_match.strip() == etag:
            not_mod = Response(status=304)
            not_mod.headers['ETag'] = etag
            return not_mod

        resp = send_from_directory(root_dir, filename)
        resp.headers['ETag'] = etag

        # Content-type cache policy
        if ext in ('.webp', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.woff', '.woff2', '.ttf'):
            resp.headers['Cache-Control'] = 'public, max-age=86400, stale-while-revalidate=3600'
        elif ext in ('.css', '.js'):
            resp.headers['Cache-Control'] = 'public, max-age=3600, must-revalidate'
        else:
            resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            resp.headers['Pragma'] = 'no-cache'
            resp.headers['Expires'] = '0'
        return resp



    if filename.startswith("api") or request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "API endpoint not found", "code": 404}), 404

    return (

        "File Not Found",

        404

    )





# =========================================================

# START SERVER

# =========================================================





NEXUS_API_VERSION = "2.4.0-search-failover"

SEARCH_ROUTER_VERSION = "2.0.0-multi-provider"



if __name__ == '__main__':

    try:

        from core.system_protection import shield_monitor_service

        shield_monitor_service.start()

        print("[NEXUS Shield] Phase 2 Security Monitoring supervisor started.")

    except Exception as e:

        print(f"[NEXUS Shield Startup] Note: {e}")



    try:

        from core.system_protection import threat_monitoring_service

        threat_monitoring_service.start()

        print("[NEXUS Shield] Phase 3 Threat Monitoring & Correlation supervisor started.")

    except Exception as e:

        print(f"[NEXUS Shield Phase 3 Startup] Note: {e}")



    try:

        from services.research.free_tier_policy import print_free_policy_startup_summary

        print_free_policy_startup_summary()

    except Exception as e:

        print(f"[Policy Startup] Note: {e}")



    print("=" * 60)

    print(f"NEXUS API VERSION: {NEXUS_API_VERSION}")

    print(f"SEARCH ROUTER VERSION: {SEARCH_ROUTER_VERSION}")

    print(f"FRONTEND API BASE: http://localhost:{PORT}")

    print(f"SEARCH ENDPOINT: http://localhost:{PORT}/api/research/fast")

    print(f"CHAT ENDPOINT: http://localhost:{PORT}/api/chat")

    print("=" * 60)

    print(f"[NEXUS Python Server] Starting Flask server on http://localhost:{PORT}")



    try:
        from core.utils.startup_validator import execute_preflight_checks
        from core.utils.config_validator import print_sanitized_config_summary
        print_sanitized_config_summary()
        execute_preflight_checks(NEXUS_HOST, PORT)
    except Exception as e:
        print(f"[NEXUS Startup Preflight] Note: {e}")

    if is_local_dev_auth_bypass_configured():
        is_bypass, reason, _ = evaluate_dev_bypass(None, NEXUS_HOST)
        if is_bypass:
            print("[NEXUS Security] LOCAL DEVELOPMENT AUTHENTICATION BYPASS: ACTIVE (127.0.0.1 loopback only)")
            auth_audit.log_event(
                "LOCAL_DEV_AUTH_BYPASS_STARTUP",
                "system",
                "127.0.0.1",
                True,
                {"status": "active", "mode": "LOCAL DEVELOPMENT ACCESS", "bind_host": NEXUS_HOST, "port": PORT}
            )
        else:
            print(f"[NEXUS Security WARNING] LOCAL DEV AUTH BYPASS REJECTED ON STARTUP: {reason}")
            auth_audit.log_event(
                "LOCAL_DEV_AUTH_BYPASS_STARTUP_REJECTED",
                "system",
                "127.0.0.1",
                False,
                {"reason": reason, "bind_host": NEXUS_HOST, "port": PORT}
            )

    print(f"[NEXUS Python Server] Starting Flask server on http://{NEXUS_HOST}:{PORT}")
    app.run(
        host=NEXUS_HOST,
        port=PORT,
        debug=False,
        threaded=True
    )