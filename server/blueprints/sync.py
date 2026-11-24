"""
Sync and Companion Blueprint (Phase 2, Step 2.5C).
Encapsulates mobile/companion synchronization, device verification,
session clearance, chat history sync, and message exchange (11 URL rules across 7 handlers).
Extracted verbatim from server/server.py.
"""

import os
import sys
import json
import time
from flask import Blueprint, request, jsonify, current_app, has_app_context

try:
    from server import sync_manager
except (ImportError, ModuleNotFoundError):
    import sync_manager

sync_bp = Blueprint('sync', __name__)

__all__ = [
    'sync_bp',
    'check_companion_auth',
    'get_last_companion_active_time',
    'set_last_companion_active_time',
    'sync_ping',
    'verify_token',
    'sync_history',
    'sync_conversations',
    'delete_conversation',
    'clear_session_endpoint',
    'sync_message',
]

last_companion_active_time = 0


def get_last_companion_active_time():
    global last_companion_active_time
    return last_companion_active_time


def set_last_companion_active_time(ts):
    global last_companion_active_time
    last_companion_active_time = ts


class _AppConfigProxy:
    def get(self, key, default=None):
        if has_app_context():
            return current_app.config.get(key, default)
        return default


class _AppProxy:
    config = _AppConfigProxy()


app = _AppProxy()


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





    trusted_file = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            '../../data/trusted_phones.json'
        )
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


# =========================================================
# SYNC & COMPANION ENDPOINTS
# =========================================================

@sync_bp.route(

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





@sync_bp.route(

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





    trusted_file = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            '../../data/trusted_phones.json'
        )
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



@sync_bp.route(

    '/api/sync/history',

    methods=['GET']

)

@sync_bp.route(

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



@sync_bp.route(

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



@sync_bp.route(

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



@sync_bp.route(

    '/api/chat/clear',

    methods=['POST']

)

@sync_bp.route(

    '/api/chat/new',

    methods=['POST']

)

@sync_bp.route(

    '/api/sync/new-session',

    methods=['POST']

)

@sync_bp.route(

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



@sync_bp.route(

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
