from adb_controller.adb_manager import adb_manager

class ReasoningEngine:
    def validate_and_plan(self, intent_obj):
        parameters = intent_obj.get("parameters", {})
        device = parameters.get("device", "laptop")

        if device == "phone":
            conn = adb_manager.check_connection()
            if not conn.get("connected"):
                return {
                    "valid": False,
                    "error": f"Android device is disconnected. Details: {conn.get('error')}"
                }

        target = intent_obj.get("target")
        return {
            "valid": True,
            "plan": f'Task determined. Router will dispatch target action "{target}" to "{device}".'
        }

reasoning_engine = ReasoningEngine()
