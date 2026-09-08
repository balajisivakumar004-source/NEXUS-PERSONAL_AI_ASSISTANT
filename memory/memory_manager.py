class MemoryManager:
    def __init__(self):
        self.history = []
        self.clarification_pending = None
        self.confirmation_pending = None
        self.multi_match_pending = None
        self.preferences = {}

    def set_preference(self, key, value):
        self.preferences[key] = value

    def get_preference(self, key):
        return self.preferences.get(key)

    def get_history(self):
        return self.history

    def add_message(self, role, content):
        self.history.append({"role": role, "content": content})
        if len(self.history) > 20:
            self.history.pop(0)

    def set_clarification(self, action_obj):
        self.clarification_pending = action_obj

    def get_clarification(self):
        return self.clarification_pending

    def clear_clarification(self):
        self.clarification_pending = None

    def set_confirmation(self, action_obj):
        self.confirmation_pending = action_obj

    def get_confirmation(self):
        return self.confirmation_pending

    def clear_confirmation(self):
        self.confirmation_pending = None

    def set_multi_match(self, action_obj):
        self.multi_match_pending = action_obj

    def get_multi_match(self):
        return self.multi_match_pending

    def clear_multi_match(self):
        self.multi_match_pending = None

memory_manager = MemoryManager()
