import re
import time
from adb_controller.adb_manager import adb_manager

class WhatsAppAutomation:
    def parse_whatsapp_command(self, command):
        raw = command.strip()
        contact_name = ""
        message_text = None
        should_send = False

        m = re.search(r'^send\s+([a-zA-Z0-9_\s]+?)\s+(?:a\s+)?whatsapp(?:\s+message)?\s+(?:saying|that)\s+(.*)', raw, re.I) or \
            re.search(r'^send\s+(?:a\s+)?whatsapp(?:\s+message)?\s+(?:to\s+)?([a-zA-Z0-9_\s]+?)\s+(?:saying|that)\s+(.*)', raw, re.I)
        if m:
            contact_name = m.group(1).strip()
            message_text = m.group(2).strip()
            should_send = True

        if not contact_name:
            m = re.search(r'^(?:open\s+whatsapp\s+and\s+message|open\s+whatsapp\s+to\s+message|message)\s+([a-zA-Z0-9_\s]+?)\s+(?:saying|that)\s+(.*)', raw, re.I)
            if m:
                contact_name = m.group(1).strip()
                message_text = m.group(2).strip()
                should_send = True

        if not contact_name:
            contact_name = re.sub(r'^(?:open\s+whatsapp|whatsapp|message|send|tell)\s+', '', raw, flags=re.I).strip()
            message_text = None
            should_send = False

        contact_name = re.sub(r'^(?:a\s+message\s+to|message\s+to|to|on\s+whatsapp|group)\s+', '', contact_name, flags=re.I).strip()

        return {
            "contactName": contact_name,
            "messageText": message_text,
            "shouldSend": should_send and bool(message_text)
        }

    def execute_whatsapp_command(self, command):
        conn = adb_manager.check_connection()
        if not conn.get("connected"):
            return "Phone is not connected."

        parsed = self.parse_whatsapp_command(command)
        contact_name = parsed["contactName"]
        message_text = parsed["messageText"]

        if not contact_name:
            return "Contact or Group name not found."

        adb_manager.run_shell("am start -W -n com.whatsapp/.Main")
        time.sleep(1.6)

        search_input = contact_name.replace(" ", "%s")
        adb_manager.run_shell(f'input text "{search_input}"')
        time.sleep(1.2)

        if message_text:
            formatted_text = message_text.replace(" ", "%s").replace("'", "\\'")
            adb_manager.run_shell(f'input text "{formatted_text}"')
            # NOTE: Send button touch removed per user directive!
            return f'Opened WhatsApp chat for "{contact_name}" with pre-filled message: "{message_text}".'

        return f'Opened WhatsApp chat for "{contact_name}".'

whatsapp_automation = WhatsAppAutomation()
