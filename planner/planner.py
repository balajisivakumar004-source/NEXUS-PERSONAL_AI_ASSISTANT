class Planner:
    def get_plan(self, message):
        lower = message.lower()
        if 'study session' in lower or 'prepare my study' in lower:
            return [
                {
                    "intent": "web_searches",
                    "target": "open_url",
                    "parameters": {"url": "https://chat.openai.com", "device": "laptop"},
                    "description": "Open ChatGPT in browser"
                },
                {
                    "intent": "automation",
                    "target": "open_app",
                    "parameters": {"app_name": "notepad", "device": "laptop"},
                    "description": "Open Notes editor"
                }
            ]
        if 'coding workspace' in lower or 'open workspace' in lower:
            return [
                {
                    "intent": "automation",
                    "target": "open_app",
                    "parameters": {"app_name": "vscode", "device": "laptop"},
                    "description": "Launch VS Code"
                }
            ]
        return None

planner = Planner()
