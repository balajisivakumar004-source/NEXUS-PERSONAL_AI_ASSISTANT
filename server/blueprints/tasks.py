"""
NEXUS Tasks Routes Blueprint
Phase 2, Step 2.5A Controlled Architectural Extraction
"""
from flask import Blueprint, request, jsonify

tasks_bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")

@tasks_bp.route('', methods=['GET'])

def get_tasks_endpoint():

    try:

        from core.task_service import task_service

        filter_type = request.args.get('filter')

        res = task_service.get_tasks(filter_type=filter_type)

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "tasks": [], "error": str(e)}), 500





@tasks_bp.route('', methods=['POST'])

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





@tasks_bp.route('/<task_id>', methods=['PUT'])

def update_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        data = request.get_json(silent=True) or {}

        res = task_service.update_task(task_id, data)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@tasks_bp.route('/<task_id>/toggle', methods=['PATCH', 'POST'])

def toggle_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        res = task_service.toggle_task(task_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@tasks_bp.route('/<task_id>', methods=['DELETE'])

def delete_task_endpoint(task_id):

    try:

        from core.task_service import task_service

        res = task_service.delete_task(task_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------


__all__ = [
    "tasks_bp",
    "get_tasks_endpoint",
    "create_task_endpoint",
    "update_task_endpoint",
    "toggle_task_endpoint",
    "delete_task_endpoint",
]
