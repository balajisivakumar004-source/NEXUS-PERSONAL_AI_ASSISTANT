class ConversationMemory:
    def __init__(self):
        self.history = []

    def add_message(self, role, content):
        self.history.append({"role": role, "content": content})
        if len(self.history) > 15:
            self.history.pop(0)

    def get_history(self):
        return self.history

    def clear(self):
        self.history = []

conversation_memory = ConversationMemory()
