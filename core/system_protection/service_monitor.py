"""
NEXUS Shield Phase 2: Windows Service Persistence Monitoring.

Observes:
- Active Windows Services inventory via direct in-process read of HKLM\\SYSTEM\\CurrentControlSet\\Services
- Service Name, Display Name, Start Type, Binary Executable Path, Service Type, Account Context
- Added (SERVICE_ADDED), Removed (SERVICE_REMOVED), and Changed (SERVICE_CHANGED) detection
- Strict Privacy & Security:
  - Zero subprocess overhead (pure in-process winreg querying)
  - Zero service modification (no start, stop, delete, restart, or configuration manipulation)
  - Honest permission handling for protected services
"""

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import winreg
except ImportError:
    winreg = None

from .events import SecurityEvent, EventType, EventSeverity, ServiceRecord
from .process_monitor import _get_file_publisher, _sanitize_cmdline
from .models import _format_iso_utc, _redact_user_path

logger = logging.getLogger("nexus.shield.services")

START_TYPE_MAP = {
    0: "Boot",
    1: "System",
    2: "Automatic",
    3: "Manual",
    4: "Disabled"
}

SERVICE_TYPE_MAP = {
    1: "Kernel Driver",
    2: "File System Driver",
    16: "Win32 Own Process",
    32: "Win32 Share Process",
    256: "Interactive Process",
}


def _clean_image_path(raw_path: Optional[str]) -> Optional[str]:
    """Cleans image path by unquoting and stripping CLI flags."""
    if not raw_path:
        return None
    trimmed = raw_path.strip()
    m_quoted = re.match(r'^"([^"]+)"', trimmed)
    if m_quoted:
        return m_quoted.group(1)
    parts = trimmed.split(" ")
    accum = ""
    for part in parts:
        accum = f"{accum} {part}".strip() if accum else part
        if os.path.isfile(accum):
            return accum
    return trimmed.split(" ")[0]


class ServiceMonitor:
    """Read-only observer for Windows Services inventory and configuration changes."""

    SERVICES_KEY_PATH = r"SYSTEM\CurrentControlSet\Services"

    def __init__(self, initial_warmup: bool = True):
        # Key: service_name.lower() -> ServiceRecord
        self._baseline: Dict[str, ServiceRecord] = {}
        self._status = "UNINITIALIZED"
        self._error_message: Optional[str] = None
        self._initialized = False

        if initial_warmup and winreg is not None:
            self._warmup_baseline()

    def _query_services_registry(self) -> Dict[str, Dict[str, Any]]:
        """Reads service definitions directly from Windows registry."""
        results: Dict[str, Dict[str, Any]] = {}
        if winreg is None:
            self._status = "UNAVAILABLE"
            return results

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, self.SERVICES_KEY_PATH, 0, winreg.KEY_READ) as root:
                count = winreg.QueryInfoKey(root)[0]
                for i in range(count):
                    try:
                        svc_name = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, svc_name, 0, winreg.KEY_READ) as svc_k:
                            val_count = winreg.QueryInfoKey(svc_k)[1]
                            data: Dict[str, Any] = {}
                            for j in range(val_count):
                                v_name, v_val, _ = winreg.EnumValue(svc_k, j)
                                if v_name in ("DisplayName", "ImagePath", "Start", "Type", "ObjectName", "Description"):
                                    data[v_name] = v_val
                            results[svc_name] = data
                    except (PermissionError, FileNotFoundError):
                        continue
                    except Exception:
                        continue
            self._status = "VERIFIED_ON_WINDOWS"
            self._error_message = None
        except Exception as e:
            self._status = "COLLECTION_ERROR"
            self._error_message = str(e)
            logger.debug(f"Error querying Windows services registry: {e}")

        return results

    def collect_current_state(
        self,
        mock_services_dict: Optional[Dict[str, Dict[str, Any]]] = None
    ) -> Dict[str, ServiceRecord]:
        """Normalizes Windows service data into ServiceRecords."""
        raw_data = mock_services_dict if mock_services_dict is not None else self._query_services_registry()
        records: Dict[str, ServiceRecord] = {}
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""

        for svc_name, attrs in raw_data.items():
            key = svc_name.lower()
            disp_name = str(attrs.get("DisplayName") or svc_name)
            # Remove DLL resource specifiers like @...dll,-100
            if disp_name.startswith("@") and ";" in disp_name:
                disp_name = disp_name.split(";")[-1]

            image_path_raw = attrs.get("ImagePath")
            binpath = str(image_path_raw) if image_path_raw else None
            clean_exe = _clean_image_path(binpath)

            start_val = attrs.get("Start", 3)
            start_str = START_TYPE_MAP.get(start_val, f"Type_{start_val}")

            type_val = attrs.get("Type", 16)
            type_str = SERVICE_TYPE_MAP.get(type_val, f"Type_{type_val}")

            account = attrs.get("ObjectName")
            account_str = str(account) if account else "LocalSystem"

            publisher = "Unknown publisher"
            if clean_exe:
                publisher = _get_file_publisher(clean_exe)

            records[key] = ServiceRecord(
                name=svc_name,
                display_name=disp_name,
                status="Configured",
                start_type=start_str,
                binpath=binpath,
                service_type=type_str,
                account=account_str,
                publisher=publisher,
                status_detail="Active",
                first_seen=now_iso
            )

        return records

    def _warmup_baseline(self) -> None:
        """Captures initial services snapshot without emitting events."""
        current = self.collect_current_state()
        for k, v in current.items():
            v.status_detail = "Baseline"
            self._baseline[k] = v
        self._initialized = True
        logger.info(f"ServiceMonitor initialized with {len(self._baseline)} services.")

    def tick(
        self,
        mock_raw_data: Optional[Dict[str, Dict[str, Any]]] = None,
        mock_state: Optional[Dict[str, ServiceRecord]] = None
    ) -> List[SecurityEvent]:
        """
        Polls Windows services, detects added, removed, or modified services,
        and returns new SecurityEvents.
        """
        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)

        if mock_state is not None:
            current = mock_state
            self._status = "VERIFIED_WITH_MOCKS_ONLY"
        else:
            current = self.collect_current_state(mock_services_dict=mock_raw_data)

        if not self._initialized:
            for k, v in current.items():
                v.status_detail = "Baseline"
                self._baseline[k] = v
            self._initialized = True
            return []

        current_keys = set(current.keys())
        baseline_keys = set(self._baseline.keys())

        added_keys = current_keys - baseline_keys
        removed_keys = baseline_keys - current_keys
        common_keys = current_keys & baseline_keys

        # 1. Added Services (SERVICE_ADDED)
        for key in added_keys:
            rec = current[key]
            rec.status_detail = "Added since baseline"
            self._baseline[key] = rec

            evt = SecurityEvent.create(
                event_type=EventType.SERVICE_ADDED,
                title=f"Windows Service Registered: {rec.name}",
                description=f"New Windows service '{rec.name}' ({rec.display_name}) registered. Startup: {rec.start_type}. Image: {rec.binpath or 'N/A'}. Publisher: {rec.publisher}.",
                source="service_monitor",
                severity=EventSeverity.MEDIUM,
                subject=rec.name,
                metadata={
                    "name": rec.name,
                    "display_name": rec.display_name,
                    "binpath": rec.binpath,
                    "start_type": rec.start_type,
                    "account": rec.account,
                    "publisher": rec.publisher,
                },
                evidence={
                    "service_name": rec.name,
                    "binpath": rec.binpath,
                    "start_type": rec.start_type,
                    "detected_at": _format_iso_utc(now_utc),
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 2. Removed Services (SERVICE_REMOVED)
        for key in removed_keys:
            old_rec = self._baseline.pop(key)
            evt = SecurityEvent.create(
                event_type=EventType.SERVICE_REMOVED,
                title=f"Windows Service Removed: {old_rec.name}",
                description=f"Windows service '{old_rec.name}' ({old_rec.display_name}) was removed.",
                source="service_monitor",
                severity=EventSeverity.INFO,
                subject=old_rec.name,
                metadata={"name": old_rec.name, "display_name": old_rec.display_name},
                evidence={
                    "service_name": old_rec.name,
                    "removed_at": _format_iso_utc(now_utc)
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 3. Changed Services (SERVICE_CHANGED)
        for key in common_keys:
            cur = current[key]
            old = self._baseline[key]

            binpath_changed = (cur.binpath != old.binpath)
            start_changed = (cur.start_type != old.start_type)
            account_changed = (cur.account != old.account)

            if binpath_changed or start_changed or account_changed:
                cur.status_detail = "Modified since baseline"
                self._baseline[key] = cur

                changes = []
                if binpath_changed:
                    changes.append(f"binary: '{old.binpath}' -> '{cur.binpath}'")
                if start_changed:
                    changes.append(f"start_type: {old.start_type} -> {cur.start_type}")
                if account_changed:
                    changes.append(f"account: {old.account} -> {cur.account}")

                change_desc = "; ".join(changes)
                sev = EventSeverity.HIGH if binpath_changed else EventSeverity.MEDIUM

                evt = SecurityEvent.create(
                    event_type=EventType.SERVICE_CHANGED,
                    title=f"Windows Service Modified: {cur.name}",
                    description=f"Configuration changed for service '{cur.name}' ({change_desc}).",
                    source="service_monitor",
                    severity=sev,
                    subject=cur.name,
                    metadata={
                        "name": cur.name,
                        "binpath_changed": binpath_changed,
                        "start_changed": start_changed,
                        "account_changed": account_changed,
                    },
                    evidence={
                        "service_name": cur.name,
                        "changes": change_desc,
                        "previous_binpath": old.binpath,
                        "new_binpath": cur.binpath,
                        "detected_at": _format_iso_utc(now_utc),
                    },
                    timestamp_utc=now_utc
                )
                events.append(evt)

        return events

    def get_services(self, limit: int = 200) -> List[ServiceRecord]:
        """Returns snapshot of current tracked Windows services sorted by name."""
        services = list(self._baseline.values())
        services.sort(key=lambda x: (x.name.lower()))
        return services[:limit]

    def get_status_info(self) -> Dict[str, Any]:
        """Returns monitor health and registry accessibility status."""
        return {
            "status": self._status,
            "error_message": self._error_message,
            "services_count": len(self._baseline),
        }
