"""
Diagnostics and Health Blueprint (Phase 2, Step 2.5C).
Encapsulates system QA, regression engines, baseline managers, routing diagnostics,
and provider health endpoints (21 URL rules across 21 handlers).
Extracted verbatim from server/server.py preserving duplicate registration order.
"""

from flask import Blueprint, request, jsonify

diagnostics_bp = Blueprint('diagnostics', __name__)

__all__ = [
    'diagnostics_bp',
    'get_provider_health',
    'get_routing_diagnostics',
    'run_system_check_endpoint',
    'run_quick_check_endpoint',
    'run_full_health_endpoint',
    'run_performance_report_endpoint',
    'diagnostics_system_check',
    'diagnostics_realworld_qa',
    'diagnostics_full_check',
    'diagnostics_create_baseline',
    'diagnostics_get_baseline',
    'diagnostics_regression_compare',
    'diagnostics_regression_quick',
    'diagnostics_regression_full',
    'diagnostics_regression',
    'diagnostics_release_gate',
    'diagnostics_continuous_monitor',
    'diagnostics_quick_check',
    'diagnostics_incidents',
    'diagnostics_history',
    'diagnostics_explain_failure',
]


@diagnostics_bp.route(

    '/api/health/providers',

    methods=['GET']

)

def get_provider_health():

    from core.providers import provider_manager

    return jsonify(provider_manager.get_all_health())





@diagnostics_bp.route(

    '/api/diagnostics/routing',

    methods=['GET']

)

def get_routing_diagnostics():

    from core.routing import model_router

    return jsonify(model_router.get_diagnostics())





@diagnostics_bp.route(

    '/api/diagnostics/system-check',

    methods=['GET']

)

def run_system_check_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_system_check())





@diagnostics_bp.route(

    '/api/diagnostics/quick-check',

    methods=['GET']

)

def run_quick_check_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_check())





@diagnostics_bp.route(

    '/api/diagnostics/health/full',

    methods=['GET']

)

def run_full_health_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_health_check())





@diagnostics_bp.route(

    '/api/diagnostics/performance',

    methods=['GET']

)

def run_performance_report_endpoint():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_performance_benchmark())


@diagnostics_bp.route('/api/diagnostics/system-check', methods=['GET'])

def diagnostics_system_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_health_check())



@diagnostics_bp.route('/api/diagnostics/realworld-qa', methods=['GET'])

def diagnostics_realworld_qa():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_realworld_qa())



@diagnostics_bp.route('/api/diagnostics/full-check', methods=['GET'])

def diagnostics_full_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_complete_diagnostics())



@diagnostics_bp.route('/api/diagnostics/baseline/create', methods=['POST', 'GET'])

def diagnostics_create_baseline():

    from core.diagnostics import qa_agent

    data = request.get_json(silent=True) or {}

    label = data.get("label", "Known Good Baseline")

    return jsonify(qa_agent.create_baseline(label=label))



@diagnostics_bp.route('/api/diagnostics/baseline', methods=['GET'])

def diagnostics_get_baseline():

    from core.diagnostics import qa_agent

    baseline = qa_agent.get_baseline()

    if not baseline:

        return jsonify({"success": False, "message": "No baseline exists yet"}), 404

    return jsonify(baseline)



@diagnostics_bp.route('/api/diagnostics/regression/compare', methods=['GET'])

def diagnostics_regression_compare():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.compare_with_baseline())



@diagnostics_bp.route('/api/diagnostics/regression/quick', methods=['GET'])

def diagnostics_regression_quick():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_check())



@diagnostics_bp.route('/api/diagnostics/regression/full', methods=['GET'])

def diagnostics_regression_full():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_regression())



@diagnostics_bp.route('/api/diagnostics/regression', methods=['GET'])

def diagnostics_regression():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_full_regression())



@diagnostics_bp.route('/api/diagnostics/release-gate', methods=['GET'])

def diagnostics_release_gate():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_release_check())



@diagnostics_bp.route('/api/diagnostics/continuous-monitor', methods=['GET'])

def diagnostics_continuous_monitor():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_continuous_monitoring())



@diagnostics_bp.route('/api/diagnostics/quick-check', methods=['GET'])

def diagnostics_quick_check():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.run_quick_startup_check())



@diagnostics_bp.route('/api/diagnostics/incidents', methods=['GET'])

def diagnostics_incidents():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.get_incidents())



@diagnostics_bp.route('/api/diagnostics/history', methods=['GET'])

def diagnostics_history():

    from core.diagnostics import qa_agent

    return jsonify(qa_agent.get_history())



@diagnostics_bp.route('/api/diagnostics/explain-failure', methods=['GET'])

def diagnostics_explain_failure():

    from core.diagnostics import qa_agent

    return jsonify({"explanation": qa_agent.explain_latest_failure()})
