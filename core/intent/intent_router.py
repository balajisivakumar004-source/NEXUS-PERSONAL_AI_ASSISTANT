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

        if intent in ["general_conversation", "question"]:
            return False

        if intent in ["device_control", "media_control", "automation", "phone_call", "scheduling", "visualization"]:
            return True

        return False

    def route(self, message, history=None):
        if history is None:
            history = []
        intent_obj = self.recognizer.recognize(message, history)
        deterministic = self.is_deterministic(intent_obj, message)
        return {
            "intentObj": intent_obj,
            "deterministic": deterministic
        }

intent_router = IntentRouter()
