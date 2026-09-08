import os

LOG_FILE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), '../logs/task_execution.log'))

class TelemetryLogger:
    def __init__(self):
        log_dir = os.path.dirname(LOG_FILE_PATH)
        os.makedirs(log_dir, exist_ok=True)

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
        try:
            with open(LOG_FILE_PATH, 'a', encoding='utf-8') as f:
                f.write(log_block)
            print("[ULTRON TELEMETRY LOG] Transaction logged successfully.")
        except Exception as e:
            print(f"Failed to append telemetry logs: {e}")

telemetry_logger = TelemetryLogger()
