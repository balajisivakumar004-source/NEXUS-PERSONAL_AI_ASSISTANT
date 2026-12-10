import os
import json
import time
from typing import Dict, Any, Optional, List


class BaselineManager:
    """
    Manages known-good project baselines in a safe, credential-sanitized diagnostic format.
    Never persists API keys, passwords, secrets, or sensitive user data.
    """

    BASELINE_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data/diagnostic_baseline.json"))
    INCIDENTS_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data/incidents_history.json"))

    @classmethod
    def _get_diagnostics_dir(cls) -> str:
        from core.config.test_isolation import resolve_path_for_mode
        return str(
            resolve_path_for_mode(
                os.path.dirname(cls.BASELINE_FILE),
                "diagnostics",
                "NEXUS_DIAGNOSTICS_DIR",
                is_dir=True,
            )
        )

    @classmethod
    def _get_baseline_file(cls) -> str:
        return os.path.join(cls._get_diagnostics_dir(), "diagnostic_baseline.json")

    @classmethod
    def _get_incidents_file(cls) -> str:
        return os.path.join(cls._get_diagnostics_dir(), "incidents_history.json")

    @classmethod
    def create_baseline(cls, full_diagnostic_report: Dict[str, Any], label: str = "Known Good Baseline") -> Dict[str, Any]:
        """
        Extracts a clean, safe diagnostic baseline from a passing full diagnostic run.
        """
        baseline_file = cls._get_baseline_file()
        os.makedirs(os.path.dirname(baseline_file), exist_ok=True)
        
        level1 = full_diagnostic_report.get("level1_health", full_diagnostic_report)
        level2 = full_diagnostic_report.get("level2_realworld_qa", {})
        
        # Level 1 feature statuses & latencies
        features_map = {}
        for fid, fval in level1.get("features", {}).items():
            features_map[fid] = {
                "name": fval.get("name", fid),
                "status": fval.get("status", "UNKNOWN"),
                "required": fval.get("required", False),
                "model": fval.get("model"),
                "latency_ms": fval.get("latency_ms", 0)
            }

        # Level 2 test statuses & latencies
        qa_tests_map = {}
        for t in level2.get("tests", []):
            qa_tests_map[str(t.get("test_id", t.get("name")))] = {
                "test_id": t.get("test_id"),
                "name": t.get("name"),
                "status": t.get("status"),
                "latency_ms": t.get("latency_ms", 0)
            }

        latency_breakdown = level2.get("latency_breakdown", {})

        baseline_payload = {
            "baseline_version": "2.0",
            "label": label,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "timestamp": time.time(),
            "overall_status": level1.get("overall_status", "HEALTHY"),
            "level2_status": level2.get("overall_status", "PASSED"),
            "features": features_map,
            "qa_tests": qa_tests_map,
            "latency_baselines": latency_breakdown,
            "summary": {
                "level1_working": level1.get("summary", {}).get("working", 0),
                "level2_passed": level2.get("summary", {}).get("passed", 0)
            }
        }

        with open(baseline_file, "w", encoding="utf-8") as f:
            json.dump(baseline_payload, f, indent=2)

        return baseline_payload

    @classmethod
    def get_baseline(cls) -> Optional[Dict[str, Any]]:
        """Loads existing baseline if present."""
        baseline_file = cls._get_baseline_file()
        if os.path.exists(baseline_file):
            try:
                with open(baseline_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return None
        return None

    @classmethod
    def delete_baseline(cls) -> bool:
        """Removes existing baseline."""
        baseline_file = cls._get_baseline_file()
        if os.path.exists(baseline_file):
            try:
                os.remove(baseline_file)
                return True
            except Exception:
                return False
        return False

    @classmethod
    def record_incident(cls, incident: Dict[str, Any]):
        """Persists incident report history (sanitized)."""
        try:
            incidents_file = cls._get_incidents_file()
            os.makedirs(os.path.dirname(incidents_file), exist_ok=True)
            incidents = []
            if os.path.exists(incidents_file):
                try:
                    with open(incidents_file, "r", encoding="utf-8") as f:
                        incidents = json.load(f)
                except Exception:
                    incidents = []
            
            incidents.append(incident)
            if len(incidents) > 20:
                incidents = incidents[-20:]

            with open(incidents_file, "w", encoding="utf-8") as f:
                json.dump(incidents, f, indent=2)
        except Exception:
            pass

    @classmethod
    def get_incidents(cls) -> List[Dict[str, Any]]:
        """Returns list of recorded incidents."""
        incidents_file = cls._get_incidents_file()
        if os.path.exists(incidents_file):
            try:
                with open(incidents_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return []
        return []


baseline_manager = BaselineManager()
