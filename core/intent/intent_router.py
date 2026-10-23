from .intent_recognizer import intent_recognizer

class IntentRouter:
    def __init__(self):
        self.recognizer = intent_recognizer

    def is_deterministic(self, intent_obj, message):
        lower = message.lower().strip()
        intent = intent_obj.get("intent")
        target = intent_obj.get("target")

        planning_keywords = ["prepare", "setup", "study", "code", "plan", "complex", "then", "after that", "and also"]
        if any(kw in lower for kw in planning_keywords):
            return False

        if intent in ["general_conversation", "question", "current_information", "web_search", "web_searches"]:
            return False

        if intent in ["pc_control", "device_control", "media_control", "automation", "phone_call", "phone_messaging", "messaging", "phone_control", "scheduling", "visualization", "show_prototype", "maps_places", "ocr", "image_generation", "weather", "news", "stop_or_cancel", "memory_operation"]:
            return True

        return False

    def route(self, message, history=None, workspace=None):
        if history is None:
            history = []
        intent_obj = self.recognizer.recognize(message, history, workspace=workspace)
        deterministic = self.is_deterministic(intent_obj, message)
        return {
            "intentObj": intent_obj,
            "deterministic": deterministic
        }

intent_router = IntentRouter()
