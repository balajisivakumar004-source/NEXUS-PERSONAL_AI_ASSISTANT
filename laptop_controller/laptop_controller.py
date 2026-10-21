import os
import sys
import time
import socket
import platform
import subprocess
import webbrowser
import struct
import io
import base64
import ctypes
import threading
import shutil
import winreg
from typing import Dict, Any, List, Optional, Set, Tuple
import psutil

try:
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    PYCAW_AVAILABLE = True
except Exception as _e_pycaw:
    PYCAW_AVAILABLE = False


class LaptopController:
    """
    NEXUS PC & Laptop Controller Engine for Windows.
    Provides secure, controlled, verified real-time host PC management and telemetry.
    """

    ALLOWED_ACTIONS = set()  # Decommissioned in Sub-Phase 1.5; all generic OS actions retired

    def __init__(self):
        self.hostname = socket.gethostname()
        self.os_name = f"{platform.system()} {platform.release()}".strip()
        self.cached_cpu_percent: float = 0.0
        
        # Start background continuous CPU sampler
        self._start_cpu_sampler()

    def _start_cpu_sampler(self):
        try:
            psutil.cpu_percent(interval=None) # Initialize baseline
        except Exception:
            pass

        def _cpu_worker():
            while True:
                try:
                    pct = psutil.cpu_percent(interval=1.0)
                    self.cached_cpu_percent = round(pct, 1)
                    time.sleep(0.5)
                except Exception:
                    time.sleep(1.0)

        t = threading.Thread(target=_cpu_worker, daemon=True)
        t.start()

    # -------------------------------------------------------------------------
    # System Telemetry
    # -------------------------------------------------------------------------
    def get_telemetry(self) -> Dict[str, Any]:
        """
        Retrieves live host PC hardware and system telemetry from genuine OS APIs.
        """
        try:
            # 1. CPU Usage
            if self.cached_cpu_percent > 0.0:
                cpu_pct = self.cached_cpu_percent
            else:
                cpu_pct = round(psutil.cpu_percent(interval=0.1), 1)
            
            cpu_count_logical = psutil.cpu_count(logical=True) or 1
            cpu_count_physical = psutil.cpu_count(logical=False) or cpu_count_logical

            # 2. RAM
            vm = psutil.virtual_memory()
            ram_total_gb = round(vm.total / (1024 ** 3), 1)
            ram_used_gb = round(vm.used / (1024 ** 3), 1)
            ram_free_gb = round(vm.available / (1024 ** 3), 1)
            ram_pct = vm.percent

            # 3. Storage (Main System Drive C:)
            try:
                du = psutil.disk_usage('C:') if sys.platform == 'win32' else psutil.disk_usage('/')
                disk_total_gb = round(du.total / (1024 ** 3), 1)
                disk_used_gb = round(du.used / (1024 ** 3), 1)
                disk_free_gb = round(du.free / (1024 ** 3), 1)
                disk_pct = du.percent
                
                if disk_total_gb >= 900:
                    disk_used_str = f"{disk_used_gb / 1024:.1f} TB" if disk_used_gb >= 1024 else f"{disk_used_gb:.0f} GB"
                    disk_total_str = f"{disk_total_gb / 1024:.1f} TB"
                else:
                    disk_used_str = f"{disk_used_gb} GB"
                    disk_total_str = f"{disk_total_gb} GB"
                disk_alloc_str = f"{disk_used_str} / {disk_total_str}"
            except Exception:
                disk_total_gb, disk_used_gb, disk_free_gb, disk_pct = 0, 0, 0, 0
                disk_alloc_str = "Unavailable"

            # 4. System Uptime
            boot_time = psutil.boot_time()
            uptime_sec = int(time.time() - boot_time)
            uptime_h = uptime_sec // 3600
            uptime_m = (uptime_sec % 3600) // 60
            if uptime_h >= 24:
                uptime_days = uptime_h // 24
                uptime_rem_h = uptime_h % 24
                uptime_str = f"{uptime_days}d {uptime_rem_h}h {uptime_m}m"
            else:
                uptime_str = f"{uptime_h}h {uptime_m}m"

            # 5. Battery Status
            bat = psutil.sensors_battery()
            if bat:
                bat_pct = f"{int(bat.percent)}%"
                bat_charging = bool(bat.power_plugged)
                bat_str = f"{bat_pct} {'(Charging ⚡)' if bat_charging else ''}".strip()
            else:
                bat_pct = "100%"
                bat_charging = True
                bat_str = "AC Desktop Power"

            return {
                "success": True,
                "status": "ONLINE",
                "connected": True,
                "hostname": self.hostname,
                "os": self.os_name,
                "architecture": platform.machine(),
                "processor": platform.processor() or "x86_64 Host Processor",
                "cpu": {
                    "percent": cpu_pct,
                    "cores_logical": cpu_count_logical,
                    "cores_physical": cpu_count_physical
                },
                "ram": {
                    "total_gb": ram_total_gb,
                    "used_gb": ram_used_gb,
                    "free_gb": ram_free_gb,
                    "percent": ram_pct,
                    "display": f"{ram_used_gb} GB / {ram_total_gb} GB ({ram_pct}%)"
                },
                "storage": {
                    "total_gb": disk_total_gb,
                    "used_gb": disk_used_gb,
                    "free_gb": disk_free_gb,
                    "percent": disk_pct,
                    "display": disk_alloc_str
                },
                "uptime": {
                    "seconds": uptime_sec,
                    "display": uptime_str
                },
                "battery": {
                    "percent": bat_pct,
                    "charging": bat_charging,
                    "display": bat_str
                },
                "timestamp": int(time.time() * 1000)
            }
        except Exception as e:
            return {
                "success": False,
                "status": "OFFLINE",
                "connected": False,
                "error": str(e),
                "hostname": self.hostname,
                "os": self.os_name,
                "cpu": {"percent": 0},
                "ram": {"display": "--", "percent": 0},
                "storage": {"display": "--", "percent": 0},
                "uptime": {"display": "--"},
                "battery": {"display": "--"}
            }

    # -------------------------------------------------------------------------
    # Audio Endpoint & Direct Volume Control / Verification
    # -------------------------------------------------------------------------
    def _get_audio_endpoint(self):
        """
        Retrieves the Windows default speaker IAudioEndpointVolume interface.
        """
        if not PYCAW_AVAILABLE or sys.platform != 'win32':
            return None
        try:
            comtypes.CoInitialize()
            speakers = AudioUtilities.GetSpeakers()
            if speakers and hasattr(speakers, 'EndpointVolume'):
                return speakers.EndpointVolume
        except Exception as e:
            print(f"[NEXUS PC] Audio endpoint init warning: {e}")
        return None

    def _trigger_audio_osd(self, action: str):
        """[DECOMMISSIONED - SUB-PHASE 1.5] Virtual key events disabled."""
        pass

    def _control_audio(self, action: str) -> Dict[str, Any]:
        """[DECOMMISSIONED - SUB-PHASE 1.5] Volume manipulation disabled."""
        return {
            "success": False,
            "verified": False,
            "status": "decommissioned",
            "action": action,
            "error": "Audio and volume manipulation have been permanently decommissioned for security.",
            "code": 410
        }

    # -------------------------------------------------------------------------
    # PC Control Actions
    # -------------------------------------------------------------------------
    def execute_action(self, action_name: str) -> Dict[str, Any]:
        """
        [DECOMMISSIONED - SUB-PHASE 1.5]
        Generic PC control actions have been permanently decommissioned.
        Fails closed without executing any OS, shell, or desktop manipulations.
        """
        action = (action_name or "").lower().strip()
        print(f"[NEXUS PC] REJECTED action='{action}' reason='decommissioned'")
        return {
            "success": False,
            "verified": False,
            "status": "decommissioned",
            "action": action,
            "error": f"PC control action '{action}' has been permanently decommissioned as part of NEXUS defensive security hardening. OS manipulation and automation are retired in favor of NEXUS Shield defensive protection.",
            "code": 410
        }

    # -------------------------------------------------------------------------
    # Screenshot Capture
    # -------------------------------------------------------------------------
    def capture_screenshot(self) -> Dict[str, Any]:
        """
        [DECOMMISSIONED - SUB-PHASE 1.5]
        Desktop screen capture has been permanently decommissioned for security and privacy.
        """
        print("[NEXUS PC] REJECTED screenshot reason='decommissioned'")
        return {
            "success": False,
            "verified": False,
            "status": "decommissioned",
            "action": "screenshot",
            "error": "Desktop screen surveillance/capture has been permanently decommissioned for security and privacy.",
            "code": 410
        }

    # -------------------------------------------------------------------------
    # Server-Side Application Registry & Verification
    # -------------------------------------------------------------------------
    @staticmethod
    def _find_chrome() -> Optional[str]:
        """
        Locates the genuine Google Chrome executable on Windows without assuming it's in PATH.
        """
        candidates = [
            r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
            os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
            os.path.expandvars(r'%PROGRAMFILES%\Google\Chrome\Application\chrome.exe'),
            os.path.expandvars(r'%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe'),
        ]
        for c in candidates:
            if os.path.isfile(c):
                return c
        
        # Try Windows registry
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe') as key:
                    val, _ = winreg.QueryValueEx(key, '')
                    if os.path.isfile(val):
                        return val
            except Exception:
                pass

        return shutil.which('chrome.exe')

    @staticmethod
    def _find_windows_terminal() -> Optional[str]:
        """
        Locates Windows Terminal (wt.exe).
        """
        which_wt = shutil.which('wt.exe')
        if which_wt and os.path.isfile(which_wt):
            return which_wt
        candidate = os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe')
        if os.path.isfile(candidate):
            return candidate
        return None

    @staticmethod
    def _get_process_pids(proc_names: List[str]) -> Set[int]:
        """
        Collects currently running process IDs for a list of process names.
        """
        names_lower = [n.lower() for n in proc_names]
        pids = set()
        for p in psutil.process_iter(['pid', 'name']):
            try:
                pname = (p.info['name'] or '').lower()
                if any(t in pname for t in names_lower):
                    pids.add(p.info['pid'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return pids

    def _verify_app_process(self, proc_names: List[str], pre_pids: Set[int], timeout: float = 2.5) -> bool:
        """
        Polls psutil to verify that the target application process is active or newly spawned.
        """
        names_lower = [n.lower() for n in proc_names]
        deadline = time.time() + timeout
        while time.time() < deadline:
            for p in psutil.process_iter(['pid', 'name']):
                try:
                    pname = (p.info['name'] or '').lower()
                    pid = p.info['pid']
                    if any(t in pname for t in names_lower):
                        # If a process with this name exists, verification succeeds
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            time.sleep(0.15)
        return False

    def open_app(self, app_name: str) -> Dict[str, Any]:
        """
        [DECOMMISSIONED - SUB-PHASE 1.5]
        Application launching has been permanently decommissioned.
        Generic binary execution is disabled in favor of NEXUS Shield.
        """
        key = (app_name or "").lower().strip()
        print(f"[NEXUS PC] REJECTED open_app='{key}' reason='decommissioned'")
        return {
            "success": False,
            "verified": False,
            "status": "decommissioned",
            "app": key,
            "error": f"Application launching for '{app_name}' has been permanently decommissioned. Generic binary execution is disabled in favor of NEXUS Shield.",
            "code": 410
        }

    def get_allowlisted_apps(self) -> List[Dict[str, str]]:
        """
        [DECOMMISSIONED - SUB-PHASE 1.5]
        No applications are allowlisted for generic remote or AI launching.
        Returns empty list.
        """
        return []

    def get_processes(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Returns top active host processes sorted by memory usage without exposing sensitive command lines.
        """
        procs = []
        for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_percent', 'memory_info']):
            try:
                info = p.info
                mem_mb = round(info['memory_info'].rss / (1024 * 1024), 1) if info.get('memory_info') else 0
                procs.append({
                    "pid": info['pid'],
                    "name": info['name'] or "Unknown",
                    "cpu_percent": info.get('cpu_percent') or 0.0,
                    "memory_mb": mem_mb,
                    "memory_percent": round(info.get('memory_percent') or 0.0, 1)
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
        
        procs.sort(key=lambda x: x["memory_mb"], reverse=True)
        return procs[:limit]


# Singleton instance
laptop_controller = LaptopController()
