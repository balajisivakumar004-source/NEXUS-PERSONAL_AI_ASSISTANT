"""
Research and Grounding Blueprint (Phase 2, Step 2.5B).
Encapsulates fast research, deep research, and live web updates endpoints (4 URL rules).
"""

import time
import uuid
from flask import Blueprint, request, jsonify
from core.auth.decorators import require_authenticated_principal

research_bp = Blueprint('research', __name__)

__all__ = [
    'research_bp',
    'fast_research',
    'api_run_research',
    'cancel_research_request',
    'tavily_updates',
]


@research_bp.route('/api/research/fast', methods=['POST'])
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


@research_bp.route('/api/research', methods=['POST'])
@research_bp.route('/api/research/run', methods=['POST'])
@require_authenticated_principal
def api_run_research():
    data = request.json or {}
    question = (data.get("question") or data.get("query") or data.get("message") or "").strip()
    raw_depth = data.get("depth")
    request_id = data.get("requestId") or data.get("request_id") or f"req-{uuid.uuid4().hex}"

    principal = getattr(request, "current_user", None)
    curr_session = getattr(request, "current_session", None) or {}
    trusted_session = curr_session.get("session_id") or curr_session.get("session_hash")

    if not question:
        return jsonify({"success": False, "error": "Research question cannot be empty.", "requestId": request_id}), 400

    if raw_depth is not None:
        if not isinstance(raw_depth, str) or raw_depth.lower().strip() not in ["quick", "standard", "deep"]:
            return jsonify({"success": False, "error": "Invalid research depth.", "requestId": request_id}), 400
        depth = raw_depth.lower().strip()
    else:
        depth = "standard"

    from core.concurrency import cancellation_registry, RequestCanceledException
    action, _ = cancellation_registry.register_or_join(
        request_id,
        session_id=trusted_session,
        principal=principal
    )
    if action in ("cross_tenant_rejected", "cross_session_rejected"):
        return jsonify({
            "success": False,
            "error": "Forbidden: Request ID belongs to another session or tenant.",
            "requestId": request_id
        }), 403
    if action == "capacity_exhausted":
        return jsonify({
            "success": False,
            "error": "Service temporarily at capacity for active research requests.",
            "requestId": request_id
        }), 503
    if action != "owner":
        return jsonify({
            "success": False,
            "error": f"Conflict: Duplicate or already-terminal request ID ({action}).",
            "status": action,
            "requestId": request_id
        }), 409

    try:
        from services.research import run_research
        from core.utils.json_safe import to_json_safe

        result = run_research(question=question, depth=depth, request_id=request_id)
        result["requestId"] = request_id
        if "metadata" in result and isinstance(result["metadata"], dict):
            result["metadata"]["requestId"] = request_id
        safe_result = to_json_safe(result)
        if not cancellation_registry.mark_completed(request_id, response_payload=safe_result):
            return jsonify({
                "success": False,
                "status": "canceled",
                "error": "Research operation canceled by user.",
                "report": None,
                "sources": [],
                "requestId": request_id
            }), 200
        return jsonify(safe_result)
    except RequestCanceledException:
        return jsonify({
            "success": False,
            "status": "canceled",
            "error": "Research operation canceled by user.",
            "report": None,
            "sources": [],
            "requestId": request_id
        }), 200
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
    finally:
        cancellation_registry.ensure_signalled(request_id)


@research_bp.route('/api/research/cancel', methods=['POST'])
@require_authenticated_principal
def cancel_research_request():
    try:
        data = request.json or {}
        req_id = data.get("requestId") or data.get("request_id")
        if not req_id:
            return jsonify({"success": False, "error": "Missing requestId parameter."}), 400

        principal = getattr(request, "current_user", None)
        curr_session = getattr(request, "current_session", None) or {}
        trusted_session = curr_session.get("session_id") or curr_session.get("session_hash")

        from core.concurrency import cancellation_registry
        success, status_code = cancellation_registry.cancel_request(
            req_id,
            session_id=trusted_session,
            principal=principal
        )
        if not success:
            if status_code in ("cross_session_rejected", "cross_tenant_rejected"):
                return jsonify({
                    "success": False,
                    "error": "Forbidden: Cannot cancel a request from another session or tenant.",
                    "status": "rejected"
                }), 403
            if status_code in ("cannot_cancel_committing", "cannot_cancel_completed"):
                return jsonify({
                    "success": False,
                    "error": "Conflict: Research request has already completed and cannot be canceled.",
                    "status": status_code
                }), 409
            return jsonify({"success": False, "status": status_code, "requestId": req_id}), 400

        return jsonify({
            "success": True,
            "status": status_code,
            "requestId": req_id
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@research_bp.route('/api/tavily/updates', methods=['GET', 'POST'])
@require_authenticated_principal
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
