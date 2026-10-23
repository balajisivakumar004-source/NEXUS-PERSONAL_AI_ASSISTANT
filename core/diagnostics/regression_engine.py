import time
import json
import os
from typing import Dict, Any, List, Optional

from core.diagnostics.baseline_manager import BaselineManager
from core.diagnostics.change_detector import ChangeDetector
from core.diagnostics.feature_registry import FeatureRegistry
from core.diagnostics.api_checker import APIChecker
from core.diagnostics.functional_runner import FunctionalTestRunner
from core.diagnostics.realworld_qa import RealWorldQARunner


class RegressionEngine:
    """
    AUTONOMOUS REGRESSION TESTING & COMPARISON ENGINE
    - Compares current execution against known-good baseline
    - Identifies regressions across features, pipeline stages, models, and latencies
    - Generates structured Incident Reports
    - Evaluates Release Gate readiness
    """

    LATENCY_REGRESSION_THRESHOLD_MS = 1500  # Latency increase threshold to flag performance regression

    @classmethod
    def compare_with_baseline(cls, current_level1: Dict[str, Any], current_level2: Dict[str, Any]) -> Dict[str, Any]:
        """
        Deterministically compares current run results against the last known-good baseline.
        """
        baseline = BaselineManager.get_baseline()
        if not baseline:
            return {
                "has_baseline": False,
                "regression_detected": False,
                "message": "No baseline exists yet. Run 'Create baseline' to establish the known-good state.",
                "regressions": []
            }

        regressions = []
        model_changes = []
        latency_regressions = []
        recovered = []

        base_features = baseline.get("features", {})
        curr_features = current_level1.get("features", {})

        # 1. Compare Level 1 Features
        for fid, b_data in base_features.items():
            b_status = b_data.get("status")
            c_data = curr_features.get(fid, {})
            c_status = c_data.get("status", "NOT_TESTED")
            is_req = b_data.get("required", False)

            # Check model changes
            b_model = b_data.get("model")
            c_model = c_data.get("model")
            if b_model and c_model and b_model != c_model:
                model_changes.append({
                    "feature_id": fid,
                    "name": b_data.get("name", fid),
                    "previous_model": b_model,
                    "current_model": c_model
                })

            # Check status regressions (previously WORKING now FAILED/DEGRADED)
            if b_status == "WORKING" and c_status in ["FAILED", "DEGRADED"]:
                regressions.append({
                    "type": "FEATURE_REGRESSION",
                    "feature_id": fid,
                    "name": b_data.get("name", fid),
                    "required": is_req,
                    "previous_status": b_status,
                    "current_status": c_status,
                    "details": c_data.get("details", "")
                })
            elif b_status in ["FAILED", "DEGRADED"] and c_status == "WORKING":
                recovered.append({
                    "feature_id": fid,
                    "name": b_data.get("name", fid),
                    "previous_status": b_status,
                    "current_status": c_status
                })

        # 2. Compare Level 2 Real-World Scenarios
        base_qa = baseline.get("qa_tests", {})
        curr_qa_list = current_level2.get("tests", [])
        curr_qa = {str(t.get("test_id", t.get("name"))): t for t in curr_qa_list}

        for qid, b_t in base_qa.items():
            b_status = b_t.get("status")
            c_t = curr_qa.get(qid, {})
            c_status = c_t.get("status", "NOT_TESTED")

            if b_status == "PASSED" and c_status == "FAILED":
                regressions.append({
                    "type": "REALWORLD_QA_REGRESSION",
                    "test_id": b_t.get("test_id"),
                    "name": b_t.get("name"),
                    "previous_status": b_status,
                    "current_status": c_status,
                    "details": c_t.get("details", "")
                })

        # 3. Check Latency / Performance Regressions
        base_lat = baseline.get("latency_baselines", {})
        curr_lat = current_level2.get("latency_breakdown", {})
        for metric, b_ms in base_lat.items():
            if isinstance(b_ms, (int, float)) and b_ms > 0:
                c_ms = curr_lat.get(metric)
                if isinstance(c_ms, (int, float)) and (c_ms - b_ms) > cls.LATENCY_REGRESSION_THRESHOLD_MS:
                    latency_regressions.append({
                        "metric": metric,
                        "baseline_ms": b_ms,
                        "current_ms": c_ms,
                        "diff_ms": round(c_ms - b_ms, 2)
                    })

        # 4. Check for changes in codebase via ChangeDetector
        changes = ChangeDetector.map_changed_files_to_features(ChangeDetector.get_changed_files())

        regression_found = len(regressions) > 0
        incident_report = None

        if regression_found:
            incident_report = cls.generate_incident_report(
                regressions=regressions,
                changed_info=changes,
                model_changes=model_changes,
                latency_regressions=latency_regressions,
                baseline_created=baseline.get("created_at")
            )
            BaselineManager.record_incident(incident_report)

        return {
            "has_baseline": True,
            "baseline_created_at": baseline.get("created_at"),
            "baseline_label": baseline.get("label"),
            "regression_detected": regression_found,
            "regressions_count": len(regressions),
            "regressions": regressions,
            "model_changes": model_changes,
            "latency_regressions": latency_regressions,
            "recovered_features": recovered,
            "changed_files_info": changes,
            "incident_report": incident_report
        }

    @classmethod
    def generate_incident_report(
        cls,
        regressions: List[Dict[str, Any]],
        changed_info: Dict[str, Any],
        model_changes: List[Dict[str, Any]],
        latency_regressions: List[Dict[str, Any]],
        baseline_created: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generates a structured Incident Report without fabricating root causes.
        Uses objective observations, potentially changed files, and recommended actions.
        """
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        first_reg = regressions[0] if regressions else {}
        feature_name = first_reg.get("name", "Unknown Feature")
        
        changed_files = changed_info.get("changed_files", [])
        potentially_affected = changed_info.get("potentially_affected_features", [])

        # Recommendations based on broken feature type
        recommendations = []
        if any("current" in r.get("name", "").lower() or "tavily" in r.get("name", "").lower() for r in regressions):
            recommendations.append("Inspect Tavily API availability and evidence-to-LLM grounding synthesis context.")
        if any("memory" in r.get("name", "").lower() for r in regressions):
            recommendations.append("Inspect core/memory/memory_manager.py and session context retrieval.")
        if any("model_router" in r.get("name", "").lower() or "fallback" in r.get("name", "").lower() for r in regressions):
            recommendations.append("Verify model router fallback chain and provider error handling.")
        if not recommendations:
            recommendations.append("Inspect recently modified files and verify service configurations.")

        incident_payload = {
            "title": "NEXUS INCIDENT REPORT",
            "timestamp": now_str,
            "baseline_established": baseline_created,
            "feature": feature_name,
            "regressions": regressions,
            "previous_status": first_reg.get("previous_status", "PASS"),
            "current_status": first_reg.get("current_status", "FAIL"),
            "observed_behavior": first_reg.get("details", "Feature failed functional verification."),
            "potentially_changed_files": changed_files,
            "potentially_affected_features": potentially_affected,
            "model_changes": model_changes,
            "latency_regressions": latency_regressions,
            "recommended_actions": recommendations
        }

        # Format human-readable incident text
        lines = [
            "==========================================",
            "          NEXUS INCIDENT REPORT           ",
            "==========================================",
            f"REGRESSION DETECTED: {len(regressions)} failure(s)",
            f"First Detected     : {now_str}",
            f"Baseline Reference : {baseline_created or 'Active Baseline'}",
            "",
            "REGRESSED FEATURES",
            "------------------------------------------"
        ]

        for r in regressions:
            lines.append(f"✗ {r.get('name')} (Previous: {r.get('previous_status')} -> Current: {r.get('current_status')})")
            if r.get("details"):
                lines.append(f"   └─ Observed: {r.get('details')}")

        if changed_files:
            lines.extend([
                "",
                "POTENTIALLY CHANGED FILES (GIT)",
                "------------------------------------------"
            ])
            for f in changed_files[:6]:
                lines.append(f"• {f}")

        if model_changes:
            lines.extend([
                "",
                "MODEL CONFIGURATION CHANGES",
                "------------------------------------------"
            ])
            for mc in model_changes:
                lines.append(f"• {mc['name']}: {mc['previous_model']} -> {mc['current_model']}")

        if latency_regressions:
            lines.extend([
                "",
                "LATENCY PERFORMANCE REGRESSIONS",
                "------------------------------------------"
            ])
            for lr in latency_regressions:
                lines.append(f"• {lr['metric']}: {lr['baseline_ms']}ms -> {lr['current_ms']}ms (+{lr['diff_ms']}ms)")

        lines.extend([
            "",
            "RECOMMENDED ACTIONS",
            "------------------------------------------"
        ])
        for act in recommendations:
            lines.append(f"• {act}")

        lines.append("==========================================")
        incident_payload["formatted_report"] = "\n".join(lines)
        return incident_payload

    @classmethod
    def run_quick_check(cls) -> Dict[str, Any]:
        """
        NEXUS QUICK CHECK: Fast mode (<2.0s target) testing configuration, required providers, database, backend, and router.
        """
        import concurrent.futures
        start_t = time.perf_counter()
        results = {}

        quick_check_map = {
            "gemini": lambda: APIChecker.check_gemini(quick=True),
            "tavily": lambda: APIChecker.check_tavily(quick=True),
            "database": APIChecker.check_database,
            "backend_server": APIChecker.check_backend_server,
            "model_router": FunctionalTestRunner.test_model_router_pipeline,
            "source_verification": FunctionalTestRunner.test_source_verification_pipeline
        }

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            future_to_fid = {executor.submit(fn): fid for fid, fn in quick_check_map.items()}
            for future in concurrent.futures.as_completed(future_to_fid):
                fid = future_to_fid[future]
                try:
                    results[fid] = future.result()
                except Exception as ex:
                    results[fid] = {
                        "id": fid,
                        "name": fid,
                        "status": "FAILED",
                        "details": str(ex)[:100]
                    }

        passed = all(r.get("status") == "WORKING" for r in results.values())
        elapsed_sec = round(time.perf_counter() - start_t, 2)

        payload = {
            "suite_name": "NEXUS QUICK CHECK",
            "mode": "QUICK_CHECK",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_sec": elapsed_sec,
            "overall_status": "HEALTHY" if passed else "WARNING",
            "features_tested": len(results),
            "passed": sum(1 for r in results.values() if r.get("status") == "WORKING"),
            "failed": sum(1 for r in results.values() if r.get("status") == "FAILED"),
            "results": results
        }

        lines = [
            "==========================================",
            "           NEXUS QUICK CHECK              ",
            "==========================================",
            f"Overall Status : {'✓ HEALTHY' if passed else '⚠ WARNING'}",
            f"Timestamp      : {payload['timestamp']}",
            f"Elapsed Time   : {elapsed_sec}s",
            "",
            "CRITICAL SERVICES",
            "------------------------------------------"
        ]
        for fid, r in results.items():
            icon = "✓" if r.get("status") == "WORKING" else "✗"
            lines.append(f"{icon} {r.get('name', fid):<25} : {r.get('status')} ({r.get('latency_ms', 0)}ms)")
        lines.append("==========================================")
        payload["formatted_report"] = "\n".join(lines)
        return payload

    @classmethod
    def run_full_regression(cls) -> Dict[str, Any]:
        """
        NEXUS FULL REGRESSION: Complete verification before releases or major changes.
        Runs Level 1 System Health + Level 2 Real-World QA + Baseline Comparison.
        """
        from core.diagnostics.ai_qa_agent import AIQualityAssuranceAgent

        start_t = time.time()
        level1 = AIQualityAssuranceAgent.run_health_check()
        level2 = RealWorldQARunner.run_all_realworld_qa()
        comparison = cls.compare_with_baseline(level1, level2)
        elapsed_sec = round(time.time() - start_t, 2)

        regressions_found = comparison.get("regression_detected", False)
        all_passed = (level1.get("overall_status") == "HEALTHY") and (level2.get("overall_status") == "PASSED") and not regressions_found

        payload = {
            "suite_name": "NEXUS FULL REGRESSION",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_sec": elapsed_sec,
            "status": "PASSED" if all_passed else ("REGRESSION_DETECTED" if regressions_found else "FAILED"),
            "level1_health": level1,
            "level2_realworld_qa": level2,
            "comparison": comparison
        }

        lines = [
            "==========================================",
            "        NEXUS FULL REGRESSION REPORT      ",
            "==========================================",
            f"Overall Status   : {'✓ ALL TESTS PASSED' if all_passed else ('✗ REGRESSION DETECTED' if regressions_found else '✗ FAILED')}",
            f"Timestamp        : {payload['timestamp']}",
            f"Execution Time   : {elapsed_sec}s",
            "",
            f"Level 1 Health   : {level1.get('overall_status')}",
            f"Level 2 QA Status: {level2.get('overall_status')} ({level2.get('summary', {}).get('passed')}/{level2.get('summary', {}).get('total')} passed)",
            f"Baseline Status  : {'✓ No Regressions' if not regressions_found else f'✗ {comparison.get("regressions_count")} Regression(s) Detected'}",
            "=========================================="
        ]

        if regressions_found and comparison.get("incident_report"):
            lines.append("")
            lines.append(comparison["incident_report"].get("formatted_report", ""))

        payload["formatted_report"] = "\n".join(lines)
        return payload

    @classmethod
    def run_release_check(cls) -> Dict[str, Any]:
        """
        NEXUS RELEASE GATE
        Evaluates release readiness based strictly on required core features.
        - RELEASE ALLOWED: All required features working.
        - RELEASE ALLOWED WITH WARNINGS: Required working, optional unconfigured or minor warnings.
        - RELEASE BLOCKED: Any required feature broken.
        """
        quick = cls.run_quick_check()
        level2 = RealWorldQARunner.run_all_realworld_qa()
        
        required_features = FeatureRegistry.get_required_features()
        req_ids = {f["id"] for f in required_features}

        # Check required failures
        req_failures = []
        for fid, r in quick.get("results", {}).items():
            if fid in req_ids and r.get("status") == "FAILED":
                req_failures.append(r.get("name", fid))

        l2_failures = [t.get("name") for t in level2.get("tests", []) if t.get("status") == "FAILED"]

        if req_failures or l2_failures:
            gate_verdict = "RELEASE BLOCKED"
            summary_msg = f"Release is BLOCKED due to failures in: {', '.join(req_failures + l2_failures)}"
        elif quick.get("overall_status") == "HEALTHY" and level2.get("summary", {}).get("warnings", 0) == 0:
            gate_verdict = "RELEASE ALLOWED"
            summary_msg = "All required core services and real-world QA scenarios passed. System is ready for release."
        else:
            gate_verdict = "RELEASE ALLOWED WITH WARNINGS"
            summary_msg = "Core required services passed. Optional integrations or minor warnings exist."

        payload = {
            "suite_name": "NEXUS RELEASE CHECK",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gate_verdict": gate_verdict,
            "release_decision": gate_verdict,
            "release_allowed": gate_verdict in ["RELEASE ALLOWED", "RELEASE ALLOWED WITH WARNINGS"],
            "summary_message": summary_msg,
            "quick_check": quick,
            "level2_qa": level2
        }

        lines = [
            "==========================================",
            "          NEXUS RELEASE GATE              ",
            "==========================================",
            f"Verdict         : {gate_verdict}",
            f"Timestamp       : {payload['timestamp']}",
            f"Release Allowed : {payload['release_allowed']}",
            "",
            f"Summary: {summary_msg}",
            "=========================================="
        ]
        payload["formatted_report"] = "\n".join(lines)
        return payload


regression_engine = RegressionEngine()
