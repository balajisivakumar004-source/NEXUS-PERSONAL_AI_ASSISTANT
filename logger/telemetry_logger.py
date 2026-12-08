import os
import threading
from typing import Optional
from core.config.test_isolation import is_test_mode, resolve_path_for_mode

LOG_FILE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), '../logs/task_execution.log'))

class TelemetryLogger:
    def __init__(self):
        self._path_lock = threading.Lock()
        self.log_file_path: Optional[str] = None
        self._frozen: bool = False
        self._frozen_in_test_mode: Optional[bool] = None
        self._frozen_test_root: Optional[str] = None
        self._frozen_override: Optional[str] = None

    def _ensure_paths_configured(self):
        in_test = is_test_mode()
        cur_root = os.environ.get("NEXUS_TEST_DATA_DIR", "").strip() if in_test else None
        cur_override = os.environ.get("NEXUS_TELEMETRY_LOG_FILE", "").strip()
        with self._path_lock:
            if self._frozen:
                if self._frozen_in_test_mode != in_test:
                    raise RuntimeError(
                        "TelemetryLogger isolation boundary violation: NEXUS_TEST_MODE changed after initialization."
                    )
                if self._frozen_in_test_mode and (
                    cur_root != self._frozen_test_root
                    or cur_override != self._frozen_override
                ):
                    raise RuntimeError(
                        "TelemetryLogger isolation boundary violation: test log configuration changed after initialization."
                    )
                return

            resolved_path = str(
                resolve_path_for_mode(
                    LOG_FILE_PATH,
                    os.path.join("logs", "task_execution.log"),
                    "NEXUS_TELEMETRY_LOG_FILE",
                )
            )
            os.makedirs(os.path.dirname(resolved_path), exist_ok=True)
            self.log_file_path = resolved_path
            self._frozen_in_test_mode = in_test
            self._frozen_test_root = cur_root
            self._frozen_override = cur_override
            self._frozen = True

    def reconfigure(self):
        self._ensure_paths_configured()

    def log_telemetry(self, data):
        speech = data.get("recognizedSpeech", "N/A")
        intent = data.get("intent", "N/A")
        confidence = data.get("confidence", "0.95")
        device = data.get("targetDevice", "N/A")
        action = data.get("action", "N/A")
        status = data.get("executionStatus", "N/A")
        exec_time = f"{data.get('executionTime')}ms" if data.get("executionTime") is not None else "N/A"

        log_block = f"""Recognized Speech: {speech}
Intent: {intent}
Confidence: {confidence}
Target Device: {device}
Action: {action}
Execution Status: {status}
Execution Time: {exec_time}
----------------------------------------\n"""
        self._ensure_paths_configured()
        try:
            with open(self.log_file_path, 'a', encoding='utf-8') as f:
                f.write(log_block)
            print("[ULTRON TELEMETRY LOG] Transaction logged successfully.")
        except Exception as e:
            print(f"Failed to append telemetry logs: {e}")

telemetry_logger = TelemetryLogger()
