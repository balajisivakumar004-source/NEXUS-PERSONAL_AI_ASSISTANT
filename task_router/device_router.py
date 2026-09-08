import os
import sys
import time
import urllib.parse
from adb_controller.adb_manager import adb_manager
from laptop_controller.laptop_controller import laptop_controller
from browser_controller.browser_controller import browser_controller
from logger.telemetry_logger import telemetry_logger

class DeviceRouter:
    def __init__(self):
        self.active_app = "None"
        self.operating_mode = "CHAT"

    def get_active_app(self):
        return self.active_app

    def set_active_app(self, app_name):
        self.active_app = app_name

    def get_operating_mode(self):
        return self.operating_mode

    def execute_action(self, raw_command, intent_obj=None):
        if intent_obj is None:
            intent_obj = {}

        intent = intent_obj.get("intent")
        target = intent_obj.get("target")
        parameters = intent_obj.get("parameters", {})

        start = int(time.time() * 1000)
        device = parameters.get("device", "laptop")

        if intent == "messaging" or "whatsapp" in raw_command.lower() or "message" in raw_command.lower():
            contact = parameters.get("contact", "Balaji")
            message = parameters.get("message", "hi")
            reply = adb_manager.send_message_to_contact(contact, message, 'whatsapp')
            return {
                "reply": reply,
                "action": intent_obj,
                "status": "success",
                "result": reply
            }

        if device == "phone" or intent == "phone_call":
            if target in ["open_app", "automation"]:
                app = parameters.get("app_name", "whatsapp")
                reply = adb_manager.open_app(app)
                return {"reply": reply, "action": intent_obj, "status": "success"}

            if target == "place_call":
                phone = parameters.get("phone_number", "+919876543210")
                reply = adb_manager.place_call(phone)
                return {"reply": reply, "action": intent_obj, "status": "success"}

        if intent == "web_searches":
            query = parameters.get("query", raw_command)
            reply = browser_controller.search_web(query)
            return {"reply": reply, "action": intent_obj, "status": "success"}

        if intent == "automation":
            app = parameters.get("app_name", "notepad")
            reply = laptop_controller.open_app(app)
            return {"reply": reply, "action": intent_obj, "status": "success"}

        reply = f"Executed action '{intent}.{target}'."
        telemetry_logger.log_telemetry({
            "recognizedSpeech": raw_command,
            "intent": intent,
            "confidence": "0.95",
            "targetDevice": device,
            "action": target,
            "executionStatus": "SUCCESS",
            "executionTime": int(time.time() * 1000) - start
        })

        return {
            "reply": reply,
            "action": intent_obj,
            "status": "success",
            "result": reply
        }

device_router = DeviceRouter()
