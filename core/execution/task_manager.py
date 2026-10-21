import os
import sys
import json
import time
import subprocess

class TaskManager:
    def __init__(self):
        self.pending_confirmations = {}

    def requires_confirmation(self, intent, target):
        return intent == 'file_operations' and target == 'delete_file'

    def detect_target_device(self, action_object, user_message=""):
        lower_msg = user_message.lower()
        app_name = action_object.get("parameters", {}).get("app_name", "").lower()
        phone_keywords = ["on my phone", "on phone", "android", "mobile", "smartphone", "in my phone"]
        phone_only_apps = ["gallery", "dialer", "messages", "camera", "settings", "contacts"]

        if any(kw in lower_msg for kw in phone_keywords) or any(app in app_name for app in phone_only_apps):
            return "phone"
        return "laptop"

    def execute(self, action_object, user_message=""):
        intent = action_object.get("intent")
        target = action_object.get("target")
        parameters = action_object.get("parameters", {})
        device = parameters.get("device", "laptop")

        if device == "phone":
            return "Android phone companion integration is currently deferred and inactive."

        if intent in ("automation", "device_control"):
            return "Generic PC control actions have been permanently decommissioned as part of NEXUS defensive security hardening."
        elif intent == "web_searches":
            from browser_controller.browser_controller import browser_controller
            return browser_controller.search_web(parameters.get("query", ""))

        return f"Executed task: {intent}.{target}"

task_manager = TaskManager()
