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



# Add root directory to sys.path before any project-level imports
_PROJECT_ROOT = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        '..'
    )
)
if not sys.path or os.path.normcase(os.path.abspath(sys.path[0])) != os.path.normcase(_PROJECT_ROOT):
    sys.path.insert(0, _PROJECT_ROOT)


# Sliding in-memory request idempotency cache and chat shared state
# (Relocated to server.blueprints.chat in Step 2.5D; re-exported for compatibility)
_engine_instance = None
try:
    from server.blueprints.chat import (
        _processed_requests,
        _processed_requests_lock,
        _canceled_chat_requests,
        _canceled_chat_requests_lock,
        _clean_expired_requests,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.chat import (
        _processed_requests,
        _processed_requests_lock,
        _canceled_chat_requests,
        _canceled_chat_requests_lock,
        _clean_expired_requests,
    )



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


@app.after_request
def apply_security_response_headers(response):
    """Apply baseline HTTP security response headers without overwriting explicit values."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response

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
# AUTHENTICATION API ROUTES (Phase 2, Step 2.4 Blueprint Migration)
# ------------------------------------------------------------------------------
try:
    from server.blueprints.auth import (
        auth_bp,
        auth_status,
        auth_setup,
        auth_login,
        auth_logout,
        auth_revoke_all,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.auth import (
        auth_bp,
        auth_status,
        auth_setup,
        auth_login,
        auth_logout,
        auth_revoke_all,
    )

app.register_blueprint(auth_bp)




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



def _load_dotenv_if_allowed(env_path: str = ENV_PATH) -> bool:
    """Load .env into os.environ only when NEXUS_TEST_MODE != '1'."""
    if os.environ.get("NEXUS_TEST_MODE") == "1":
        return False

    if not os.path.exists(env_path):
        return False

    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    key = k.strip()
                    if key not in os.environ or not os.environ[key]:
                        os.environ[key] = v.strip()
        return True
    except Exception as e:
        print(f"[server.py] Error loading .env: {e}")
        return False


_load_dotenv_if_allowed()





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



# ---------------------------------------------------------
# COMPANION AUTHENTICATION & STATE (Phase 2, Step 2.5C Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.sync import (
        check_companion_auth,
        get_last_companion_active_time,
        set_last_companion_active_time,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.sync import (
        check_companion_auth,
        get_last_companion_active_time,
        set_last_companion_active_time,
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
# PHONE CONTROL & HARDWARE DEVICES (Phase 2, Step 2.5B Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.devices import (
        devices_bp,
        get_phone_status,
        get_phone_apps,
        execute_phone_action,
        open_phone_app,
        refresh_phone_status,
        get_pc_status,
        get_pc_telemetry,
        get_pc_apps,
        get_pc_processes,
        execute_pc_action,
        open_pc_app,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.devices import (
        devices_bp,
        get_phone_status,
        get_phone_apps,
        execute_phone_action,
        open_phone_app,
        refresh_phone_status,
        get_pc_status,
        get_pc_telemetry,
        get_pc_apps,
        get_pc_processes,
        execute_pc_action,
        open_pc_app,
    )

app.register_blueprint(devices_bp)

# ---------------------------------------------------------
# TASKS API ROUTES (Phase 2, Step 2.5A Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.tasks import (
        tasks_bp,
        get_tasks_endpoint,
        create_task_endpoint,
        update_task_endpoint,
        toggle_task_endpoint,
        delete_task_endpoint,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.tasks import (
        tasks_bp,
        get_tasks_endpoint,
        create_task_endpoint,
        update_task_endpoint,
        toggle_task_endpoint,
        delete_task_endpoint,
    )

app.register_blueprint(tasks_bp)



# ---------------------------------------------------------
# CALENDAR & REMINDERS API (Phase 2, Step 2.5A Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.calendar import (
        calendar_bp,
        get_calendar_events,
        create_calendar_event,
        update_calendar_event,
        delete_calendar_event,
        get_pending_calendar_reminders,
        acknowledge_calendar_reminders,
        check_calendar_reminders,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.calendar import (
        calendar_bp,
        get_calendar_events,
        create_calendar_event,
        update_calendar_event,
        delete_calendar_event,
        get_pending_calendar_reminders,
        acknowledge_calendar_reminders,
        check_calendar_reminders,
    )

app.register_blueprint(calendar_bp)



# ---------------------------------------------------------
# UNIFIED LOCATION, NEWS & CORE RESEARCH (Phase 2, Step 2.5B Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.location import (
        location_bp,
        get_current_location_endpoint,
        update_location_endpoint,
        manual_location_endpoint,
        clear_location_endpoint,
        get_weather,
        get_maps_places,
    )
    from server.blueprints.news import (
        news_bp,
        get_latest_news_api,
        refresh_news_api,
        get_news_categories,
    )
    from server.blueprints.research import (
        research_bp,
        fast_research,
        api_run_research,
        tavily_updates,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.location import (
        location_bp,
        get_current_location_endpoint,
        update_location_endpoint,
        manual_location_endpoint,
        clear_location_endpoint,
        get_weather,
        get_maps_places,
    )
    from blueprints.news import (
        news_bp,
        get_latest_news_api,
        refresh_news_api,
        get_news_categories,
    )
    from blueprints.research import (
        research_bp,
        fast_research,
        api_run_research,
        tavily_updates,
    )

app.register_blueprint(location_bp)
app.register_blueprint(news_bp)
app.register_blueprint(research_bp)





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





# ---------------------------------------------------------
# DIAGNOSTICS & HEALTH ENDPOINTS (Phase 2, Step 2.5C Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.diagnostics import (
        diagnostics_bp,
        get_provider_health,
        get_routing_diagnostics,
        run_system_check_endpoint,
        run_quick_check_endpoint,
        run_full_health_endpoint,
        run_performance_report_endpoint,
        diagnostics_system_check,
        diagnostics_realworld_qa,
        diagnostics_full_check,
        diagnostics_create_baseline,
        diagnostics_get_baseline,
        diagnostics_regression_compare,
        diagnostics_regression_quick,
        diagnostics_regression_full,
        diagnostics_regression,
        diagnostics_release_gate,
        diagnostics_continuous_monitor,
        diagnostics_quick_check,
        diagnostics_incidents,
        diagnostics_history,
        diagnostics_explain_failure,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.diagnostics import (
        diagnostics_bp,
        get_provider_health,
        get_routing_diagnostics,
        run_system_check_endpoint,
        run_quick_check_endpoint,
        run_full_health_endpoint,
        run_performance_report_endpoint,
        diagnostics_system_check,
        diagnostics_realworld_qa,
        diagnostics_full_check,
        diagnostics_create_baseline,
        diagnostics_get_baseline,
        diagnostics_regression_compare,
        diagnostics_regression_quick,
        diagnostics_regression_full,
        diagnostics_regression,
        diagnostics_release_gate,
        diagnostics_continuous_monitor,
        diagnostics_quick_check,
        diagnostics_incidents,
        diagnostics_history,
        diagnostics_explain_failure,
    )

app.register_blueprint(diagnostics_bp)

@app.route(

    '/api/status',

    methods=['GET']

)

def get_status():



    global cached_device_status





    companion_connected = (

        int(time.time() * 1000)

        - get_last_companion_active_time()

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
# SYSTEM CONFIGURATION & BRAIN INTELLIGENCE (Phase 2, Step 2.5B Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.system import (
        system_bp,
        get_brain_config,
        update_brain_config,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.system import (
        system_bp,
        get_brain_config,
        update_brain_config,
    )

app.register_blueprint(system_bp)

# ---------------------------------------------------------
# MULTIMODAL, VISION & MEDIA (Phase 2, Step 2.5B Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.media import (
        media_bp,
        process_document_understanding,
        process_ocr,
        api_generate_image,
        api_image_history,
        api_image_view,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.media import (
        media_bp,
        process_document_understanding,
        process_ocr,
        api_generate_image,
        api_image_history,
        api_image_view,
    )

app.register_blueprint(media_bp)

# ---------------------------------------------------------
# NEXUS VAULT & DOCUMENT INTELLIGENCE (Phase 2, Step 2.5A Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.vault import (
        vault_bp,
        api_documents_upload,
        api_documents_query,
        api_documents_summarize,
        api_documents_clear,
        get_vault_files,
        get_vault_stats,
        upload_vault_file,
        get_vault_file_meta,
        get_vault_file_content,
        view_vault_file,
        download_vault_file,
        rename_vault_file,
        delete_vault_file,
        summarize_vault_file,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.vault import (
        vault_bp,
        api_documents_upload,
        api_documents_query,
        api_documents_summarize,
        api_documents_clear,
        get_vault_files,
        get_vault_stats,
        upload_vault_file,
        get_vault_file_meta,
        get_vault_file_content,
        view_vault_file,
        download_vault_file,
        rename_vault_file,
        delete_vault_file,
        summarize_vault_file,
    )

app.register_blueprint(vault_bp)



# ---------------------------------------------------------
# CHAT & ULTRON BLUEPRINT (Phase 2, Step 2.5D Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.chat import (
        chat_bp,
        process_chat,
        cancel_chat_request,
        get_database_chat_history,
        save_chat_to_postgres,
        save_assistant_to_postgres,
        get_ultron_core_engine,
        set_ultron_core_engine,
        _processed_requests,
        _processed_requests_lock,
        _canceled_chat_requests,
        _canceled_chat_requests_lock,
        _clean_expired_requests,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.chat import (
        chat_bp,
        process_chat,
        cancel_chat_request,
        get_database_chat_history,
        save_chat_to_postgres,
        save_assistant_to_postgres,
        get_ultron_core_engine,
        set_ultron_core_engine,
        _processed_requests,
        _processed_requests_lock,
        _canceled_chat_requests,
        _canceled_chat_requests_lock,
        _clean_expired_requests,
    )

app.register_blueprint(chat_bp)

# ---------------------------------------------------------
# SYNC & COMPANION ENDPOINTS (Phase 2, Step 2.5C Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.sync import (
        sync_bp,
        sync_ping,
        verify_token,
        sync_history,
        sync_conversations,
        delete_conversation,
        clear_session_endpoint,
        sync_message,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.sync import (
        sync_bp,
        sync_ping,
        verify_token,
        sync_history,
        sync_conversations,
        delete_conversation,
        clear_session_endpoint,
        sync_message,
    )

app.register_blueprint(sync_bp)

# ---------------------------------------------------------
# UNIFIED SCHEDULER & COMPATIBILITY ROUTES (Phase 2, Step 2.5A Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.scheduler import (
        scheduler_bp,
        _execute_local_scheduler_fallback,
        forward_to_scheduler_bridge,
        scheduler_list,
        scheduler_create,
        scheduler_cancel,
        scheduler_edit,
        scheduler_notified,
        scheduler_sync,
        api_schedule_list_items,
        api_schedule_health,
        api_schedule_create_item,
        api_schedule_get_item,
        api_schedule_update_item,
        api_schedule_delete_item,
        api_schedule_agenda,
        api_schedule_parse_preview,
        api_schedule_snooze,
        api_schedule_notifications_pending,
        api_schedule_notifications_ack,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.scheduler import (
        scheduler_bp,
        _execute_local_scheduler_fallback,
        forward_to_scheduler_bridge,
        scheduler_list,
        scheduler_create,
        scheduler_cancel,
        scheduler_edit,
        scheduler_notified,
        scheduler_sync,
        api_schedule_list_items,
        api_schedule_health,
        api_schedule_create_item,
        api_schedule_get_item,
        api_schedule_update_item,
        api_schedule_delete_item,
        api_schedule_agenda,
        api_schedule_parse_preview,
        api_schedule_snooze,
        api_schedule_notifications_pending,
        api_schedule_notifications_ack,
    )

app.register_blueprint(scheduler_bp)



# ---------------------------------------------------------
# NEXUS SHIELD — SYSTEM PROTECTION ENDPOINTS (Phase 2, Step 2.4 Blueprint Migration)
# ---------------------------------------------------------
try:
    from server.blueprints.shield import (
        shield_bp,
        api_shield_status,
        api_shield_defender,
        api_shield_firewall,
        api_shield_threats,
        api_shield_health,
        api_shield_refresh,
        api_shield_events,
        api_shield_events_recent,
        api_shield_processes,
        api_shield_startup,
        api_shield_devices,
        api_shield_sessions,
        api_shield_monitor_health,
        api_shield_tasks,
        api_shield_services,
        api_shield_trusted_devices,
        api_shield_enroll_device,
        api_shield_revoke_device,
        api_shield_threats_active,
        api_shield_threat_detail,
        api_shield_alerts,
        api_shield_alert_ack,
        api_shield_risk_summary,
        api_shield_scoring_health,
        api_shield_policies,
        api_shield_policy_enable,
        api_shield_policy_disable,
        api_shield_policy_set_mode,
        api_shield_actions,
        api_shield_actions_pending,
        api_shield_action_detail,
        api_shield_action_challenge,
        api_shield_action_approve,
        api_shield_action_reject,
        api_shield_actions_request_quick_scan,
        api_shield_actions_audit,
        api_shield_trust_items,
        api_shield_trust_suppress,
        api_shield_trust_remove,
        api_shield_actions_audit_integrity,
        api_shield_mode,
        api_shield_intelligence_ask,
        api_shield_intelligence_briefing,
        api_shield_intelligence_context,
        api_shield_intelligence_evidence,
    )
except (ImportError, ModuleNotFoundError):
    from blueprints.shield import (
        shield_bp,
        api_shield_status,
        api_shield_defender,
        api_shield_firewall,
        api_shield_threats,
        api_shield_health,
        api_shield_refresh,
        api_shield_events,
        api_shield_events_recent,
        api_shield_processes,
        api_shield_startup,
        api_shield_devices,
        api_shield_sessions,
        api_shield_monitor_health,
        api_shield_tasks,
        api_shield_services,
        api_shield_trusted_devices,
        api_shield_enroll_device,
        api_shield_revoke_device,
        api_shield_threats_active,
        api_shield_threat_detail,
        api_shield_alerts,
        api_shield_alert_ack,
        api_shield_risk_summary,
        api_shield_scoring_health,
        api_shield_policies,
        api_shield_policy_enable,
        api_shield_policy_disable,
        api_shield_policy_set_mode,
        api_shield_actions,
        api_shield_actions_pending,
        api_shield_action_detail,
        api_shield_action_challenge,
        api_shield_action_approve,
        api_shield_action_reject,
        api_shield_actions_request_quick_scan,
        api_shield_actions_audit,
        api_shield_trust_items,
        api_shield_trust_suppress,
        api_shield_trust_remove,
        api_shield_actions_audit_integrity,
        api_shield_mode,
        api_shield_intelligence_ask,
        api_shield_intelligence_briefing,
        api_shield_intelligence_context,
        api_shield_intelligence_evidence,
    )

app.register_blueprint(shield_bp)

# (Diagnostics endpoints migrated to server/blueprints/diagnostics.py in Step 2.5C)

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

        # Local startup banner intentionally avoids importing the eager services.research package
        # (research engines, providers, google.genai, pydantic) during backend initialization.
        _free_only_val = os.environ.get("FREE_ONLY_MODE", "true").strip().lower()
        _free_only_enabled = _free_only_val in ("true", "1", "yes", "on")
        _free_status_str = "ENABLED" if _free_only_enabled else "DISABLED"
        print("=" * 60)
        print("NEXUS RESEARCH FREE-ONLY POLICY")
        print("=" * 60)
        print(f"FREE_ONLY_MODE: {_free_status_str}")
        if _free_only_enabled:
            print("Gemini paid grounding: BLOCKED")
            print("Paid OpenRouter routes: BLOCKED")
            print("Paid provider fallback: BLOCKED")
            print("Deny-by-default policy: ACTIVE")
        else:
            print("Paid routes: PERMITTED (Paid mode explicitly configured)")
        print("=" * 60)

    except Exception as e:

        print(f"[Policy Startup] Note: {e}")



    print("=" * 60)

    print(f"NEXUS API VERSION: {NEXUS_API_VERSION}")

    print(f"SEARCH ROUTER VERSION: {SEARCH_ROUTER_VERSION}")

    print(f"LISTENER BIND TARGET: {NEXUS_HOST}:{PORT} (HTTPS readiness pending preflight & TLS validation)")

    print("=" * 60)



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

    from core.config.tls_config import (
        TlsConfigurationError,
        _normalize_host_token,
        build_server_ssl_context,
        get_advertised_hosts,
        is_wildcard_host,
        validate_deployment_bind,
        validate_server_tls_config,
    )
    mode = validate_deployment_bind(NEXUS_HOST)
    cert_path, key_path = validate_server_tls_config(NEXUS_HOST)
    ssl_ctx = build_server_ssl_context(cert_path, key_path)

    advertised_hosts = get_advertised_hosts(required=False)
    client_host = None
    if advertised_hosts:
        client_host = advertised_hosts[0]
    elif not is_wildcard_host(NEXUS_HOST):
        client_host = _normalize_host_token(NEXUS_HOST)

    if client_host:
        url_host = f"[{client_host}]" if ":" in client_host and not client_host.startswith("[") else client_host
        print(f"[NEXUS Python Server] Intended HTTPS bind: {NEXUS_HOST}:{PORT} (advertised host: {url_host}; binding listener...)")
    else:
        print(f"[NEXUS Python Server] Intended HTTPS bind: {NEXUS_HOST}:{PORT} (no client-facing identity configured; binding listener...)")

    if mode == "production":
        try:
            from cheroot.wsgi import Server as CherootWSGIServer
            from cheroot.ssl.builtin import BuiltinSSLAdapter
        except ImportError as exc:
            raise TlsConfigurationError(
                "Production mode requires 'cheroot' WSGI server (not installed); "
                "refusing fallback to Werkzeug development server."
            ) from exc
        ssl_adapter = BuiltinSSLAdapter(str(cert_path), str(key_path))
        ssl_adapter.context = ssl_ctx
        wsgi_server = CherootWSGIServer((NEXUS_HOST, PORT), app)
        wsgi_server.ssl_adapter = ssl_adapter
        print(f"[NEXUS Python Server] Starting Cheroot HTTPS WSGI listener on bind {NEXUS_HOST}:{PORT}")
        wsgi_server.start()
    else:
        import signal
        import threading
        from werkzeug.serving import make_server
        from core.utils.startup_validator import remove_pid_file

        print(f"[NEXUS Python Server] Starting Flask HTTPS development listener (loopback-only) on bind {NEXUS_HOST}:{PORT}")
        http_srv = make_server(NEXUS_HOST, PORT, app, threaded=True, ssl_context=ssl_ctx)
        prev_handlers = {}

        def _handle_api_shutdown(signum, frame):
            threading.Thread(target=http_srv.shutdown, daemon=True).start()

        for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, sig_name, None)
            if sig is not None and threading.current_thread() is threading.main_thread():
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, _handle_api_shutdown)

        try:
            http_srv.serve_forever()
        except KeyboardInterrupt:
            print("[NEXUS Python Server] Graceful shutdown requested.")
        finally:
            for sig, prev in prev_handlers.items():
                try:
                    signal.signal(sig, prev)
                except Exception:
                    pass
            try:
                http_srv.server_close()
            except Exception:
                pass
            for svc_name in ("shield_monitor_service", "threat_monitoring_service"):
                try:
                    svc = locals().get(svc_name) or globals().get(svc_name)
                    if svc is not None and hasattr(svc, "stop"):
                        svc.stop()
                except Exception:
                    pass
            try:
                remove_pid_file()
            except Exception:
                pass