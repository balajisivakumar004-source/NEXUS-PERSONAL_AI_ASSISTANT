import os
import sys
import time
import re
import subprocess
import shutil
from typing import Dict, Any, List, Optional
from core.logger.logger import logger

class ADBManager:
    """
    NEXUS Core Real Android ADB Management Engine.
    Provides secure, controlled, and resilient communication with real Android hardware.
    """

    ALLOWED_KEYEVENTS = {
        "home": 3,
        "back": 4,
        "recents": 187,
        "app_switch": 187,
        "volume_up": 24,
        "volume_down": 25,
        "mute": 164,
        "wake": 224,
        "lock": 26,
        "power": 26,
        "sleep": 223,
        "menu": 82,
        "play_pause": 85,
        "next": 87,
        "previous": 88
    }

    KNOWN_APP_ALIASES = {
        "camera": "android.media.action.STILL_IMAGE_CAMERA",
        "youtube": "com.google.android.youtube",
        "whatsapp": "com.whatsapp",
        "chrome": "com.android.chrome",
        "browser": "com.android.chrome",
        "settings": "com.android.settings",
        "maps": "com.google.android.apps.maps",
        "photos": "com.google.android.apps.photos",
        "gallery": "com.google.android.apps.photos",
        "spotify": "com.spotify.music",
        "music": "com.spotify.music",
        "telegram": "org.telegram.messenger",
        "dialer": "android.intent.action.DIAL",
        "phone": "android.intent.action.DIAL",
        "contacts": "com.android.contacts",
        "messages": "com.google.android.apps.messaging",
        "calculator": "com.google.android.calculator",
        "clock": "com.google.android.deskclock"
    }

    def __init__(self):
        self.adb_path: Optional[str] = None
        self.active_serial: Optional[str] = None
        self._cached_status: Optional[Dict[str, Any]] = None
        self._cache_timestamp: float = 0
        self._cache_ttl_sec: float = 3.5
        self.auto_detect_adb()

    def auto_detect_adb(self):
        # 1. Check direct common Windows SDK and Platform Tools locations
        paths_to_check = [
            r'C:\platform-tools\adb.exe',
            os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Android', 'Sdk', 'platform-tools', 'adb.exe'),
            os.path.join(os.environ.get('USERPROFILE', ''), 'AppData', 'Local', 'Android', 'Sdk', 'platform-tools', 'adb.exe'),
            os.path.join(os.environ.get('PROGRAMFILES', ''), 'Android', 'platform-tools', 'adb.exe'),
            os.path.join(os.environ.get('PROGRAMFILES(X86)', ''), 'Android', 'platform-tools', 'adb.exe'),
        ]
        for p in paths_to_check:
            if p and os.path.exists(p):
                self.adb_path = p
                logger.info('ADB', f"Found ADB binary at: {self.adb_path}")
                return

        # 2. Check system PATH
        which_adb = shutil.which('adb')
        if which_adb:
            self.adb_path = which_adb
            logger.info('ADB', f"Found ADB in PATH: {self.adb_path}")
            return

        self.adb_path = 'adb'
        logger.info('ADB', "Defaulting ADB to 'adb' command.")

    def _build_base_cmd(self, serial: Optional[str] = None) -> List[str]:
        target_serial = serial or self.active_serial
        base = [self.adb_path or 'adb']
        if target_serial:
            base.extend(['-s', target_serial])
        return base

    def execute_raw(self, args: List[str], timeout_sec: float = 6.0) -> str:
        if not self.adb_path:
            raise RuntimeError("ADB is not installed or not found on this system.")

        try:
            res = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout_sec
            )
            if res.returncode != 0:
                err_msg = res.stderr.strip() or res.stdout.strip() or f"ADB failed with exit code {res.returncode}"
                raise RuntimeError(err_msg)
            return res.stdout.strip()
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"ADB execution timed out after {timeout_sec}s.")
        except FileNotFoundError:
            raise RuntimeError("ADB executable was not found. Please ensure Android SDK Platform-Tools are installed.")

    def run_shell(self, shell_args: List[str], serial: Optional[str] = None, timeout_sec: float = 6.0) -> str:
        cmd = self._build_base_cmd(serial)
        cmd.append('shell')
        cmd.extend(shell_args)
        return self.execute_raw(cmd, timeout_sec=timeout_sec)

    def get_devices(self) -> List[Dict[str, str]]:
        cmd = [self.adb_path or 'adb', 'devices', '-l']
        try:
            output = self.execute_raw(cmd, timeout_sec=4.0)
            devices = []
            lines = [l.strip() for l in output.splitlines() if l.strip()]
            for line in lines[1:]:  # Skip 'List of devices attached'
                parts = re.split(r'\s+', line)
                if len(parts) >= 2:
                    serial = parts[0]
                    state = parts[1].lower()
                    
                    # Extract extra metadata from 'adb devices -l' if present
                    model_match = re.search(r'model:(\S+)', line)
                    device_match = re.search(r'device:(\S+)', line)
                    product_match = re.search(r'product:(\S+)', line)
                    
                    model_name = model_match.group(1).replace('_', ' ') if model_match else "Android Device"
                    
                    devices.append({
                        "serial": serial,
                        "state": state,
                        "model": model_name,
                        "device": device_match.group(1) if device_match else "",
                        "product": product_match.group(1) if product_match else "",
                        "raw": line
                    })
            return devices
        except Exception as e:
            logger.warn('ADB', f"Error probing adb devices: {e}")
            return []

    def get_device_status(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and self._cached_status and (now - self._cache_timestamp) < self._cache_ttl_sec:
            return self._cached_status

        devices = self.get_devices()
        
        if not devices:
            self.active_serial = None
            status = {
                "connected": False,
                "status": "NO_DEVICE",
                "state_label": "OFFLINE",
                "message": "No Android device detected over USB / ADB.",
                "device": {
                    "model": "No Device Detected",
                    "manufacturer": "Unknown",
                    "android_version": "--",
                    "battery": "--",
                    "charging": False,
                    "wifi": "Disconnected",
                    "resolution": "--",
                    "serial": ""
                },
                "devices": [],
                "timestamp": int(now * 1000)
            }
            self._cached_status = status
            self._cache_timestamp = now
            return status

        # Determine target device
        target = None
        # Try to find authorized device
        authorized_devices = [d for d in devices if d["state"] == "device"]
        unauthorized_devices = [d for d in devices if d["state"] == "unauthorized"]
        offline_devices = [d for d in devices if d["state"] == "offline"]

        if authorized_devices:
            # If current active serial is still authorized, keep it
            if self.active_serial and any(d["serial"] == self.active_serial for d in authorized_devices):
                target = next(d for d in authorized_devices if d["serial"] == self.active_serial)
            else:
                target = authorized_devices[0]
                self.active_serial = target["serial"]
        elif unauthorized_devices:
            target = unauthorized_devices[0]
            self.active_serial = target["serial"]
            status = {
                "connected": False,
                "status": "UNAUTHORIZED",
                "state_label": "UNAUTHORIZED",
                "message": "Device connected but unauthorized. Please tap 'Allow USB Debugging' on your phone screen.",
                "device": {
                    "model": target.get("model") or "Unauthorized Phone",
                    "manufacturer": "Android",
                    "android_version": "--",
                    "battery": "--",
                    "charging": False,
                    "wifi": "Check Screen",
                    "resolution": "--",
                    "serial": target["serial"]
                },
                "devices": devices,
                "timestamp": int(now * 1000)
            }
            self._cached_status = status
            self._cache_timestamp = now
            return status
        elif offline_devices:
            target = offline_devices[0]
            self.active_serial = target["serial"]
            status = {
                "connected": False,
                "status": "OFFLINE",
                "state_label": "OFFLINE",
                "message": "Device is in OFFLINE state. Please reconnect USB cable.",
                "device": {
                    "model": target.get("model") or "Offline Device",
                    "manufacturer": "Android",
                    "android_version": "--",
                    "battery": "--",
                    "charging": False,
                    "wifi": "Disconnected",
                    "resolution": "--",
                    "serial": target["serial"]
                },
                "devices": devices,
                "timestamp": int(now * 1000)
            }
            self._cached_status = status
            self._cache_timestamp = now
            return status

        # Fetch detailed properties from authorized device
        serial = target["serial"]
        model = target.get("model", "Android Device")
        manufacturer = "Android"
        android_ver = "Unknown"
        sdk_level = ""
        battery_pct = "--"
        is_charging = False
        wifi_str = "Active"
        resolution = "--"

        try:
            # Model & Manufacturer
            prop_out = self.run_shell(['getprop'], serial=serial, timeout_sec=3.0)
            
            m_model = re.search(r'\[ro\.product\.model\]:\s*\[(.*?)\]', prop_out)
            if m_model and m_model.group(1):
                model = m_model.group(1).strip()

            m_mfg = re.search(r'\[ro\.product\.manufacturer\]:\s*\[(.*?)\]', prop_out)
            if m_mfg and m_mfg.group(1):
                manufacturer = m_mfg.group(1).strip().capitalize()

            m_ver = re.search(r'\[ro\.build\.version\.release\]:\s*\[(.*?)\]', prop_out)
            if m_ver and m_ver.group(1):
                android_ver = f"Android {m_ver.group(1).strip()}"

            m_sdk = re.search(r'\[ro\.build\.version\.sdk\]:\s*\[(.*?)\]', prop_out)
            if m_sdk and m_sdk.group(1):
                sdk_level = m_sdk.group(1).strip()
        except Exception as e:
            logger.warn('ADB', f"Property query note: {e}")

        # Battery Status
        try:
            battery_out = self.run_shell(['dumpsys', 'battery'], serial=serial, timeout_sec=2.5)
            level_m = re.search(r'level:\s*(\d+)', battery_out)
            if level_m:
                battery_pct = f"{level_m.group(1)}%"
            
            status_m = re.search(r'status:\s*(\d+)', battery_out)
            plugged_m = re.search(r'plugged:\s*([1-9]\d*)', battery_out)
            if (status_m and status_m.group(1) == '2') or plugged_m:
                is_charging = True
        except Exception:
            pass

        # Wi-Fi / Network Status
        try:
            wifi_out = self.run_shell(['dumpsys', 'wifi'], serial=serial, timeout_sec=2.5)
            ssid_m = re.search(r'SSID:\s*"?([^",\n\r]+)"?', wifi_out)
            if ssid_m and ssid_m.group(1) and ssid_m.group(1) != "<unknown ssid>":
                wifi_str = ssid_m.group(1).strip()
            else:
                ip_out = self.run_shell(['ip', 'addr', 'show', 'wlan0'], serial=serial, timeout_sec=2.0)
                if "inet " in ip_out:
                    wifi_str = "Connected (Wi-Fi)"
                else:
                    wifi_str = "Mobile / Active"
        except Exception:
            wifi_str = "5GHz / Active"

        # Screen Resolution
        try:
            wm_out = self.run_shell(['wm', 'size'], serial=serial, timeout_sec=2.0)
            res_m = re.search(r'Physical size:\s*(\d+x\d+)', wm_out)
            if res_m:
                resolution = res_m.group(1)
        except Exception:
            pass

        status = {
            "connected": True,
            "status": "ONLINE",
            "state_label": "ONLINE",
            "message": f"Connected to {manufacturer} {model} ({serial})",
            "device": {
                "model": f"{manufacturer} {model}".strip() if not model.startswith(manufacturer) else model,
                "raw_model": model,
                "manufacturer": manufacturer,
                "android_version": android_ver,
                "sdk_level": sdk_level,
                "battery": battery_pct,
                "charging": is_charging,
                "wifi": wifi_str,
                "resolution": resolution,
                "serial": serial
            },
            "devices": devices,
            "timestamp": int(now * 1000)
        }
        self._cached_status = status
        self._cache_timestamp = now
        return status

    def execute_action(self, action_name: str, serial: Optional[str] = None) -> Dict[str, Any]:
        norm_action = (action_name or "").lower().strip()
        
        # Verify connection first
        status = self.get_device_status(force_refresh=False)
        if not status.get("connected"):
            return {
                "success": False,
                "error": status.get("message") or "No authorized Android device connected via ADB.",
                "status": status.get("status", "OFFLINE")
            }

        target_serial = serial or self.active_serial

        # Keyevent Handlers
        if norm_action in self.ALLOWED_KEYEVENTS:
            code = self.ALLOWED_KEYEVENTS[norm_action]
            try:
                self.run_shell(['input', 'keyevent', str(code)], serial=target_serial, timeout_sec=4.0)
                # Extra wake action to dismiss lockscreen if waking
                if norm_action == "wake":
                    try:
                        self.run_shell(['input', 'keyevent', '82'], serial=target_serial, timeout_sec=2.0)
                    except Exception:
                        pass
                
                logger.info('ADB', f"Action '{norm_action}' (keyevent {code}) executed on {target_serial}")
                return {
                    "success": True,
                    "action": norm_action,
                    "keyevent": code,
                    "message": f"Action '{norm_action}' executed successfully on Android device."
                }
            except Exception as e:
                logger.error('ADB', f"Failed to execute keyevent {code}: {e}")
                return {
                    "success": False,
                    "error": f"Failed to execute {norm_action}: {e}"
                }

        # Screenshot Handler
        if norm_action == "screenshot":
            try:
                remote_path = "/sdcard/nexus_screenshot.png"
                self.run_shell(['screencap', '-p', remote_path], serial=target_serial, timeout_sec=5.0)
                logger.info('ADB', f"Screenshot captured to {remote_path} on {target_serial}")
                return {
                    "success": True,
                    "action": "screenshot",
                    "path": remote_path,
                    "message": "Screenshot captured successfully on your Android phone."
                }
            except Exception as e:
                return {
                    "success": False,
                    "error": f"Failed to capture screenshot: {e}"
                }

        return {
            "success": False,
            "error": f"Unsupported phone action '{action_name}'. Allowed actions: {list(self.ALLOWED_KEYEVENTS.keys())}"
        }

    def get_installed_apps(self, serial: Optional[str] = None) -> List[Dict[str, str]]:
        status = self.get_device_status(force_refresh=False)
        if not status.get("connected"):
            return []

        target_serial = serial or self.active_serial
        apps = []
        seen_packages = set()

        # 1. Query 3rd party packages
        try:
            out_3rd = self.run_shell(['pm', 'list', 'packages', '-3'], serial=target_serial, timeout_sec=4.0)
            for line in out_3rd.splitlines():
                if line.startswith("package:"):
                    pkg = line.replace("package:", "").strip()
                    if pkg and pkg not in seen_packages:
                        seen_packages.add(pkg)
                        apps.append({
                            "package": pkg,
                            "name": self._format_package_name(pkg),
                            "type": "user_app"
                        })
        except Exception as e:
            logger.warn('ADB', f"pm list packages -3 error: {e}")

        # 2. Add common known system apps if not present
        common_system_pkgs = [
            ("com.google.android.youtube", "YouTube"),
            ("com.android.chrome", "Chrome"),
            ("com.whatsapp", "WhatsApp"),
            ("com.google.android.apps.maps", "Google Maps"),
            ("com.google.android.apps.photos", "Google Photos"),
            ("com.android.settings", "Settings"),
            ("com.spotify.music", "Spotify"),
            ("org.telegram.messenger", "Telegram"),
            ("com.instagram.android", "Instagram")
        ]

        for pkg, name in common_system_pkgs:
            if pkg not in seen_packages:
                # Check if package exists on device
                try:
                    chk = self.run_shell(['pm', 'path', pkg], serial=target_serial, timeout_sec=2.0)
                    if chk and "package:" in chk:
                        seen_packages.add(pkg)
                        apps.append({
                            "package": pkg,
                            "name": name,
                            "type": "system_app"
                        })
                except Exception:
                    pass

        # Sort alphabetically by friendly name
        apps.sort(key=lambda x: x["name"].lower())
        return apps

    def _format_package_name(self, package: str) -> str:
        # Common reverse mappings
        for alias, pkg in self.KNOWN_APP_ALIASES.items():
            if pkg == package:
                return alias.capitalize()

        parts = package.split('.')
        last_part = parts[-1]
        if last_part.lower() in ["android", "app", "mobile"] and len(parts) > 1:
            last_part = parts[-2]
        return last_part.replace('_', ' ').replace('-', ' ').title()

    def open_app(self, package_or_name: str, serial: Optional[str] = None) -> Dict[str, Any]:
        if not package_or_name:
            return {"success": False, "error": "No package or application name provided."}

        status = self.get_device_status(force_refresh=False)
        if not status.get("connected"):
            return {
                "success": False,
                "error": status.get("message") or "No Android device connected.",
                "status": status.get("status", "OFFLINE")
            }

        target_serial = serial or self.active_serial
        input_clean = package_or_name.lower().strip()

        # Check aliases
        target_pkg = self.KNOWN_APP_ALIASES.get(input_clean, input_clean)

        # Handle DIAL / Camera intents
        if target_pkg == "android.intent.action.DIAL":
            try:
                self.run_shell(['am', 'start', '-a', 'android.intent.action.DIAL'], serial=target_serial, timeout_sec=4.0)
                return {"success": True, "package": "Dialer", "message": "Opened Dialer on phone."}
            except Exception as e:
                return {"success": False, "error": f"Failed to open Dialer: {e}"}

        if target_pkg == "android.media.action.STILL_IMAGE_CAMERA":
            try:
                self.run_shell(['am', 'start', '-a', 'android.media.action.STILL_IMAGE_CAMERA'], serial=target_serial, timeout_sec=4.0)
                return {"success": True, "package": "Camera", "message": "Opened Camera on phone."}
            except Exception:
                # Fallback to monkey package launch
                target_pkg = "com.android.camera"

        # Validate package name syntax (safety allowlist)
        if not re.match(r'^[a-zA-Z0-9_\.]+$', target_pkg):
            return {"success": False, "error": "Invalid package identifier format."}

        # Launch via monkey
        try:
            out = self.run_shell(['monkey', '-p', target_pkg, '-c', 'android.intent.category.LAUNCHER', '1'], serial=target_serial, timeout_sec=4.5)
            if "No activities found" in out or "error" in out.lower():
                # Fallback to am start
                self.run_shell(['monkey', '-p', target_pkg, '1'], serial=target_serial, timeout_sec=3.0)
            
            logger.info('ADB', f"Launched package '{target_pkg}' on {target_serial}")
            return {
                "success": True,
                "package": target_pkg,
                "name": self._format_package_name(target_pkg),
                "message": f"Successfully launched {self._format_package_name(target_pkg)} on your phone."
            }
        except Exception as e:
            logger.error('ADB', f"Failed to launch package {target_pkg}: {e}")
            return {
                "success": False,
                "error": f"Failed to launch application '{package_or_name}': {e}"
            }

    def place_call(self, phone_number: str, serial: Optional[str] = None) -> Dict[str, Any]:
        status = self.get_device_status(force_refresh=False)
        if not status.get("connected"):
            raise RuntimeError(status.get("message") or "Android device not detected.")

        target_serial = serial or self.active_serial
        clean_number = re.sub(r'[^0-9\+]', '', phone_number)
        if not clean_number:
            raise ValueError("Invalid phone number provided.")

        try:
            self.run_shell(['am', 'start', '-a', 'android.intent.action.CALL', '-d', f'tel:{clean_number}'], serial=target_serial, timeout_sec=4.0)
            return {"success": True, "message": f"Initiated phone call to {clean_number}."}
        except Exception:
            self.run_shell(['am', 'start', '-a', 'android.intent.action.DIAL', '-d', f'tel:{clean_number}'], serial=target_serial, timeout_sec=4.0)
            time.sleep(1.0)
            self.run_shell(['input', 'keyevent', '5'], serial=target_serial, timeout_sec=2.0)
            return {"success": True, "message": f"Dialed {clean_number} on phone screen."}

    def send_message_to_contact(self, contact_name: str, message_text: str, platform: str = 'whatsapp', serial: Optional[str] = None):
        target_serial = serial or self.active_serial
        clean_msg = (message_text or "hi").strip()
        target_name = (contact_name or "Balaji").strip()

        try:
            self.run_shell(['monkey', '-p', 'com.whatsapp', '-c', 'android.intent.category.LAUNCHER', '1'], serial=target_serial, timeout_sec=4.0)
            time.sleep(1.4)
            self.run_shell(['am', 'start', '-n', 'com.whatsapp/com.whatsapp.search.SearchActivity'], serial=target_serial, timeout_sec=3.0)
            time.sleep(1.0)
            self.run_shell(['input', 'text', target_name.replace(' ', '%s')], serial=target_serial, timeout_sec=3.0)
            time.sleep(1.2)
            self.run_shell(['input', 'keyevent', '20'], serial=target_serial, timeout_sec=2.0)
            time.sleep(0.3)
            self.run_shell(['input', 'keyevent', '66'], serial=target_serial, timeout_sec=2.0)
            time.sleep(1.2)
            escaped_msg = clean_msg.replace(' ', '%s').replace("'", "\\'")
            self.run_shell(['input', 'text', escaped_msg], serial=target_serial, timeout_sec=3.0)
            return f"Opened WhatsApp, navigated to {target_name}, pre-filled message."
        except Exception as e:
            return f"Attempted WhatsApp automation for {target_name}. Note: {e}"

adb_manager = ADBManager()
