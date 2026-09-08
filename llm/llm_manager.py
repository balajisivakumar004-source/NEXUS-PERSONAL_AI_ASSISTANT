import os
import datetime
from core.intent.intent_recognizer import intent_recognizer

class LLMManager:
    def __init__(self):
        self.current_provider = os.environ.get('LLM_PROVIDER', 'local')
        self.recognizer = intent_recognizer

    def detect_intent(self, message, history=None):
        if history is None:
            history = []
        return self.recognizer.recognize(message, history)

    def get_knowledge_answer(self, message):
        lower = message.lower().strip()
        now = datetime.datetime.now()

        if "what day is today" in lower or "day today" in lower:
            return f"Today is {now.strftime('%A, %d %B %Y')}."
        if "today's date" in lower or "today date" in lower:
            return f"Today's date is {now.strftime('%d %B %Y')}."
        if "what time is it" in lower or "current time" in lower:
            return f"The current time is {now.strftime('%I:%M %p')}."
        if "current year" in lower or "what year" in lower:
            return f"The current year is {now.year}."

        return None

llm_manager = LLMManager()
