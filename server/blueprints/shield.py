"""
NEXUS System Protection (Shield) Routes Blueprint
Phase 2, Step 2.4 Controlled Architectural Extraction
"""
from flask import Blueprint, request, jsonify
from core.auth import get_request_session, require_admin

shield_bp = Blueprint("shield", __name__, url_prefix="/api/shield")

@shield_bp.route('/status', methods=['GET'])
@require_admin

def api_shield_status():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        snapshot = system_protection_service.get_security_snapshot(force_refresh=force)

        data = snapshot.to_dict()

        data["success"] = snapshot.status in ("success", "partial")

        data["cached"] = snapshot.cache_hit

        data["timestamp"] = snapshot.checked_at

        data["health"] = data.get("health_evaluation") or {}

        data["threats"] = data.get("recent_threats") or []

        data["active_threat_count"] = len([t for t in data["threats"] if t.get("status") in ("Active", "Detected")])

        rate_limited = bool(snapshot.timings_ms.get("rate_limited", False))
        data["rate_limited"] = rate_limited

        return jsonify({

            "success": True,

            "status": snapshot.status,

            "cached": snapshot.cache_hit,

            "rate_limited": rate_limited,

            "data": data,

            **data

        }), 200

    except Exception as e:

        return jsonify({"success": False, "status": "error", "error": str(e)}), 500





@shield_bp.route('/defender', methods=['GET'])

def api_shield_defender():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        def_status = system_protection_service.get_defender_status(force_refresh=force)

        return jsonify(def_status.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/firewall', methods=['GET'])

def api_shield_firewall():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        fw_status = system_protection_service.get_firewall_status(force_refresh=force)

        return jsonify(fw_status.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/threats', methods=['GET'])

def api_shield_threats():

    from core.system_protection import system_protection_service, threat_monitoring_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        status = request.args.get('status')

        level = request.args.get('level')

        limit = int(request.args.get('limit', 50))



        assessments = threat_monitoring_service.get_threat_assessments(status=status, level=level, limit=limit)

        def_threats = system_protection_service.get_recent_threats(force_refresh=force)

        def_threats_dict = [t.to_dict() for t in def_threats]



        # Use assessments if filtered by status/level or if populated; preserve defender_threats fallback

        if status or level or (assessments and not force):

            primary = assessments

        else:

            primary = def_threats_dict



        return jsonify({

            "success": True,

            "threats": primary,

            "assessments": assessments,

            "defender_threats": def_threats_dict,

            "count": len(primary),

            "total": len(primary)

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/health', methods=['GET'])

def api_shield_health():

    from core.system_protection import system_protection_service

    try:

        force = request.args.get('refresh', '').lower() in ('true', '1')

        health = system_protection_service.get_security_health(force_refresh=force)

        return jsonify(health.to_dict()), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/refresh', methods=['POST'])

def api_shield_refresh():

    from core.system_protection import system_protection_service

    try:

        snapshot = system_protection_service.refresh_cache()

        data = snapshot.to_dict()

        data["success"] = snapshot.status in ("success", "partial")

        data["cached"] = snapshot.cache_hit

        data["timestamp"] = snapshot.checked_at

        data["health"] = data.get("health_evaluation") or {}

        data["threats"] = data.get("recent_threats") or []

        data["active_threat_count"] = len([t for t in data["threats"] if t.get("status") in ("Active", "Detected")])

        return jsonify({

            "success": True,

            "status": snapshot.status,

            "cached": snapshot.cache_hit,

            "data": data,

            **data

        }), 200

    except Exception as e:

        return jsonify({"success": False, "status": "error", "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 2: SECURITY MONITORING ENDPOINTS

# ---------------------------------------------------------



@shield_bp.route('/events', methods=['GET'])

def api_shield_events():

    from core.system_protection import shield_monitor_service

    try:

        event_type = request.args.get('type')

        severity = request.args.get('severity')

        since = request.args.get('since')

        limit = int(request.args.get('limit', 50))

        evts = shield_monitor_service.get_events(

            event_type=event_type,

            severity=severity,

            since=since,

            limit=limit

        )

        return jsonify({"success": True, "events": evts, "count": len(evts)}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/events/recent', methods=['GET'])

def api_shield_events_recent():

    from core.system_protection import shield_monitor_service

    try:

        limit = int(request.args.get('limit', 20))

        evts = shield_monitor_service.get_recent_events(limit=limit)

        return jsonify({"success": True, "events": evts, "count": len(evts)}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/processes', methods=['GET'])
def api_shield_processes():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        procs = shield_monitor_service.get_running_processes(limit=limit)
        return jsonify({"success": True, "processes": procs, "count": len(procs), "data": {"processes": procs, "count": len(procs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/startup', methods=['GET'])
def api_shield_startup():
    from core.system_protection import shield_monitor_service
    try:
        entries = shield_monitor_service.get_startup_entries()
        return jsonify({"success": True, "entries": entries, "count": len(entries), "data": {"entries": entries, "count": len(entries)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/devices', methods=['GET'])
def api_shield_devices():
    from core.system_protection import shield_monitor_service
    try:
        devs = shield_monitor_service.get_connected_devices()
        return jsonify({"success": True, "devices": devs, "count": len(devs), "data": {"devices": devs, "count": len(devs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/sessions', methods=['GET'])
def api_shield_sessions():
    from core.system_protection import shield_monitor_service
    try:
        sessions = shield_monitor_service.get_recent_sessions()
        return jsonify({"success": True, "sessions": sessions, "count": len(sessions), "data": {"sessions": sessions, "count": len(sessions)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/monitor/health', methods=['GET'])
def api_shield_monitor_health():
    from core.system_protection import shield_monitor_service
    try:
        health_data = shield_monitor_service.get_health()
        return jsonify({"success": True, "data": health_data, **health_data}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/tasks', methods=['GET'])
def api_shield_tasks():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        tasks = shield_monitor_service.get_scheduled_tasks(limit=limit)
        status_info = {}
        if hasattr(shield_monitor_service, "task_monitor") and shield_monitor_service.task_monitor:
            status_info = shield_monitor_service.task_monitor.get_status_info()
        return jsonify({
            "success": True,
            "tasks": tasks,
            "count": len(tasks),
            "status_info": status_info,
            "data": {"tasks": tasks, "count": len(tasks), "status_info": status_info}
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/services', methods=['GET'])
def api_shield_services():
    from core.system_protection import shield_monitor_service
    try:
        limit = int(request.args.get('limit', 100))
        services = shield_monitor_service.get_services(limit=limit)
        status_info = {}
        if hasattr(shield_monitor_service, "service_monitor") and shield_monitor_service.service_monitor:
            status_info = shield_monitor_service.service_monitor.get_status_info()
        return jsonify({
            "success": True,
            "services": services,
            "count": len(services),
            "status_info": status_info,
            "data": {"services": services, "count": len(services), "status_info": status_info}
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/devices/trusted', methods=['GET'])
def api_shield_trusted_devices():
    from core.system_protection import shield_monitor_service
    try:
        devs = shield_monitor_service.get_trusted_devices()
        return jsonify({"success": True, "trusted_devices": devs, "count": len(devs), "data": {"trusted_devices": devs, "count": len(devs)}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/devices/enroll', methods=['POST'])
def api_shield_enroll_device():
    from core.system_protection import shield_monitor_service
    try:
        data = request.get_json(silent=True) or {}
        device_id = data.get("device_id")
        if not device_id:
            return jsonify({"success": False, "error": "device_id is required"}), 400
        name = data.get("name", "Unknown USB Device")
        vendor_id = data.get("vendor_id")
        product_id = data.get("product_id")
        label = data.get("label")
        notes = data.get("notes")
        enrolled_by = request.current_user or "owner"

        ok, msg, dev_dict = shield_monitor_service.enroll_trusted_device(
            device_id=device_id,
            name=name,
            vendor_id=vendor_id,
            product_id=product_id,
            label=label,
            enrolled_by=enrolled_by,
            notes=notes
        )
        status_code = 200 if ok else 400
        return jsonify({"success": ok, "message": msg, "device": dev_dict}), status_code
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/devices/revoke', methods=['POST'])
def api_shield_revoke_device():
    from core.system_protection import shield_monitor_service
    try:
        data = request.get_json(silent=True) or {}
        device_id = data.get("device_id")
        if not device_id:
            return jsonify({"success": False, "error": "device_id is required"}), 400
        reason = data.get("reason", "Owner revocation")
        revoked_by = request.current_user or "owner"

        ok, msg = shield_monitor_service.revoke_trusted_device(
            device_id=device_id,
            revoked_by=revoked_by,
            reason=reason
        )
        status_code = 200 if ok else 400
        return jsonify({"success": ok, "message": msg, "device_id": device_id}), status_code
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 3: THREAT SCORING & ALERTS ENDPOINTS

# ---------------------------------------------------------



@shield_bp.route('/threats/active', methods=['GET'])

def api_shield_threats_active():

    from core.system_protection import threat_monitoring_service

    try:

        limit = int(request.args.get('limit', 50))

        active_threats = threat_monitoring_service.get_active_threats(limit=limit)

        return jsonify({

            "success": True,

            "threats": active_threats,

            "assessments": active_threats,

            "count": len(active_threats),

            "total": len(active_threats),

            "data": {

                "threats": active_threats,

                "assessments": active_threats,

                "count": len(active_threats)

            }

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/threats/<threat_id>', methods=['GET'])

def api_shield_threat_detail(threat_id):

    from core.system_protection import threat_monitoring_service

    try:

        threat = threat_monitoring_service.get_threat_by_id(threat_id)

        if not threat:

            return jsonify({"success": False, "error": f"Threat assessment '{threat_id}' not found"}), 404

        return jsonify({

            "success": True,

            "threat": threat,

            "assessment": threat,

            "data": threat

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/alerts', methods=['GET'])

def api_shield_alerts():

    from core.system_protection import threat_monitoring_service

    try:

        ack_str = request.args.get('acknowledged')

        ack_filter = None

        if ack_str is not None:

            ack_filter = ack_str.lower() in ('true', '1')

        limit = int(request.args.get('limit', 50))

        alerts = threat_monitoring_service.get_alerts(acknowledged=ack_filter, limit=limit)

        active_count = sum(1 for a in alerts if not a.get("acknowledged"))

        return jsonify({

            "success": True,

            "alerts": alerts,

            "count": len(alerts),

            "active_count": active_count,

            "data": {

                "alerts": alerts,

                "count": len(alerts),

                "active_count": active_count

            }

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/alerts/<alert_id>/ack', methods=['POST'])

def api_shield_alert_ack(alert_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.acknowledge_alert(alert_id)

        if not updated:

            return jsonify({"success": False, "message": "Alert not found or already acknowledged"}), 404

        return jsonify({"success": True, "alert_id": alert_id, "acknowledged": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/risk-summary', methods=['GET'])

def api_shield_risk_summary():

    from core.system_protection import threat_monitoring_service

    try:

        summary = threat_monitoring_service.get_risk_summary()

        return jsonify({"success": True, "data": summary, **summary}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/scoring/health', methods=['GET'])

def api_shield_scoring_health():

    from core.system_protection import threat_monitoring_service

    try:

        health = threat_monitoring_service.get_health_status()

        return jsonify({"success": True, "data": health, **health}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS SHIELD — PHASE 4: DEFENSIVE ACTIONS & POLICY APIS

# ---------------------------------------------------------



@shield_bp.route('/policies', methods=['GET'])

def api_shield_policies():

    from core.system_protection import threat_monitoring_service

    try:

        policies = threat_monitoring_service.get_policies()

        return jsonify({"success": True, "policies": policies, "count": len(policies), "data": {"policies": policies, "count": len(policies)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/policies/<policy_id>/enable', methods=['POST'])

def api_shield_policy_enable(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.set_policy_enabled(policy_id, True)

        if not updated:

            return jsonify({"success": False, "error": f"Policy '{policy_id}' not found"}), 404

        return jsonify({"success": True, "policy_id": policy_id, "enabled": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/policies/<policy_id>/disable', methods=['POST'])

def api_shield_policy_disable(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        updated = threat_monitoring_service.set_policy_enabled(policy_id, False)

        if not updated:

            return jsonify({"success": False, "error": f"Policy '{policy_id}' not found"}), 404

        return jsonify({"success": True, "policy_id": policy_id, "enabled": False}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/policies/<policy_id>/mode', methods=['POST'])

def api_shield_policy_set_mode(policy_id):

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        mode = data.get("mode") or request.form.get("mode")

        if not mode:

            return jsonify({"success": False, "error": "Mode parameter is required"}), 400

        updated = threat_monitoring_service.set_policy_mode(policy_id, mode)

        if not updated:

            return jsonify({"success": False, "error": f"Invalid mode or policy '{policy_id}' not found"}), 400

        return jsonify({"success": True, "policy_id": policy_id, "mode": mode}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions', methods=['GET'])

def api_shield_actions():

    from core.system_protection import threat_monitoring_service

    try:

        status = request.args.get('status')

        limit = int(request.args.get('limit', 50))

        actions = threat_monitoring_service.get_actions(status=status, limit=limit)

        return jsonify({"success": True, "actions": actions, "count": len(actions), "data": {"actions": actions, "count": len(actions)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/pending', methods=['GET'])

def api_shield_actions_pending():

    from core.system_protection import threat_monitoring_service

    try:

        pending = threat_monitoring_service.get_pending_actions()

        return jsonify({"success": True, "actions": pending, "count": len(pending), "data": {"actions": pending, "count": len(pending)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/<action_id>', methods=['GET'])

def api_shield_action_detail(action_id):

    from core.system_protection import threat_monitoring_service

    try:

        action = threat_monitoring_service.get_action_by_id(action_id)

        if not action:

            return jsonify({"success": False, "error": f"Action '{action_id}' not found"}), 404

        return jsonify({"success": True, "action": action, "data": action}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/<action_id>/challenge', methods=['POST'])
def api_shield_action_challenge(action_id):
    """Issues a cryptographically secure single-use approval challenge for an action."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash")) if session else None
        owner_username = session.get("username") if session else None
        if not session or not owner_username or not session_id:
            return jsonify({"success": False, "error": "Authentication required."}), 401

        ok, raw_token, chal_dict, msg = threat_monitoring_service.request_approval_challenge(
            action_id=action_id,
            session_id=session_id,
            owner_username=owner_username
        )
        if not ok or not chal_dict:
            return jsonify({"success": False, "error": msg}), 400

        return jsonify({
            "success": True,
            "action_id": action_id,
            "challenge_id": chal_dict.get("challenge_id"),
            "challenge_token": raw_token,
            "expires_at_utc": chal_dict.get("expires_at_utc"),
            "expires_in_sec": 300,
            "message": msg
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/actions/<action_id>/approve', methods=['POST'])
def api_shield_action_approve(action_id):
    """Approves a defensive action with mandatory cryptographic challenge token verification and TOCTOU revalidation."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash")) if session else None
        owner_username = session.get("username") if session else None
        if not session or not owner_username or not session_id:
            return jsonify({"success": False, "error": "Authentication required."}), 401

        data = request.get_json(silent=True) or {}
        challenge_token = data.get("challenge_token") or request.headers.get("X-Shield-Challenge-Token")

        if not challenge_token:
            return jsonify({
                "success": False,
                "error": "CHALLENGE_REQUIRED: Cryptographic approval challenge token is required."
            }), 400

        ok, req_dict, msg = threat_monitoring_service.approve_action(
            action_id=action_id,
            challenge_token=challenge_token,
            session_id=session_id,
            owner_username=owner_username
        )
        if not ok:
            return jsonify({"success": False, "error": msg, "action": req_dict}), 400

        return jsonify({"success": True, "message": msg, "action": req_dict}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@shield_bp.route('/actions/<action_id>/reject', methods=['POST'])
@shield_bp.route('/actions/<action_id>/deny', methods=['POST'])
def api_shield_action_reject(action_id):
    """Denies a defensive action and burns all pending challenges."""
    from core.system_protection import threat_monitoring_service
    try:
        session, _ = get_request_session()
        session_id = (session.get("session_id") or session.get("session_hash")) if session else None
        owner_username = session.get("username") if session else None
        if not session or not owner_username or not session_id:
            return jsonify({"success": False, "error": "Authentication required."}), 401

        data = request.get_json(silent=True) or {}
        reason = data.get("reason") or "Owner dismissed action"

        ok, req_dict, msg = threat_monitoring_service.reject_action(
            action_id=action_id,
            reason=reason,
            session_id=session_id,
            actor=owner_username
        )
        if not ok:
            return jsonify({"success": False, "error": msg, "action": req_dict}), 400

        return jsonify({"success": True, "message": msg, "action": req_dict}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/request-quick-scan', methods=['POST'])

def api_shield_actions_request_quick_scan():

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        requester = data.get("requester") or "user"

        ok, action_dict = threat_monitoring_service.request_manual_quick_scan(requester=requester)

        return jsonify({"success": ok, "action": action_dict}), 200 if ok else 500

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/audit', methods=['GET'])

def api_shield_actions_audit():

    from core.system_protection import threat_monitoring_service

    try:

        limit = int(request.args.get('limit', 100))

        history = threat_monitoring_service.get_audit_history(limit=limit)

        return jsonify({"success": True, "audit": history, "count": len(history), "data": {"audit": history, "count": len(history)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/trust/items', methods=['GET'])

def api_shield_trust_items():

    from core.system_protection import threat_monitoring_service

    try:

        items = threat_monitoring_service.get_trusted_items()

        return jsonify({"success": True, "trusted_items": items, "count": len(items), "data": {"trusted_items": items, "count": len(items)}}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/trust/suppress', methods=['POST'])

def api_shield_trust_suppress():

    from core.system_protection import threat_monitoring_service

    try:

        data = request.get_json(silent=True) or {}

        ident = data.get("identifier")

        item_type = data.get("item_type", "file_hash")

        scope = data.get("scope", "UNTIL_FILE_CHANGES")

        label = data.get("label", "User Suppressed Item")

        metadata = data.get("metadata", {})

        if not ident:

            return jsonify({"success": False, "error": "Identifier is required"}), 400

        saved = threat_monitoring_service.add_trusted_item(

            identifier=ident,

            item_type=item_type,

            scope=scope,

            label=label,

            metadata=metadata

        )

        return jsonify({"success": saved, "identifier": ident, "suppressed": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/trust/items/<item_id>/delete', methods=['POST', 'DELETE'])

def api_shield_trust_remove(item_id):

    from core.system_protection import threat_monitoring_service

    try:

        removed = threat_monitoring_service.remove_trusted_item(item_id)

        if not removed:

            return jsonify({"success": False, "error": f"Trusted item '{item_id}' not found"}), 404

        return jsonify({"success": True, "item_id": item_id, "removed": True}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/actions/audit/integrity', methods=['GET'])

def api_shield_actions_audit_integrity():

    """Read-only cryptographic audit chain verification endpoint (Requirement 12)."""

    from core.system_protection import threat_monitoring_service

    try:

        status = threat_monitoring_service.verify_audit_chain()

        return jsonify({

            "success": True,

            "valid": status.get("valid", False),

            "entries_checked": status.get("entries_checked", 0),

            "first_invalid_entry": status.get("first_invalid_entry"),

            "data": status

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/mode', methods=['GET', 'POST'])

def api_shield_mode():

    from core.system_protection import threat_monitoring_service

    try:

        if request.method == 'POST':

            data = request.get_json(silent=True) or {}

            mode = data.get("mode") or request.form.get("mode")

            if mode not in ("dry_run", "live"):

                return jsonify({"success": False, "error": "Mode must be 'dry_run' or 'live'"}), 400

            confirm = bool(data.get("confirm_live_protection", False))

            ok, msg = threat_monitoring_service.set_action_mode(mode, confirm_live_protection=confirm)

            if not ok:

                return jsonify({"success": False, "error": msg}), 400

        current_mode = threat_monitoring_service.get_action_mode()

        return jsonify({"success": True, "mode": current_mode, "dry_run": current_mode == "dry_run"}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# SHIELD PHASE 5: JARVIS-STYLE SECURITY INTELLIGENCE APIS

# ---------------------------------------------------------



@shield_bp.route('/intelligence/ask', methods=['POST'])

def api_shield_intelligence_ask():

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        data = request.get_json(silent=True) or {}

        question = data.get("question") or data.get("message") or ""

        question = str(question).strip()

        if not question:

            return jsonify({"success": False, "error": "Question parameter is required"}), 400



        # Enforce question length clamping (<= 2000 chars, Section 81)

        clamped_question = question[:2000]

        context = data.get("context")

        detail = data.get("detail") or "standard"

        session_id = data.get("session_id") or "default"

        use_llm = data.get("use_llm", True)



        explanation = shield_intelligence_service.ask(

            question=clamped_question,

            context=context,

            detail=detail,

            session_id=session_id,

            use_llm=use_llm

        )

        res = explanation.to_dict()
        res["success"] = True
        res["data"] = explanation.to_dict()
        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/intelligence/briefing', methods=['GET'])

def api_shield_intelligence_briefing():

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        window_param = request.args.get("window", "60")

        try:

            window_mins = int(window_param)

        except ValueError:

            window_mins = 60

        detail = request.args.get("detail", "standard")



        briefing = shield_intelligence_service.get_briefing(window_minutes=window_mins, detail=detail)

        res = briefing.to_dict()

        res["success"] = True

        return jsonify(res), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/intelligence/context/<assessment_id>', methods=['GET'])

def api_shield_intelligence_context(assessment_id: str):

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        if not assessment_id or not assessment_id.strip():

            return jsonify({"success": False, "error": "Assessment ID required"}), 400

        ctx_data = shield_intelligence_service.get_assessment_context(assessment_id.strip())

        ctx_data["success"] = True

        return jsonify(ctx_data), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@shield_bp.route('/intelligence/evidence/<evidence_id>', methods=['GET'])

def api_shield_intelligence_evidence(evidence_id: str):

    from core.system_protection.intelligence import shield_intelligence_service

    try:

        if not evidence_id or not evidence_id.strip():

            return jsonify({"success": False, "error": "Evidence ID required"}), 400

        item = shield_intelligence_service.get_evidence_item(evidence_id.strip())

        if not item:

            return jsonify({"success": False, "error": f"Evidence '{evidence_id}' not found"}), 404

        return jsonify({"success": True, "evidence": item}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500



