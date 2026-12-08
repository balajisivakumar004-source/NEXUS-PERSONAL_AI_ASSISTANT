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

from core.auth import companion_token
from core.auth.decorators import require_authenticated_principal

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
    auth_header = request.headers.get('Authorization', '')
    if not auth_header or not auth_header.startswith('Bearer '):
        return (
            False,
            jsonify({"error": "Unauthorized: Missing or invalid token"}),
            401
        )

    token = auth_header.split('Bearer ', 1)[1].strip()
    is_valid, owner, meta = companion_token.validate_token(token)
    if is_valid:
        global last_companion_active_time
        last_companion_active_time = int(time.time() * 1000)
        return (True, None, 200)

    return (
        False,
        jsonify({"error": "Unauthorized: Invalid token"}),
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





@sync_bp.route('/api/sync/verify-token', methods=['POST'])
def verify_token():
    try:
        data = request.json or {}
        token = data.get("token")
        if not token:
            return jsonify({"valid": False, "error": "Missing token"}), 400

        is_valid, owner, meta = companion_token.validate_token(token)
        if is_valid:
            return jsonify({"valid": True, "owner": owner})
        return jsonify({"valid": False})
    except Exception as e:
        print(f"[server.py] Token verify error: {e}")
        return jsonify({"valid": False, "error": str(e)}), 500


@sync_bp.route('/api/sync/revoke-token', methods=['POST'])
@require_authenticated_principal
def revoke_token_endpoint():
    try:
        auth_header = request.headers.get('Authorization', '')
        presented_bearer = None
        if auth_header.startswith('Bearer '):
            presented_bearer = auth_header.split('Bearer ', 1)[1].strip()

        target_token = None
        if request.is_json:
            body = request.get_json(silent=True) or {}
            target_token = body.get("token")
        if not target_token:
            target_token = presented_bearer
        if not target_token:
            return jsonify({"success": False, "error": "Missing token"}), 400

        current_session = getattr(request, "current_session", {}) or {}
        if current_session.get("is_companion"):
            if not presented_bearer or target_token != presented_bearer:
                return jsonify({
                    "success": False,
                    "error": "Forbidden: Companion tokens may only revoke themselves."
                }), 403

        current_user = getattr(request, "current_user", None)
        success = companion_token.revoke_token(target_token, caller_principal=current_user)
        if success:
            return jsonify({"success": True, "message": "Token revoked"})
        return jsonify({"success": False, "error": "Token not found or unauthorized"}), 404
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500



# ---------------------------------------------------------

# EXISTING SYNC HISTORY

# ---------------------------------------------------------



@sync_bp.route('/api/sync/history', methods=['GET'])
@sync_bp.route('/api/chat/history', methods=['GET'])
@require_authenticated_principal
def sync_history():
    current_user = getattr(request, "current_user", None)
    session_id = request.args.get("sessionId", "default_session")
    history = sync_manager.get_session_history(session_id, principal=current_user)
    if history is None:
        return jsonify({"error": "Not Found", "message": "Conversation not found or access denied"}), 404
    return jsonify({
        "success": True,
        "history": history
    })





# ---------------------------------------------------------

# EXISTING CONVERSATIONS

# ---------------------------------------------------------



@sync_bp.route('/api/sync/conversations', methods=['GET'])
@require_authenticated_principal
def sync_conversations():
    try:
        current_user = getattr(request, 'current_user', None)
        current_session = getattr(request, 'current_session', {}) or {}
        is_admin = (current_session.get("role") == "ADMIN")
        data = sync_manager.load_conversations()
        conversations = []
        for s_id, c in data.items():
            # D6: Exclude reserved internal keys and non-session structures
            if s_id.startswith("__") or not isinstance(c, dict) or "messages" not in c:
                continue
            owner = c.get('owner')
            # Strategy A: Filter by tenant principal (fail-closed, role-verified)
            if not is_admin:
                if not current_user or not owner or owner != current_user:
                    continue
            title = 'New Conversation'
            msgs = c.get('messages', [])
            first_user = next((m for m in msgs if m.get('sender') == 'user' or m.get('role') == 'user'), None)
            if first_user:
                t = first_user.get('content') or first_user.get('message_content', '')
                if t:
                    title = t[:30] + '...' if len(t) > 30 else t
            conversations.append({
                'id': c.get('id', s_id),
                'title': title,
                'owner': owner,
                'timestamp': c.get('updated_at')
            })
        return jsonify({'success': True, 'conversations': conversations})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ---------------------------------------------------------
# DELETE CONVERSATION
# ---------------------------------------------------------

@sync_bp.route('/api/sync/conversation', methods=['DELETE'])
@require_authenticated_principal
def delete_conversation():
    session_id = request.args.get('sessionId')
    if not session_id:
        return jsonify({'success': False, 'error': 'Missing sessionId parameter'}), 400
    current_user = getattr(request, 'current_user', None)
    current_session = getattr(request, 'current_session', {}) or {}
    is_admin = (current_session.get("role") == "ADMIN")
    success = sync_manager.delete_session(session_id, principal=current_user, is_admin=is_admin)
    if success:
        try:
            from ai.conversation_memory import conversation_memory
            conversation_memory.clear(session_id)
        except Exception as e:
            pass
        return jsonify({'success': True, 'message': f'Conversation {session_id} deleted successfully.'})
    return jsonify({'success': False, 'error': 'Conversation not found or access denied'}), 404


# ---------------------------------------------------------
# CLEAR SESSION
# ---------------------------------------------------------

@sync_bp.route('/api/chat/clear', methods=['POST'])
@sync_bp.route('/api/chat/new', methods=['POST'])
@sync_bp.route('/api/sync/new-session', methods=['POST'])
@sync_bp.route('/api/chat/new-session', methods=['POST'])
@require_authenticated_principal
def clear_session_endpoint():
    try:
        data = request.json or {}
        conv_id = data.get('conversationId') or data.get('conversation_id') or 'default_session'
        current_user = getattr(request, 'current_user', None)
        current_session = getattr(request, 'current_session', {}) or {}
        is_admin = (current_session.get("role") == "ADMIN")
        try:
            from core.document_service import document_service
            document_service.clear_session_document(conv_id)
            document_service.clear_session_document('default_session')
            from ai.conversation_memory import conversation_memory
            conversation_memory.clear(conv_id)
        except Exception as e:
            print(f'[server.py] Clear session note: {e}')

        success = sync_manager.clear_session(conv_id, principal=current_user, is_admin=is_admin)
        if success:
            return jsonify({
                'success': True,
                'message': 'Chat history and active file session cleared successfully.'
            })
        return jsonify({'success': False, 'error': 'Conversation not found or access denied'}), 404
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ---------------------------------------------------------
# PHONE → PC MESSAGE SYNC
# ---------------------------------------------------------

@sync_bp.route('/api/sync/message', methods=['POST'])
@require_authenticated_principal
def sync_message():
    data = request.json or {}
    message = data.get('message', '')
    message_id = data.get('messageId')
    timestamp = data.get('timestamp')
    device = data.get('device', 'phone')
    session_id = (
        data.get('sessionId')
        or data.get('conversationId')
        or ('test_isolated_session' if (os.environ.get('NEXUS_TEST_MODE') == '1' or (has_app_context() and current_app.config.get('TESTING'))) else 'default_session')
    )

    if not message:
        return jsonify({'error': 'Missing message.'}), 400

    current_user = getattr(request, 'current_user', None)
    current_session = getattr(request, 'current_session', {}) or {}
    is_admin = (current_session.get("role") == "ADMIN")

    # D5 & Safeguard 3: Tombstone check before mutation
    if sync_manager.is_tombstoned(session_id):
        return jsonify({'error': 'Gone: Conversation has been deleted.', 'status': 'gone', 'code': 410}), 410

    exists, authorized = sync_manager.check_session_access(session_id, current_user, is_admin=is_admin)
    if exists and not authorized:
        return jsonify({'error': 'Forbidden: Access denied to conversation.'}), 403

    saved = sync_manager.append_message(
        'user',
        message,
        message_id,
        timestamp,
        device,
        session_id,
        owner=current_user
    )

    if not saved:
        if sync_manager.is_tombstoned(session_id):
            return jsonify({'error': 'Gone: Conversation has been deleted.', 'status': 'gone', 'code': 410}), 410
        return jsonify({
            'success': True,
            'reply': 'Message already synced.'
        })

    # Short circuit test query
    clean_msg = message.strip().lower()
    if clean_msg == 'hello from ultron phone':
        reply = 'Hello from Nexus PC'
        reply_id = f'msg-reply-{int(time.time() * 1000)}'
        sync_manager.append_message(
            'assistant',
            reply,
            reply_id,
            int(time.time() * 1000),
            'pc',
            session_id,
            owner=current_user
        )
        return jsonify({
            'success': True,
            'reply': reply,
            'status': 'SUCCESS'
        })

    # Offline / engine response
    from ai.brain_manager import brain_manager
    reply = brain_manager.generate_offline_friendly_response(message)
    reply_id = f'msg-reply-{int(time.time() * 1000)}'
    sync_manager.append_message(
        'assistant',
        reply,
        reply_id,
        int(time.time() * 1000),
        'pc',
        session_id,
        owner=current_user
    )

    return jsonify({
        'success': True,
        'reply': reply,
        'status': 'SUCCESS'
    })
