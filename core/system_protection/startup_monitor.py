"""
NEXUS Shield Phase 2: Startup Configuration Monitoring.

Observes:
- Registry auto-start keys: HKCU/HKLM Run and RunOnce
- Shell Startup directories (User and Common ProgramData)
- First-run baseline capture
- Added (STARTUP_ADDED), Removed (STARTUP_REMOVED), and Changed (STARTUP_CHANGED) detection
- Strictly read-only: ZERO registry writes, ZERO file manipulation
"""

import glob
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import winreg
except ImportError:
    winreg = None

from .events import SecurityEvent, EventType, EventSeverity, StartupRecord
from .process_monitor import _get_file_publisher
from .models import _redact_user_path, _format_iso_utc

logger = logging.getLogger("nexus.shield.startup")


def _extract_executable_from_command(command: str) -> Optional[str]:
    """Extracts first valid executable path from a startup command string."""
    if not command:
        return None
    trimmed = command.strip()
    # Check if quoted: "C:\path\to\app.exe" /arg
    m_quoted = re.match(r'^"([^"]+)"', trimmed)
    if m_quoted:
        p = m_quoted.group(1)
        if os.path.isfile(p):
            return p
    # Unquoted
    parts = trimmed.split(" ")
    accum = ""
    for part in parts:
        accum = f"{accum} {part}".strip() if accum else part
        if os.path.isfile(accum):
            return accum
    return None


class StartupMonitor:
    """Read-only observer for Windows auto-start configurations and baseline drift."""

    REGISTRY_TARGETS = [
        ("HKCU", winreg.HKEY_CURRENT_USER if winreg else 0, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE if winreg else 0, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE if winreg else 0, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
        ("HKCU", winreg.HKEY_CURRENT_USER if winreg else 0, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE if winreg else 0, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE if winreg else 0, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce"),
    ]

    def __init__(self, initial_warmup: bool = True):
        # Key: (source_location, name) -> StartupRecord
        self._baseline: Dict[Tuple[str, str], StartupRecord] = {}
        self._initialized = False

        if initial_warmup and winreg is not None:
            self._warmup_baseline()

    def _get_startup_folders(self) -> List[Tuple[str, str]]:
        """Returns tuple of (Folder Label, Directory Path)."""
        folders = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            user_startup = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
            if os.path.isdir(user_startup):
                folders.append(("User Startup Folder", user_startup))

        progdata = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        common_startup = os.path.join(progdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
        if os.path.isdir(common_startup):
            folders.append(("Common Startup Folder", common_startup))

        return folders

    def collect_current_state(self) -> Dict[Tuple[str, str], StartupRecord]:
        """Reads all auto-start locations and returns mapped records."""
        records: Dict[Tuple[str, str], StartupRecord] = {}
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""

        # 1. Read Registry Keys
        if winreg is not None:
            for hive_name, root_key, subkey in self.REGISTRY_TARGETS:
                location_label = f"{hive_name}\\{subkey}"
                try:
                    with winreg.OpenKey(root_key, subkey, 0, winreg.KEY_READ) as k:
                        count = winreg.QueryInfoKey(k)[1]
                        for idx in range(count):
                            try:
                                name, cmd, _ = winreg.EnumValue(k, idx)
                                if not name or not cmd:
                                    continue
                                exe = _extract_executable_from_command(str(cmd))
                                pub = _get_file_publisher(exe) if exe else "Unknown publisher"

                                key_tuple = (location_label, str(name))
                                records[key_tuple] = StartupRecord(
                                    name=str(name),
                                    source_location=location_label,
                                    command=str(cmd),
                                    executable=exe,
                                    publisher=pub,
                                    status="Active",
                                    first_seen=now_iso
                                )
                            except Exception:
                                continue
                except (FileNotFoundError, PermissionError):
                    continue
                except Exception as e:
                    logger.debug(f"Error querying registry {location_label}: {e}")

        # 2. Read Startup Directories
        for folder_label, folder_path in self._get_startup_folders():
            try:
                for entry in os.listdir(folder_path):
                    full_p = os.path.join(folder_path, entry)
                    if os.path.isfile(full_p) and not entry.lower().endswith(".ini"):
                        exe = _extract_executable_from_command(full_p) or full_p
                        pub = _get_file_publisher(exe)
                        key_tuple = (folder_label, entry)
                        records[key_tuple] = StartupRecord(
                            name=entry,
                            source_location=folder_label,
                            command=full_p,
                            executable=exe,
                            publisher=pub,
                            status="Active",
                            first_seen=now_iso
                        )
            except Exception as e:
                logger.debug(f"Error reading startup folder {folder_path}: {e}")

        return records

    def _warmup_baseline(self) -> None:
        """Establishes baseline snapshot without emitting events."""
        current = self.collect_current_state()
        for k, v in current.items():
            v.status = "Baseline"
            self._baseline[k] = v
        self._initialized = True
        logger.info(f"StartupMonitor initialized with {len(self._baseline)} baseline entries.")

    def tick(self, mock_state: Optional[Dict[Tuple[str, str], StartupRecord]] = None) -> List[SecurityEvent]:
        """
        Compares current startup items vs baseline and emits STARTUP_ADDED,
        STARTUP_REMOVED, or STARTUP_CHANGED.
        """
        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)
        current = mock_state if mock_state is not None else self.collect_current_state()

        if not self._initialized:
            # First tick creates baseline
            for k, v in current.items():
                v.status = "Baseline"
                self._baseline[k] = v
            self._initialized = True
            return []

        current_keys = set(current.keys())
        baseline_keys = set(self._baseline.keys())

        added_keys = current_keys - baseline_keys
        removed_keys = baseline_keys - current_keys
        common_keys = current_keys & baseline_keys

        # 1. Added Entries (STARTUP_ADDED)
        for key in added_keys:
            rec = current[key]
            rec.status = "Added since baseline"
            self._baseline[key] = rec

            evt = SecurityEvent.create(
                event_type=EventType.STARTUP_ADDED,
                title=f"Startup Entry Added: {rec.name}",
                description=f"New startup item '{rec.name}' detected in '{rec.source_location}'. Command: '{rec.command}'. Publisher: {rec.publisher}",
                source="startup_monitor",
                severity=EventSeverity.MEDIUM,
                subject=rec.name,
                metadata={
                    "name": rec.name,
                    "source_location": rec.source_location,
                    "command": rec.command,
                    "executable": rec.executable,
                    "publisher": rec.publisher,
                },
                evidence={
                    "source": rec.source_location,
                    "command": rec.command,
                    "detected_at": _format_iso_utc(now_utc),
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 2. Removed Entries (STARTUP_REMOVED)
        for key in removed_keys:
            old_rec = self._baseline.pop(key)
            evt = SecurityEvent.create(
                event_type=EventType.STARTUP_REMOVED,
                title=f"Startup Entry Removed: {old_rec.name}",
                description=f"Startup item '{old_rec.name}' was removed from '{old_rec.source_location}'.",
                source="startup_monitor",
                severity=EventSeverity.INFO,
                subject=old_rec.name,
                metadata={"name": old_rec.name, "source_location": old_rec.source_location},
                evidence={"removed_from": old_rec.source_location, "detected_at": _format_iso_utc(now_utc)},
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 3. Changed Entries (STARTUP_CHANGED)
        for key in common_keys:
            cur_rec = current[key]
            old_rec = self._baseline[key]
            if cur_rec.command != old_rec.command:
                cur_rec.status = "Modified since baseline"
                self._baseline[key] = cur_rec

                evt = SecurityEvent.create(
                    event_type=EventType.STARTUP_CHANGED,
                    title=f"Startup Command Altered: {cur_rec.name}",
                    description=f"Startup command for '{cur_rec.name}' changed from '{old_rec.command}' to '{cur_rec.command}'.",
                    source="startup_monitor",
                    severity=EventSeverity.MEDIUM,
                    subject=cur_rec.name,
                    metadata={
                        "name": cur_rec.name,
                        "source_location": cur_rec.source_location,
                        "old_command": old_rec.command,
                        "new_command": cur_rec.command,
                    },
                    evidence={
                        "source": cur_rec.source_location,
                        "previous_command": old_rec.command,
                        "new_command": cur_rec.command,
                        "detected_at": _format_iso_utc(now_utc),
                    },
                    timestamp_utc=now_utc
                )
                events.append(evt)

        return events

    def get_startup_entries(self) -> List[StartupRecord]:
        """Returns all currently tracked startup entries."""
        entries = list(self._baseline.values())
        entries.sort(key=lambda x: (x.source_location, x.name.lower()))
        return entries
