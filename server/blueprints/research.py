"""
Research and Grounding Blueprint (Phase 2, Step 2.5B).
Encapsulates fast research, deep research, and live web updates endpoints (4 URL rules).
"""

import time
from flask import Blueprint, request, jsonify

research_bp = Blueprint('research', __name__)

__all__ = [
    'research_bp',
    'fast_research',
    'api_run_research',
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


@research_bp.route('/api/tavily/updates', methods=['GET', 'POST'])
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
