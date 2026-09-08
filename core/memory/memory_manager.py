import datetime
from core.logger.logger import logger

class MemoryManager:
    def __init__(self, max_turns=10):
        self.max_turns = max_turns
        self.history = []
        self.storage_provider = None

    def set_storage_provider(self, provider):
        self.storage_provider = provider
        logger.info('MEMORY', 'Custom storage provider registered.')

    def add_message(self, role, content):
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }
        self.history.append(message)
        if len(self.history) > self.max_turns * 2:
            self.history.pop(0)

        if self.storage_provider:
            try:
                self.storage_provider.save_message(message)
            except Exception as err:
                logger.error('MEMORY', 'Failed to persist message via storage provider', err)

    def get_history(self):
        return self.history

    def clear(self):
        self.history = []
        logger.info('MEMORY', 'Context memory cleared.')
