"""
NEXUS Unified Scheduler & Legacy Compatibility Routes Blueprint
Phase 2, Step 2.5A Controlled Architectural Extraction
"""
import time
import logging
from flask import Blueprint, request, jsonify

scheduler_bp = Blueprint("scheduler", __name__)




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



@scheduler_bp.route('/api/scheduler/list', methods=['GET', 'POST'])

def scheduler_list():

    return forward_to_scheduler_bridge("/scheduler/list", {})





@scheduler_bp.route('/api/scheduler/create', methods=['POST'])

def scheduler_create():

    return forward_to_scheduler_bridge("/scheduler/create", request.json or {})





@scheduler_bp.route('/api/scheduler/cancel', methods=['POST'])

def scheduler_cancel():

    return forward_to_scheduler_bridge("/scheduler/cancel", request.json or {})





@scheduler_bp.route('/api/scheduler/edit', methods=['POST'])

def scheduler_edit():

    return forward_to_scheduler_bridge("/scheduler/edit", request.json or {})





@scheduler_bp.route('/api/scheduler/notified', methods=['POST'])

def scheduler_notified():

    return forward_to_scheduler_bridge("/scheduler/notified", request.json or {})





@scheduler_bp.route('/api/scheduler/sync', methods=['POST'])

def scheduler_sync():

    return forward_to_scheduler_bridge("/scheduler/sync", request.json or {})





# ---------------------------------------------------------

# CANONICAL SCHEDULE INTELLIGENCE ENDPOINTS (Section 47)

# ---------------------------------------------------------



@scheduler_bp.route('/api/schedule/items', methods=['GET'])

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





@scheduler_bp.route('/api/schedule/health', methods=['GET'])

def api_schedule_health():

    from core.schedule import schedule_service

    try:

        health_data = schedule_service.scheduler.get_health_status()

        return jsonify(health_data), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@scheduler_bp.route('/api/schedule/items', methods=['POST'])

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





@scheduler_bp.route('/api/schedule/items/<item_id>', methods=['GET'])

def api_schedule_get_item(item_id):

    from core.schedule import schedule_service

    try:

        item = schedule_service.db.get_item(item_id)

        if not item:

            return jsonify({"success": False, "error": f"Schedule item '{item_id}' not found."}), 404

        return jsonify({"success": True, "item": item.to_dict()}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@scheduler_bp.route('/api/schedule/items/<item_id>', methods=['PATCH', 'PUT'])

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





@scheduler_bp.route('/api/schedule/items/<item_id>', methods=['DELETE'])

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





@scheduler_bp.route('/api/schedule/agenda', methods=['GET'])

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





@scheduler_bp.route('/api/schedule/parse', methods=['POST'])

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





@scheduler_bp.route('/api/schedule/snooze', methods=['POST'])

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





@scheduler_bp.route('/api/schedule/notifications/pending', methods=['GET'])

def api_schedule_notifications_pending():

    from core.schedule import schedule_service

    try:

        notifs = schedule_service.scheduler.get_pending_notifications()

        return jsonify({"success": True, "notifications": notifs}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@scheduler_bp.route('/api/schedule/notifications/ack', methods=['POST'])

def api_schedule_notifications_ack():

    from core.schedule import schedule_service

    data = request.json or {}

    ids = data.get("ids", [])

    try:

        schedule_service.scheduler.acknowledge_notifications(ids)

        return jsonify({"success": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500







__all__ = [
    "scheduler_bp",
    "_execute_local_scheduler_fallback",
    "forward_to_scheduler_bridge",
    "scheduler_list",
    "scheduler_create",
    "scheduler_cancel",
    "scheduler_edit",
    "scheduler_notified",
    "scheduler_sync",
    "api_schedule_list_items",
    "api_schedule_health",
    "api_schedule_create_item",
    "api_schedule_get_item",
    "api_schedule_update_item",
    "api_schedule_delete_item",
    "api_schedule_agenda",
    "api_schedule_parse_preview",
    "api_schedule_snooze",
    "api_schedule_notifications_pending",
    "api_schedule_notifications_ack",
]
