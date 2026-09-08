from core.logger.logger import logger
from core.memory.memory_manager import MemoryManager

class UltronEngine:
    def __init__(self):
        logger.info('ENGINE', 'Ultron AI Core Python Engine initialized.')
        self.memory = MemoryManager()

    def process_message(self, user_message, confidence="0.95"):
        if not user_message or not user_message.strip():
            raise ValueError("Empty message received.")

        logger.info('ENGINE', f'Processing user input: "{user_message}"')
        self.memory.add_message("user", user_message)

        reply_text = f"NEXUS Python Core processed: {user_message}"
        self.memory.add_message("assistant", reply_text)

        return {
            "reply": reply_text,
            "action": None,
            "status": "success"
        }

ultron_engine = UltronEngine()
