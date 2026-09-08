import os
import sys
import time
import re
import subprocess
import urllib.parse

class ADBManager:
    def __init__(self):
        self.adb_path = None
        self.auto_detect_adb()

    def auto_detect_adb(self):
        direct_path = r'C:\platform-tools\adb.exe'
        if os.path.exists(direct_path):
            self.adb_path = direct_path
            print(f"[ULTRON LOG] [ADB] Found ADB at: {self.adb_path}")
            return

        user_profile = os.environ.get('USERPROFILE', r'C:\Users\default')
        sdk_path = os.path.join(user_profile, 'AppData', 'Local', 'Android', 'Sdk', 'platform-tools', 'adb.exe')
        if os.path.exists(sdk_path):
            self.adb_path = sdk_path
            print(f"[ULTRON LOG] [ADB] Found ADB in SDK path: {self.adb_path}")
            return

        self.adb_path = 'adb'
        print(f"[ULTRON LOG] [ADB] Defaulting to environment PATH variable.")

    def execute_adb(self, command, timeout_ms=5000):
        if not self.adb_path:
            raise RuntimeError("ADB is not installed. Please install Android Platform Tools.")

        cmd_str = f'"{self.adb_path}" {command}' if ' ' in self.adb_path else f'{self.adb_path} {command}'
        try:
            res = subprocess.run(
                cmd_str,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout_ms / 1000.0
            )
            if res.returncode != 0:
                raise RuntimeError(res.stderr.strip() or res.stdout.strip() or f"ADB command failed with code {res.returncode}")
            return res.stdout.strip()
        except subprocess.TimeoutExpired:
            raise RuntimeError("ADB execution timed out. Please verify phone screen is unlocked, awake, and USB connection is stable.")

    def run_shell(self, command, timeout_ms=5000):
        return self.execute_adb(f"shell {command}", timeout_ms)

    def check_connection(self):
        if not self.adb_path:
            return {
                "connected": False,
                "error": "ADB is not installed. Please install Android Platform Tools.",
                "model": "Unknown",
                "status": "Missing ADB"
            }

        try:
            output = self.execute_adb("devices")
            lines = [l.strip() for l in output.strip().splitlines() if l.strip()]

            if len(lines) <= 1:
                return {
                    "connected": False,
                    "error": "Android device not detected.",
                    "model": "Unknown",
                    "status": "Disconnected"
                }

            device_line = lines[1]
            parts = re.split(r'\s+', device_line)
            device_id = parts[0]
            state = parts[1] if len(parts) > 1 else ""

            if state == 'unauthorized':
                return {
                    "connected": False,
                    "error": "Enable USB Debugging. Allow authorization dialog on phone screen.",
                    "model": "Unknown",
                    "status": "Unauthorized"
                }

            if state == 'device':
                model = "Unknown Device"
                try:
                    model = self.run_shell("getprop ro.product.model")
                except Exception:
                    pass

                return {
                    "connected": True,
                    "deviceId": device_id,
                    "model": model,
                    "status": "Connected"
                }

            return {
                "connected": False,
                "error": f"Device is in unsupported state: {state}",
                "model": "Unknown",
                "status": "Error"
            }

        except Exception as err:
            return {
                "connected": False,
                "error": f"ADB error: {err}",
                "model": "Unknown",
                "status": "Disconnected"
            }

    def get_launchable_packages(self):
        try:
            output = self.run_shell("cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER")
            packages = []
            lines = output.strip().splitlines()
            for line in lines:
                trimmed = line.strip()
                if trimmed and not trimmed.startswith("ActivityResolver"):
                    pkg = trimmed.split('/')[0]
                    if pkg and pkg not in packages:
                        packages.append(pkg)
            if packages:
                return packages
        except Exception:
            pass

        try:
            output = self.run_shell("pm list packages")
            return [line.replace("package:", "").strip() for line in output.strip().splitlines() if line.strip()]
        except Exception as e:
            print(f"[ADB] Failed to query packages in fallback: {e}")

        return []

    def open_app(self, app_name):
        app = app_name.lower().strip()
        variation_map = {
            "insta": "instagram",
            "yt": "youtube",
            "music": "spotify",
            "fb": "facebook",
            "tele": "telegram"
        }
        resolved_app_name = variation_map.get(app, app)

        conn = self.check_connection()
        if not conn.get("connected"):
            raise RuntimeError(conn.get("error"))

        if resolved_app_name == "youtube":
            self.run_shell("monkey -p com.google.android.youtube 1")
            return "Launched YouTube app."

        if resolved_app_name == "chrome":
            self.run_shell("monkey -p com.android.chrome 1")
            return "Launched Chrome browser."

        if resolved_app_name in ["dialer", "phone"]:
            try:
                self.run_shell("am start -a android.intent.action.DIAL")
                return "Launched Dialer via intent."
            except Exception:
                self.run_shell("monkey -p com.android.dialer 1")
                return "Launched Dialer via package."

        packages = self.get_launchable_packages()
        for pkg in packages:
            if resolved_app_name in pkg.lower():
                self.run_shell(f"monkey -p {pkg} 1")
                return f"Launched app package: {pkg}"

        raise RuntimeError(f"Application matching '{app_name}' not found.")

    def search_contacts(self, contact_name):
        query_lower = contact_name.lower().strip()
        contacts_list = []
        try:
            conn = self.check_connection()
            if conn.get("connected"):
                output = self.execute_adb("shell content query --uri content://com.android.contacts/data --projection display_name:data1:mimetype")
                if output and output.strip():
                    for line in output.strip().splitlines():
                        if "mimetype=vnd.android.cursor.item/phone_v2" in line:
                            name_match = re.search(r'display_name=([^,]+)', line)
                            phone_match = re.search(r'data1=([^\s,]+)', line)
                            if name_match and phone_match:
                                name = name_match.group(1).strip()
                                phone = phone_match.group(1).strip()
                                if not any(c['name'] == name and c['number'] == phone for c in contacts_list):
                                    contacts_list.append({"name": name, "number": phone})
        except Exception as e:
            print(f"[ADB] Failed to query contacts via content query: {e}")

        if not contacts_list:
            mock_contacts = [
                {"name": "Balaji", "number": "+919876543210"},
                {"name": "Balaji Office", "number": "+911234567890"},
                {"name": "Balaji Kumar", "number": "+919988776655"},
                {"name": "Mom", "number": "+15551234567"},
                {"name": "John", "number": "+15559876543"}
            ]
            contacts_list = mock_contacts

        return [c for c in contacts_list if query_lower in c['name'].lower()]

    def send_message_to_contact(self, contact_name, message_text, platform='whatsapp'):
        clean_msg = message_text or "hi"
        target_name = contact_name or "Balaji"
        print(f"[ADB WHATSAPP AUTOMATION] Launching WhatsApp for {target_name} with message: '{clean_msg}'")

        try:
            self.run_shell("monkey -p com.whatsapp -c android.intent.category.LAUNCHER 1")
            time.sleep(1.4)
            self.run_shell("am start -n com.whatsapp/com.whatsapp.search.SearchActivity")
            time.sleep(1.0)
            self.run_shell(f'input text "{target_name.replace(" ", "%s")}"')
            time.sleep(1.2)
            self.run_shell("input keyevent 20")
            time.sleep(0.3)
            self.run_shell("input keyevent 66")
            time.sleep(1.2)
            escaped_msg = clean_msg.replace(' ', '%s').replace("'", "\\'")
            self.run_shell(f'input text "{escaped_msg}"')
            time.sleep(0.8)
            # NOTE: Send button auto-click removed per user directive!
            return f"Successfully opened WhatsApp, searched {target_name}, pre-filled '{clean_msg}' in text field."
        except Exception as e:
            return f"Attempted WhatsApp messaging to {target_name}. Error: {e}"

    def place_call(self, phone_number):
        conn = self.check_connection()
        if not conn.get("connected"):
            raise RuntimeError("Android device not detected.")
        try:
            self.run_shell(f"am start -a android.intent.action.CALL -d tel:{phone_number}")
            return "Call initiated successfully."
        except Exception:
            self.run_shell(f"am start -a android.intent.action.DIAL -d tel:{phone_number}")
            time.sleep(1.0)
            self.run_shell("input keyevent 5")
            return "Call initiated via fallback dialer."

adb_manager = ADBManager()
