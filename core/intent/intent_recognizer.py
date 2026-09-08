import re
from core.logger.logger import logger

class IntentRecognizer:
    def recognize(self, message, history=None):
        if history is None:
            history = []
        logger.info('INTENT', f'Parsing intent for message: "{message}"')
        return self.recognize_with_fallback(message, history)

    def recognize_with_fallback(self, message, history=None):
        lower = message.lower()
        reasoning = "Determined via local keyword heuristic."
        intent = "general_conversation"
        target = None
        parameters = {}

        phone_keywords = ["on my phone", "on phone", "android", "mobile", "smartphone", "in my phone"]
        laptop_keywords = ["on my laptop", "on laptop", "computer", "pc", "on pc"]

        if any(kw in lower for kw in phone_keywords):
            parameters["device"] = "phone"
        elif any(kw in lower for kw in laptop_keywords):
            parameters["device"] = "laptop"

        if "call " in lower or "dial " in lower:
            intent = "phone_call"
            target = "place_call"
            parameters["device"] = "phone"
            call_match = re.search(r'(?:call|phone|dial)\s+(?:the\s+|my\s+)?([a-zA-Z0-9_\-\s]+)', message, re.I)
            parameters["contact_name"] = call_match.group(1).strip() if call_match else ""

        elif "open " in lower or "launch " in lower:
            intent = "automation"
            target = "open_app"
            app_match = re.search(r'(?:open|launch)\s+([a-zA-Z0-9_\-\s]+)', message, re.I)
            parameters["app_name"] = app_match.group(1).strip() if app_match else ""

        elif "search" in lower or "google" in lower:
            intent = "web_searches"
            target = "web_query"
            query_match = re.search(r'(?:search for|google|look up|find online|search)\s+(.*)', message, re.I)
            parameters["query"] = query_match.group(1).strip() if query_match else message

        return {
            "reasoning": reasoning,
            "intent": intent,
            "target": target,
            "parameters": parameters
        }

intent_recognizer = IntentRecognizer()
