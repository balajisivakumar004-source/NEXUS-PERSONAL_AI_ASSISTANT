"""
server.blueprints.chat
----------------------
Chat Blueprint for NEXUS (Phase 2, Step 2.5D Migration).
Encapsulates /api/chat/cancel, /api/chat, /api/ultron, and /api/database/chat-history.
Preserves exact handler behavior, shared state, engine synchronization, and idempotency.
"""

import os
import sys
import time
import json
import uuid
import threading
from flask import (
    Blueprint,
    request,
    jsonify,
    Response,
    stream_with_context,
    current_app,
    has_app_context,
)

try:
    from server import sync_manager
except (ImportError, ModuleNotFoundError):
    import sync_manager

try:
    from services.chat_orchestrator import ChatRequest, chat_orchestrator
except (ImportError, ModuleNotFoundError):
    from chat_orchestrator import ChatRequest, chat_orchestrator

from core.auth.decorators import require_authenticated_principal


chat_bp = Blueprint("chat", __name__)

# Shared request deduplication cache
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


class _AppConfigProxy:
    def get(self, key, default=None):
        if has_app_context():
            return current_app.config.get(key, default)
        return default


class _AppProxy:
    config = _AppConfigProxy()


app = _AppProxy()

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








_engine_instance = None
_last_synced_instance = None


def get_ultron_core_engine():
    """Returns singleton UltronCore instance with dynamic synchronization across modules."""
    global _engine_instance, _last_synced_instance
    srv = sys.modules.get("server.server")
    if srv is not None and hasattr(srv, "_engine_instance"):
        external = srv._engine_instance
        if external is not _last_synced_instance:
            _engine_instance = external
            _last_synced_instance = external

    if _engine_instance is None:
        from core.ultron_core import UltronCore
        _engine_instance = UltronCore(history_provider=sync_manager)
        _last_synced_instance = _engine_instance
        if srv is not None:
            srv._engine_instance = _engine_instance

    return _engine_instance


def set_ultron_core_engine(engine):
    """Injects or resets the UltronCore engine instance across modules."""
    global _engine_instance, _last_synced_instance
    _engine_instance = engine
    _last_synced_instance = engine
    srv = sys.modules.get("server.server")
    if srv is not None:
        srv._engine_instance = engine



@chat_bp.route('/api/chat/cancel', methods=['POST'])
@require_authenticated_principal
def cancel_chat_request():
    try:
        data = request.json or {}
        req_id = data.get('requestId') or data.get('request_id')
        if not req_id:
            return jsonify({'error': 'Missing requestId parameter.'}), 400

        session_id = data.get('conversationId') or data.get('sessionId') or data.get('session_id')
        current_user = getattr(request, "current_user", None)
        from core.concurrency import cancellation_registry
        success, status_code = cancellation_registry.cancel_request(req_id, session_id=session_id, principal=current_user)
        if not success:
            if status_code in ("cross_session_rejected", "cross_tenant_rejected"):
                return jsonify({
                    'error': 'Forbidden: Cannot cancel a request originating from another session or tenant.',
                    'status': 'rejected'
                }), 403
            if status_code == "cannot_cancel_committing":
                return jsonify({
                    'error': 'Conflict: Request has passed the commit point of no return and cannot be canceled.',
                    'status': 'cannot_cancel_committing'
                }), 409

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



@chat_bp.route('/api/ultron', methods=['POST'])
@chat_bp.route('/api/chat', methods=['POST'])
@require_authenticated_principal
def process_chat():
    t_chat_start = time.time()
    try:
        current_user = getattr(request, "current_user", None)
        current_session = getattr(request, "current_session", {}) or {}
        is_admin = (current_session.get("role") == "ADMIN")
        data = request.json or {}

        message = data.get("message", "")
        image_data = data.get("image_data") or data.get("image")
        file_data = data.get("file_data") or data.get("file") or image_data
        file_name = data.get("file_name") or data.get("name")
        file_type = data.get("file_type") or data.get("type")
        file_id = data.get("file_id") or data.get("fileId")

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

        stream = data.get("stream", False)
        page = data.get("page", "home")
        provider = data.get("provider", None)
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
        conversation_id = data.get("conversationId")

        # Tenant ownership validation on requested conversation
        if conversation_id:
            exists, authorized = sync_manager.check_session_access(conversation_id, current_user, is_admin=is_admin)
            if exists and not authorized:
                return jsonify({
                    "success": False,
                    "error": "Forbidden: Access denied to conversation.",
                    "code": 403
                }), 403

        # Extract or generate stable request and message IDs
        req_id = data.get("requestId") or data.get("request_id") or f"req-{uuid.uuid4().hex[:12]}"
        user_msg_id = data.get("messageId") or data.get("message_id") or f"msg-user-{req_id}"
        assistant_msg_id = f"msg-assistant-{req_id}"

        if not message and not file_data and not image_data:
            return jsonify({
                "error": "Missing message or file parameter."
            }), 400

        workspace = data.get("workspace")
        selected_place = data.get("selected_place")

        chat_req = ChatRequest(
            message=message,
            conversation_id=conversation_id,
            request_id=req_id,
            user_message_id=user_msg_id,
            assistant_message_id=assistant_msg_id,
            stream=stream,
            page=page,
            provider=provider,
            intent=intent,
            latitude=lat_val,
            longitude=lon_val,
            location_source=location_source,
            image_data=image_data,
            file_data=file_data,
            file_name=file_name,
            file_type=file_type,
            file_id=file_id,
            workspace=workspace,
            selected_place=selected_place,
            owner=current_user,
            device="web",
            is_admin=is_admin,
        )

        if stream:
            def generate():
                for stream_item in chat_orchestrator.orchestrate_stream(chat_req):
                    yield json.dumps(stream_item) + "\n"

            return Response(stream_with_context(generate()), mimetype="application/x-ndjson")

        result = chat_orchestrator.orchestrate(chat_req)

        if result.is_canceled or result.is_cached or result.is_guard_blocked or result.status_code != 200:
            return jsonify(result.payload), result.status_code

        return jsonify(result.payload), result.status_code

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[server.py] Process chat error: {e}")
        return jsonify({
            "error": str(e),
            "reply": "An error occurred."
        }), 500


# =========================================================

# POSTGRESQL CHAT HISTORY API

# =========================================================





@chat_bp.route('/api/database/chat-history', methods=['GET'])
@require_authenticated_principal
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



        current_user = getattr(request, "current_user", None)

        user_id = get_or_create_user(principal_name=current_user)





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



__all__ = [
    "chat_bp",
    "process_chat",
    "cancel_chat_request",
    "get_database_chat_history",
    "save_chat_to_postgres",
    "save_assistant_to_postgres",
    "get_ultron_core_engine",
    "set_ultron_core_engine",
    "_engine_instance",
    "_processed_requests",
    "_processed_requests_lock",
    "_canceled_chat_requests",
    "_canceled_chat_requests_lock",
    "_clean_expired_requests",
]
