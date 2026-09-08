from llm.llm_manager import llm_manager

class IntentClassifier:
    def classify(self, message, history=None):
        if history is None:
            history = []
        intent_obj = llm_manager.detect_intent(message, history)
        is_conversational = intent_obj.get("intent") in ["question", "general_conversation"]
        return {
            "isConversational": is_conversational,
            "intentObj": intent_obj
        }

intent_classifier = IntentClassifier()
