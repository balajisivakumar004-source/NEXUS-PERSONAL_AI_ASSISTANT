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
    def create_baseline(cls, full_diagnostic_report: Dict[str, Any], label: str = "Known Good Baseline") -> Dict[str, Any]:
        """
        Extracts a clean, safe diagnostic baseline from a passing full diagnostic run.
        """
        os.makedirs(os.path.dirname(cls.BASELINE_FILE), exist_ok=True)
        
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

        with open(cls.BASELINE_FILE, "w", encoding="utf-8") as f:
            json.dump(baseline_payload, f, indent=2)

        return baseline_payload

    @classmethod
    def get_baseline(cls) -> Optional[Dict[str, Any]]:
        """Loads existing baseline if present."""
        if os.path.exists(cls.BASELINE_FILE):
            try:
                with open(cls.BASELINE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return None
        return None

    @classmethod
    def delete_baseline(cls) -> bool:
        """Removes existing baseline."""
        if os.path.exists(cls.BASELINE_FILE):
            try:
                os.remove(cls.BASELINE_FILE)
                return True
            except Exception:
                return False
        return False

    @classmethod
    def record_incident(cls, incident: Dict[str, Any]):
        """Persists incident report history (sanitized)."""
        try:
            os.makedirs(os.path.dirname(cls.INCIDENTS_FILE), exist_ok=True)
            incidents = []
            if os.path.exists(cls.INCIDENTS_FILE):
                try:
                    with open(cls.INCIDENTS_FILE, "r", encoding="utf-8") as f:
                        incidents = json.load(f)
                except Exception:
                    incidents = []
            
            incidents.append(incident)
            if len(incidents) > 20:
                incidents = incidents[-20:]

            with open(cls.INCIDENTS_FILE, "w", encoding="utf-8") as f:
                json.dump(incidents, f, indent=2)
        except Exception:
            pass

    @classmethod
    def get_incidents(cls) -> List[Dict[str, Any]]:
        """Returns list of recorded incidents."""
        if os.path.exists(cls.INCIDENTS_FILE):
            try:
                with open(cls.INCIDENTS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return []
        return []


baseline_manager = BaselineManager()
