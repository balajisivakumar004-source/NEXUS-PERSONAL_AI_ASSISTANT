"""
NEXUS Calendar & Reminders Routes Blueprint
Phase 2, Step 2.5A Controlled Architectural Extraction
"""
from flask import Blueprint, request, jsonify

calendar_bp = Blueprint("calendar", __name__)



@calendar_bp.route('/api/calendar', methods=['GET'])

@calendar_bp.route('/api/calendar/events', methods=['GET'])

def get_calendar_events():

    try:

        from core.calendar_service import calendar_service

        filter_type = request.args.get('filter')

        res = calendar_service.get_events(filter_type=filter_type)

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "events": [], "error": str(e)}), 500





@calendar_bp.route('/api/calendar/events', methods=['POST'])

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





@calendar_bp.route('/api/calendar/events/<event_id>', methods=['PUT'])

def update_calendar_event(event_id):

    try:

        from core.calendar_service import calendar_service

        data = request.get_json(silent=True) or {}

        res = calendar_service.update_event(event_id, data)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@calendar_bp.route('/api/calendar/events/<event_id>', methods=['DELETE'])

def delete_calendar_event(event_id):

    try:

        from core.calendar_service import calendar_service

        res = calendar_service.delete_event(event_id)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@calendar_bp.route('/api/calendar/reminders/pending', methods=['GET'])

def get_pending_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        reminders = calendar_service.get_pending_reminders()

        return jsonify({"success": True, "reminders": reminders}), 200

    except Exception as e:

        return jsonify({"success": False, "reminders": [], "error": str(e)}), 500





@calendar_bp.route('/api/calendar/reminders/ack', methods=['POST'])

def acknowledge_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        data = request.get_json(silent=True) or {}

        ids = data.get("ids", [])

        calendar_service.acknowledge_reminders(ids)

        return jsonify({"success": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@calendar_bp.route('/api/calendar/reminders/check', methods=['GET', 'POST'])

def check_calendar_reminders():

    try:

        from core.calendar_service import calendar_service

        fired = calendar_service.check_and_trigger_reminders()

        return jsonify({"success": True, "fired": fired}), 200

    except Exception as e:

        return jsonify({"success": False, "fired": [], "error": str(e)}), 500







__all__ = [
    "calendar_bp",
    "get_calendar_events",
    "create_calendar_event",
    "update_calendar_event",
    "delete_calendar_event",
    "get_pending_calendar_reminders",
    "acknowledge_calendar_reminders",
    "check_calendar_reminders",
]
