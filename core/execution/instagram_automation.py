import re
import time
from adb_controller.adb_manager import adb_manager

class InstagramAutomation:
    def parse_instagram_command(self, command):
        raw = command.strip()
        lower = raw.lower()
        if lower in ["open instagram", "instagram", "open instagram app"]:
            return {"username": None, "messageText": None, "shouldSend": False, "isOpenOnly": True}

        username = ""
        message_text = None
        should_send = False

        m = re.search(r'^send\s+([a-zA-Z0-9_.\s]+?)\s+(?:an?\s+)?instagram(?:\s+message)?\s+(?:saying|that)\s+(.*)', raw, re.I) or \
            re.search(r'^send\s+(?:an?\s+)?instagram(?:\s+message)?\s+(?:to\s+)?([a-zA-Z0-9_.\s]+?)\s+(?:saying|that)\s+(.*)', raw, re.I)
        if m:
            username = m.group(1).strip()
            message_text = m.group(2).strip()
            should_send = True

        if not username:
            username = re.sub(r'^(?:open\s+instagram|instagram|message|send|tell|dm)\s+', '', raw, flags=re.I).strip()
            message_text = None
            should_send = False

        return {"username": username, "messageText": message_text, "shouldSend": should_send and bool(message_text), "isOpenOnly": False}

    def execute_instagram_command(self, command):
        conn = adb_manager.check_connection()
        if not conn.get("connected"):
            return "Phone is not connected."

        parsed = self.parse_instagram_command(command)
        username = parsed["username"]
        message_text = parsed["messageText"]

        if parsed.get("isOpenOnly") or not username:
            adb_manager.run_shell("monkey -p com.instagram.android -c android.intent.category.LAUNCHER 1")
            return "Opened Instagram."

        clean_user = re.sub(r'[^a-zA-Z0-9_.]', '', username).lower()
        adb_manager.run_shell('am start -a android.intent.action.VIEW -d "instagram://direct"')
        time.sleep(1.4)

        adb_manager.run_shell('input tap 500 320')
        time.sleep(0.8)
        adb_manager.run_shell(f'input text "{clean_user}"')
        time.sleep(1.2)
        adb_manager.run_shell('input tap 400 450')
        time.sleep(1.4)

        if message_text:
            formatted_text = message_text.replace(" ", "%s").replace("'", "\\'")
            adb_manager.run_shell(f'input text "{formatted_text}"')
            return f'Opened Instagram DM conversation with {username} and pre-filled message: "{message_text}".'

        return f'Opened Instagram DM conversation with {username}.'

instagram_automation = InstagramAutomation()
