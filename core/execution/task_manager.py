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
            from adb_controller.adb_manager import adb_manager
            if target == "open_app":
                return adb_manager.open_app(parameters.get("app_name", ""))
            elif target == "place_call":
                return adb_manager.place_call(parameters.get("phone_number", ""))
            return "Executed command on Android via ADB."

        if intent == "automation":
            from laptop_controller.laptop_controller import laptop_controller
            return laptop_controller.open_app(parameters.get("app_name", ""))
        elif intent == "web_searches":
            from browser_controller.browser_controller import browser_controller
            return browser_controller.search_web(parameters.get("query", ""))
        elif intent == "device_control":
            from laptop_controller.laptop_controller import laptop_controller
            return laptop_controller.toggle_media()

        return f"Executed task: {intent}.{target}"

task_manager = TaskManager()
