"""
Hardware and Automation Devices Blueprint (Phase 2, Step 2.5B).
Encapsulates Phone status/action and PC status/telemetry/apps/processes endpoints (11 URL rules).
"""

from flask import Blueprint, request, jsonify

devices_bp = Blueprint('devices', __name__)

__all__ = [
    'devices_bp',
    'get_phone_status',
    'get_phone_apps',
    'execute_phone_action',
    'open_phone_app',
    'refresh_phone_status',
    'get_pc_status',
    'get_pc_telemetry',
    'get_pc_apps',
    'get_pc_processes',
    'execute_pc_action',
    'open_pc_app',
]


@devices_bp.route('/api/phone/status', methods=['GET'])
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


@devices_bp.route('/api/phone/apps', methods=['GET'])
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


@devices_bp.route('/api/phone/action', methods=['POST'])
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


@devices_bp.route('/api/phone/open-app', methods=['POST'])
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


@devices_bp.route('/api/phone/refresh', methods=['POST'])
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


@devices_bp.route('/api/pc/status', methods=['GET'])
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


@devices_bp.route('/api/pc/telemetry', methods=['GET'])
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


@devices_bp.route('/api/pc/apps', methods=['GET'])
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


@devices_bp.route('/api/pc/processes', methods=['GET'])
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


@devices_bp.route('/api/pc/action', methods=['POST'])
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


@devices_bp.route('/api/pc/open-app', methods=['POST'])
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
