"""
NEXUS Shield Phase 2: USB Device Monitoring.

Observes:
- USB device connections and disconnections (USB_INSERTED, USB_REMOVED)
- Device Name, Hardware IDs (VID, PID), and Manufacturer
- Storage vs Non-Storage classification (USBSTOR vs HID/Hub)
- Informational trust classification ("TRUSTED", "UNKNOWN", "REVOKED")
- Strict Privacy & Read-Only Safety:
  - NO blocking of USB devices at OS driver level
  - NO mounting or unmounting
  - NO file inspection or content access
  - Deterministic pseudonymized device identity (no raw serial numbers exposed)
"""

import hashlib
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

from .events import SecurityEvent, EventType, EventSeverity, UsbDeviceRecord
from .models import _format_iso_utc
from .trusted_devices import generate_pseudonymized_device_id, trusted_device_manager

logger = logging.getLogger("nexus.shield.usb")

Tuple_VID_PID = Tuple[Optional[str], Optional[str]]


def _clean_device_desc(desc: str) -> str:
    """Removes INF resource tokens from Windows DeviceDesc strings."""
    if not desc:
        return "USB Device"
    if ";" in desc:
        desc = desc.split(";")[-1]
    return desc.strip() or "USB Device"


def _extract_vid_pid(device_id: str) -> Tuple_VID_PID:
    """Extracts (VID, PID) hex codes from hardware device string."""
    vid = None
    pid = None
    m_vid = re.search(r"VID_([0-9A-Fa-f]{4})", device_id, re.IGNORECASE)
    if m_vid:
        vid = m_vid.group(1).upper()
    m_pid = re.search(r"PID_([0-9A-Fa-f]{4})", device_id, re.IGNORECASE)
    if m_pid:
        pid = m_pid.group(1).upper()
    return vid, pid


class UsbMonitor:
    """Read-only observer for USB device insertions and removals with privacy preservation."""

    def __init__(self, initial_warmup: bool = True):
        # Key: pseudonymized_id -> UsbDeviceRecord
        self._known_devices: Dict[str, UsbDeviceRecord] = {}
        self._trusted_ids: Set[str] = set()
        self._initialized = False

        if initial_warmup and winreg is not None:
            self._warmup_baseline()

    def set_trusted_devices(self, device_ids: List[str]) -> None:
        """Sets known trusted device IDs (for classification only; no enforcement)."""
        self._trusted_ids = set(device_ids)

    def _collect_from_registry(self) -> Dict[str, UsbDeviceRecord]:
        """Fast read-only query of USB devices via Enum registry keys."""
        records: Dict[str, UsbDeviceRecord] = {}
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""

        if winreg is None:
            return records

        keys_to_check = [
            (r"SYSTEM\CurrentControlSet\Enum\USB", "USB"),
            (r"SYSTEM\CurrentControlSet\Enum\USBSTOR", "USBSTOR")
        ]

        for subpath, class_label in keys_to_check:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_READ) as root:
                    count = winreg.QueryInfoKey(root)[0]
                    for i in range(count):
                        sub_name = winreg.EnumKey(root, i)
                        try:
                            with winreg.OpenKey(root, sub_name, 0, winreg.KEY_READ) as sub_k:
                                inst_count = winreg.QueryInfoKey(sub_k)[0]
                                for j in range(inst_count):
                                    inst_name = winreg.EnumKey(sub_k, j)
                                    try:
                                        with winreg.OpenKey(sub_k, inst_name, 0, winreg.KEY_READ) as inst_k:
                                            # Check ConfigFlags
                                            try:
                                                cfg_flags, _ = winreg.QueryValueEx(inst_k, "ConfigFlags")
                                                if isinstance(cfg_flags, int) and (cfg_flags & 0x40):
                                                    continue
                                            except Exception:
                                                pass

                                            full_id = f"USB\\{sub_name}\\{inst_name}"
                                            raw_name = ""
                                            for v in ["FriendlyName", "DeviceDesc"]:
                                                try:
                                                    val, _ = winreg.QueryValueEx(inst_k, v)
                                                    if val:
                                                        raw_name = str(val)
                                                        break
                                                except Exception:
                                                    pass

                                            name = _clean_device_desc(raw_name)
                                            mfg = None
                                            try:
                                                val, _ = winreg.QueryValueEx(inst_k, "Mfg")
                                                mfg = _clean_device_desc(str(val))
                                            except Exception:
                                                pass

                                            service = ""
                                            try:
                                                service, _ = winreg.QueryValueEx(inst_k, "Service")
                                                service = str(service).lower()
                                            except Exception:
                                                pass

                                            vid, pid = _extract_vid_pid(full_id)
                                            is_storage = (
                                                class_label == "USBSTOR" or
                                                "usbstor" in service or
                                                "disk" in service
                                            )

                                            # Pseudonymize device identity for privacy
                                            pseudo_id = generate_pseudonymized_device_id(full_id, vid, pid)

                                            # Determine trust classification
                                            trust_level = "UNKNOWN"
                                            if trusted_device_manager is not None:
                                                try:
                                                    trust_level = trusted_device_manager.get_device_trust_level(pseudo_id)
                                                except Exception:
                                                    trust_level = "UNKNOWN"
                                            if trust_level == "UNKNOWN" and (full_id in self._trusted_ids or pseudo_id in self._trusted_ids):
                                                trust_level = "TRUSTED"

                                            records[pseudo_id] = UsbDeviceRecord(
                                                device_id=pseudo_id,
                                                name=name,
                                                pnp_class="DiskDrive" if is_storage else "USBDevice",
                                                vendor_id=vid,
                                                product_id=pid,
                                                manufacturer=mfg,
                                                is_storage=is_storage,
                                                trusted_status=trust_level,
                                                first_seen=now_iso,
                                                last_seen=now_iso
                                            )
                                    except Exception:
                                        continue
                        except Exception:
                            continue
            except Exception as e:
                logger.debug(f"Error querying USB registry key {subpath}: {e}")

        return records

    def _warmup_baseline(self) -> None:
        """Captures existing USB devices on startup without emitting false insert events."""
        current = self._collect_from_registry()
        self._known_devices = current
        self._initialized = True
        logger.info(f"UsbMonitor initialized with {len(self._known_devices)} connected USB devices.")

    def tick(self, mock_devices: Optional[Dict[str, UsbDeviceRecord]] = None) -> List[SecurityEvent]:
        """
        Polls USB state, compares with known devices, and emits USB_INSERTED or USB_REMOVED events.
        """
        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)
        current = mock_devices if mock_devices is not None else self._collect_from_registry()

        if not self._initialized:
            self._known_devices = current
            self._initialized = True
            return []

        current_ids = set(current.keys())
        known_ids = set(self._known_devices.keys())

        inserted_ids = current_ids - known_ids
        removed_ids = known_ids - current_ids

        # 1. Device Connected (USB_INSERTED)
        for dev_id in inserted_ids:
            rec = current[dev_id]
            self._known_devices[dev_id] = rec

            vid_pid_str = f" [VID: {rec.vendor_id} | PID: {rec.product_id}]" if rec.vendor_id else ""
            type_str = "USB Mass Storage" if rec.is_storage else "USB Device"

            # Determine severity based on trust level
            if rec.trusted_status == "REVOKED":
                sev = EventSeverity.MEDIUM
            elif rec.trusted_status == "TRUSTED":
                sev = EventSeverity.INFO
            else:
                sev = EventSeverity.LOW

            evt = SecurityEvent.create(
                event_type=EventType.USB_INSERTED,
                title=f"USB Connected: {rec.name}",
                description=f"{type_str} '{rec.name}'{vid_pid_str} was connected to the system. Classification: {rec.trusted_status}.",
                source="usb_monitor",
                severity=sev,
                subject=rec.name,
                metadata={
                    "device_id": rec.device_id,
                    "name": rec.name,
                    "vendor_id": rec.vendor_id,
                    "product_id": rec.product_id,
                    "is_storage": rec.is_storage,
                    "trusted_status": rec.trusted_status,
                },
                evidence={
                    "device_id": rec.device_id,
                    "pnp_class": rec.pnp_class,
                    "manufacturer": rec.manufacturer,
                    "detected_at": _format_iso_utc(now_utc),
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 2. Device Disconnected (USB_REMOVED)
        for dev_id in removed_ids:
            old_rec = self._known_devices.pop(dev_id)
            evt = SecurityEvent.create(
                event_type=EventType.USB_REMOVED,
                title=f"USB Disconnected: {old_rec.name}",
                description=f"USB device '{old_rec.name}' was disconnected from the system.",
                source="usb_monitor",
                severity=EventSeverity.INFO,
                subject=old_rec.name,
                metadata={
                    "device_id": old_rec.device_id,
                    "name": old_rec.name,
                    "is_storage": old_rec.is_storage,
                },
                evidence={
                    "device_id": old_rec.device_id,
                    "disconnected_at": _format_iso_utc(now_utc)
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        return events

    def get_devices(self) -> List[UsbDeviceRecord]:
        """Returns all currently connected USB devices."""
        devs = list(self._known_devices.values())
        devs.sort(key=lambda x: (not x.is_storage, x.name.lower()))
        return devs
