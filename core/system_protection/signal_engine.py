"""
NEXUS Shield Phase 3: Security Signal Extraction Engine.

Inspects raw Phase 2 SecurityEvent instances and Phase 1 SecuritySnapshot data,
translating low-level telemetry into canonical, weighted SecuritySignal objects.

Applies:
- Strict evidence-based signal weights
- Neutral, non-alarmist descriptions
- Known-safe suppression for verified Windows / Program Files binaries
- Bounded processing with zero external network or LLM calls
"""

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .events import SecurityEvent, EventType
from .models import SecuritySnapshot, _redact_user_path
from .threat_models import SecuritySignal, SignalType

logger = logging.getLogger("nexus.shield.signals")


class SignalEngine:
    """Deterministic extractor of security signals from events and posture snapshots."""

    # Standardized signal weights
    WEIGHTS = {
        SignalType.UNSIGNED_PROCESS: 10,
        SignalType.UNKNOWN_PUBLISHER: 8,
        SignalType.TEMP_PATH_EXECUTION: 15,
        SignalType.DOWNLOADS_EXECUTION: 8,
        SignalType.UNUSUAL_PARENT_PROCESS: 15,
        SignalType.HASH_CHANGED: 20,
        SignalType.NEW_STARTUP_ENTRY: 20,
        SignalType.STARTUP_TARGET_CHANGED: 15,
        SignalType.NEW_SCHEDULED_TASK: 15,
        SignalType.SCHEDULED_TASK_MODIFIED: 15,
        SignalType.NEW_SERVICE_REGISTERED: 15,
        SignalType.SERVICE_TARGET_MODIFIED: 20,
        SignalType.UNKNOWN_USB_INSERTED: 5,
        SignalType.REVOKED_USB_CONNECTED: 20,
        SignalType.REMOVABLE_MEDIA_EXECUTION: 12,
        SignalType.REPEATED_LOGIN_FAILURES: 25,
        SignalType.ACCOUNT_LOCKED_OUT: 20,
        SignalType.SUSPICIOUS_SESSION_UNLOCK: 15,
        SignalType.COLLECTOR_HEALTH_WARNING: 5,
        SignalType.DEFENDER_RTP_DISABLED: 25,
        SignalType.DEFENDER_AV_DISABLED: 25,
        SignalType.DEFENDER_BEHAVIOR_MON_DISABLED: 20,
        SignalType.DEFENDER_SEVERE_THREAT: 40,
        SignalType.FIREWALL_DEGRADED: 15,
        SignalType.SECURITY_POSTURE_DEGRADED: 20,
    }

    # Parent anomaly indicators
    OFFICE_PARENTS = {"winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe"}
    SUSPICIOUS_CHILDREN = {"powershell.exe", "cmd.exe", "cscript.exe", "wscript.exe", "mshta.exe"}
    BROWSER_PARENTS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"}

    def __init__(self):
        pass

    # -------------------------------------------------------------------------
    # 1. KNOWN-SAFE SUPPRESSION CHECK (Section 27)
    # -------------------------------------------------------------------------
    @staticmethod
    def _resolve_valid_env_root(var_name: str) -> Optional[str]:
        raw = (os.environ.get(var_name) or "").strip()
        if not raw or not re.match(r"^[a-zA-Z]:\\", raw):
            return None
        if ".." in raw.replace("/", "\\").split("\\"):
            return None
        if os.path.islink(raw):
            return None
        return os.path.normcase(os.path.abspath(raw))

    @staticmethod
    def _is_contained_in(root_norm: str, target_norm: str) -> bool:
        try:
            return os.path.commonpath([root_norm, target_norm]) == root_norm
        except ValueError:
            return False

    @staticmethod
    def _has_symlink_component(path_str: str) -> bool:
        try:
            cur = os.path.abspath(path_str)
            while True:
                if os.path.islink(cur):
                    return True
                parent = os.path.dirname(cur)
                if not parent or parent == cur:
                    break
                cur = parent
        except OSError:
            return True
        return False

    def is_known_safe(self, name: str, exe_path: Optional[str], publisher: Optional[str], is_signed: bool) -> bool:
        """
        Conservatively suppresses verified Microsoft/OS or Program Files executables
        using separator-aware containment and strict metadata checks.
        Note: Metadata checks do not independently perform Authenticode verification.
        """
        if not exe_path or not isinstance(exe_path, str) or is_signed is not True:
            return False

        raw_path = exe_path.strip()
        if not re.match(r"^[a-zA-Z]:\\", raw_path):
            return False
        if ".." in raw_path.replace("/", "\\").split("\\"):
            return False
        if self._has_symlink_component(raw_path):
            return False

        norm_exe = os.path.normcase(os.path.abspath(raw_path))
        pub_lower = (publisher or "").strip().lower()
        if not pub_lower or pub_lower == "unknown publisher":
            return False

        # 1. SystemRoot trusted OS subdirectories only (System32, SysWOW64, WinSxS)
        sys_root = self._resolve_valid_env_root("SystemRoot")
        if sys_root and self._is_contained_in(sys_root, norm_exe):
            rel = os.path.relpath(norm_exe, sys_root).lower()
            rel_parts = [p for p in rel.split(os.sep) if p]
            risky_dirs = {"temp", "appdata", "tasks", "tracing", "spool"}
            if any(part in risky_dirs for part in rel_parts):
                return False
            if rel_parts and rel_parts[0] in ("system32", "syswow64", "winsxs") and "microsoft" in pub_lower:
                return True
            return False

        # 2. Program Files roots with verified non-unknown publisher metadata
        for env_var in ("ProgramFiles", "ProgramFiles(x86)"):
            pf_root = self._resolve_valid_env_root(env_var)
            if pf_root and self._is_contained_in(pf_root, norm_exe):
                return True

        return False

    # -------------------------------------------------------------------------
    # 2. EXTRACT SIGNALS FROM PHASE 2 SECURITY EVENTS
    # -------------------------------------------------------------------------
    def extract_signals_from_event(self, event: SecurityEvent) -> List[SecuritySignal]:
        """Extracts zero or more SecuritySignal objects from a single Phase 2 SecurityEvent."""
        signals: List[SecuritySignal] = []
        ev_id = event.id
        ev_type = event.event_type
        meta = event.metadata or {}
        ts = event.timestamp_utc

        # Ignore events generated by NEXUS Shield defensive actions (Section 58, 59)
        if meta.get("origin") in ("nexus_shield", "nexus_policy_action") or getattr(event, "source", None) == "nexus_shield":
            return []

        # ---------------------------------------------------------------------
        # A. Process Events (PROCESS_STARTED)
        # ---------------------------------------------------------------------
        if ev_type == EventType.PROCESS_STARTED:
            name = (meta.get("name") or event.subject or "unknown.exe").strip()
            exe = meta.get("exe") or meta.get("path") or meta.get("exe_path") or (event.evidence or {}).get("exe_path")
            if not exe and event.subject and (":\\" in event.subject or ":/" in event.subject):
                exe = event.subject
            pub = meta.get("publisher")
            if not pub and meta.get("is_microsoft"):
                pub = "Microsoft Corporation"
            if not pub:
                pub = "Unknown publisher"

            signed_status = (meta.get("signed_status") or "").lower()
            if "is_signed" in meta:
                is_signed = bool(meta.get("is_signed"))
            else:
                is_signed = "signed" in signed_status and "unsigned" not in signed_status

            # Skip verified known-safe Windows binaries (Section 27)
            if self.is_known_safe(name, exe, pub, is_signed):
                return []

            subject_id = exe or name

            # 1. Unsigned process signal
            if not is_signed or "unsigned" in signed_status:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.UNSIGNED_PROCESS,
                    severity="LOW",
                    weight=self.WEIGHTS[SignalType.UNSIGNED_PROCESS],
                    subject_type="process",
                    subject_id=subject_id,
                    description=f"Process '{name}' is unsigned or lacks a verified digital signature.",
                    evidence_event_ids=[ev_id],
                    metadata={"pid": meta.get("pid"), "exe": exe, "publisher": pub},
                    timestamp_utc=ts
                ))

            # 2. Unknown publisher signal
            if pub == "Unknown publisher" or not pub:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.UNKNOWN_PUBLISHER,
                    severity="INFO",
                    weight=self.WEIGHTS[SignalType.UNKNOWN_PUBLISHER],
                    subject_type="process",
                    subject_id=subject_id,
                    description=f"Process '{name}' binary has no embedded or recognized publisher metadata.",
                    evidence_event_ids=[ev_id],
                    metadata={"pid": meta.get("pid"), "exe": exe},
                    timestamp_utc=ts
                ))

            # 3. Execution location signals
            if exe:
                exe_lower = exe.lower()
                if "\\temp\\" in exe_lower or "\\appdata\\local\\temp" in exe_lower:
                    signals.append(SecuritySignal.create(
                        signal_type=SignalType.TEMP_PATH_EXECUTION,
                        severity="LOW",
                        weight=self.WEIGHTS[SignalType.TEMP_PATH_EXECUTION],
                        subject_type="process",
                        subject_id=subject_id,
                        description=f"Process '{name}' was launched from a temporary directory: '{exe}'.",
                        evidence_event_ids=[ev_id],
                        metadata={"pid": meta.get("pid"), "path": exe},
                        timestamp_utc=ts
                    ))
                elif "\\downloads\\" in exe_lower:
                    signals.append(SecuritySignal.create(
                        signal_type=SignalType.DOWNLOADS_EXECUTION,
                        severity="INFO",
                        weight=self.WEIGHTS[SignalType.DOWNLOADS_EXECUTION],
                        subject_type="process",
                        subject_id=subject_id,
                        description=f"Process '{name}' executed directly from Downloads folder.",
                        evidence_event_ids=[ev_id],
                        metadata={"pid": meta.get("pid"), "path": exe},
                        timestamp_utc=ts
                    ))
                elif self._is_removable_drive(exe):
                    signals.append(SecuritySignal.create(
                        signal_type=SignalType.REMOVABLE_MEDIA_EXECUTION,
                        severity="LOW",
                        weight=self.WEIGHTS[SignalType.REMOVABLE_MEDIA_EXECUTION],
                        subject_type="process",
                        subject_id=subject_id,
                        description=f"Process '{name}' executed from removable or external media drive.",
                        evidence_event_ids=[ev_id],
                        metadata={"pid": meta.get("pid"), "path": exe},
                        timestamp_utc=ts
                    ))

            # 4. Unusual parent process anomaly (Section 26)
            ppid_name = (meta.get("ppid_name") or "").lower()
            name_lower = name.lower()
            if ppid_name in self.OFFICE_PARENTS and name_lower in self.SUSPICIOUS_CHILDREN:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.UNUSUAL_PARENT_PROCESS,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.UNUSUAL_PARENT_PROCESS],
                    subject_type="process",
                    subject_id=subject_id,
                    description=f"Unusual parent relationship: Office document host '{ppid_name}' spawned shell binary '{name}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"ppid": meta.get("ppid"), "parent": ppid_name, "child": name},
                    timestamp_utc=ts
                ))
            elif ppid_name in self.BROWSER_PARENTS and exe and ("\\temp\\" in exe.lower() or "\\appdata\\" in exe.lower()):
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.UNUSUAL_PARENT_PROCESS,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.UNUSUAL_PARENT_PROCESS],
                    subject_type="process",
                    subject_id=subject_id,
                    description=f"Web browser '{ppid_name}' launched executable directly from temporary storage: '{name}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"ppid": meta.get("ppid"), "parent": ppid_name, "child": name},
                    timestamp_utc=ts
                ))

        # ---------------------------------------------------------------------
        # B. Startup Configuration Events (STARTUP_ADDED / STARTUP_CHANGED)
        # ---------------------------------------------------------------------
        elif ev_type == EventType.STARTUP_ADDED:
            entry_name = event.subject or meta.get("name") or "StartupItem"
            command = meta.get("command") or ""
            target_exe = meta.get("executable") or command
            subject_id = target_exe or entry_name

            signals.append(SecuritySignal.create(
                signal_type=SignalType.NEW_STARTUP_ENTRY,
                severity="LOW",
                weight=self.WEIGHTS[SignalType.NEW_STARTUP_ENTRY],
                subject_type="startup",
                subject_id=subject_id,
                description=f"New persistence entry '{entry_name}' added to startup configuration.",
                evidence_event_ids=[ev_id],
                metadata={
                    "name": entry_name,
                    "location": meta.get("source_location"),
                    "command": command,
                    "target_exe": target_exe
                },
                timestamp_utc=ts
            ))

            # Location signals for startup command target
            cmd_lower = command.lower()
            if "\\temp\\" in cmd_lower or "\\appdata\\local\\temp" in cmd_lower:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.TEMP_PATH_EXECUTION,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.TEMP_PATH_EXECUTION],
                    subject_type="startup",
                    subject_id=subject_id,
                    description=f"Startup entry '{entry_name}' points to executable in Temp directory: '{command}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"entry": entry_name, "command": command},
                    timestamp_utc=ts
                ))

        elif ev_type == EventType.STARTUP_CHANGED:
            entry_name = event.subject or meta.get("name") or "StartupItem"
            subject_id = meta.get("executable") or entry_name
            signals.append(SecuritySignal.create(
                signal_type=SignalType.STARTUP_TARGET_CHANGED,
                severity="LOW",
                weight=self.WEIGHTS[SignalType.STARTUP_TARGET_CHANGED],
                subject_type="startup",
                subject_id=subject_id,
                description=f"Startup command target for '{entry_name}' was modified.",
                evidence_event_ids=[ev_id],
                metadata={"name": entry_name, "command": meta.get("command")},
                timestamp_utc=ts
            ))

        # ---------------------------------------------------------------------
        # C. Scheduled Task Events (TASK_ADDED / TASK_CHANGED)
        # ---------------------------------------------------------------------
        elif ev_type == EventType.TASK_ADDED:
            task_name = event.subject or meta.get("name") or "ScheduledTask"
            task_path = meta.get("path") or ""
            action_path = meta.get("action_path") or (event.evidence or {}).get("action") or ""
            subject_id = action_path or task_path or task_name

            signals.append(SecuritySignal.create(
                signal_type=SignalType.NEW_SCHEDULED_TASK,
                severity="LOW",
                weight=self.WEIGHTS[SignalType.NEW_SCHEDULED_TASK],
                subject_type="task",
                subject_id=subject_id,
                description=f"New Scheduled Task '{task_name}' registered. Action: '{action_path or 'N/A'}'.",
                evidence_event_ids=[ev_id],
                metadata={
                    "name": task_name,
                    "path": task_path,
                    "action_path": action_path,
                    "principal": meta.get("principal"),
                },
                timestamp_utc=ts
            ))

            if action_path and ("\\temp\\" in action_path.lower() or "\\appdata\\local\\temp" in action_path.lower()):
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.TEMP_PATH_EXECUTION,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.TEMP_PATH_EXECUTION],
                    subject_type="task",
                    subject_id=subject_id,
                    description=f"Scheduled Task '{task_name}' action targets executable in Temp directory: '{action_path}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"task_name": task_name, "action": action_path},
                    timestamp_utc=ts
                ))

        elif ev_type == EventType.TASK_CHANGED:
            task_name = event.subject or meta.get("name") or "ScheduledTask"
            task_path = meta.get("path") or ""
            action_path = meta.get("action_path") or (event.evidence or {}).get("action") or ""
            subject_id = action_path or task_path or task_name

            signals.append(SecuritySignal.create(
                signal_type=SignalType.SCHEDULED_TASK_MODIFIED,
                severity="LOW",
                weight=self.WEIGHTS[SignalType.SCHEDULED_TASK_MODIFIED],
                subject_type="task",
                subject_id=subject_id,
                description=f"Scheduled Task '{task_name}' configuration was modified.",
                evidence_event_ids=[ev_id],
                metadata={
                    "name": task_name,
                    "path": task_path,
                    "action_path": action_path,
                },
                timestamp_utc=ts
            ))

            if action_path and ("\\temp\\" in action_path.lower() or "\\appdata\\local\\temp" in action_path.lower()):
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.TEMP_PATH_EXECUTION,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.TEMP_PATH_EXECUTION],
                    subject_type="task",
                    subject_id=subject_id,
                    description=f"Modified Scheduled Task '{task_name}' points to Temp directory: '{action_path}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"task_name": task_name, "action": action_path},
                    timestamp_utc=ts
                ))

        # ---------------------------------------------------------------------
        # D. Windows Service Events (SERVICE_ADDED / SERVICE_CHANGED)
        # ---------------------------------------------------------------------
        elif ev_type == EventType.SERVICE_ADDED:
            svc_name = event.subject or meta.get("name") or "WindowsService"
            display_name = meta.get("display_name") or svc_name
            binpath = meta.get("binpath") or (event.evidence or {}).get("new_binpath") or ""
            subject_id = binpath or svc_name

            signals.append(SecuritySignal.create(
                signal_type=SignalType.NEW_SERVICE_REGISTERED,
                severity="LOW",
                weight=self.WEIGHTS[SignalType.NEW_SERVICE_REGISTERED],
                subject_type="service",
                subject_id=subject_id,
                description=f"New Windows service registered: '{svc_name}' ({display_name}). Binpath: '{binpath or 'N/A'}'.",
                evidence_event_ids=[ev_id],
                metadata={
                    "name": svc_name,
                    "display_name": display_name,
                    "binpath": binpath,
                    "start_type": meta.get("start_type"),
                },
                timestamp_utc=ts
            ))

            if binpath and ("\\temp\\" in binpath.lower() or "\\appdata\\local\\temp" in binpath.lower()):
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.TEMP_PATH_EXECUTION,
                    severity="HIGH",
                    weight=self.WEIGHTS[SignalType.TEMP_PATH_EXECUTION],
                    subject_type="service",
                    subject_id=subject_id,
                    description=f"Windows service '{svc_name}' binary is located in Temp directory: '{binpath}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"service_name": svc_name, "binpath": binpath},
                    timestamp_utc=ts
                ))

        elif ev_type == EventType.SERVICE_CHANGED:
            svc_name = event.subject or meta.get("name") or "WindowsService"
            binpath_changed = meta.get("binpath_changed", False)
            new_binpath = (event.evidence or {}).get("new_binpath") or meta.get("binpath") or ""
            subject_id = new_binpath or svc_name

            if binpath_changed:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.SERVICE_TARGET_MODIFIED,
                    severity="HIGH",
                    weight=self.WEIGHTS[SignalType.SERVICE_TARGET_MODIFIED],
                    subject_type="service",
                    subject_id=subject_id,
                    description=f"Binary path changed for service '{svc_name}' to '{new_binpath}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"service_name": svc_name, "new_binpath": new_binpath},
                    timestamp_utc=ts
                ))
            else:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.SERVICE_TARGET_MODIFIED,
                    severity="LOW",
                    weight=10,
                    subject_type="service",
                    subject_id=subject_id,
                    description=f"Configuration modified for service '{svc_name}'.",
                    evidence_event_ids=[ev_id],
                    metadata={"service_name": svc_name},
                    timestamp_utc=ts
                ))

        # ---------------------------------------------------------------------
        # E. USB & Peripheral Events (USB_INSERTED)
        # ---------------------------------------------------------------------
        elif ev_type == EventType.USB_INSERTED:
            dev_name = event.subject or meta.get("name") or "USB Device"
            is_storage = meta.get("is_storage", False)
            trusted = str(meta.get("trusted_status", "unknown")).lower()

            if trusted == "revoked":
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.REVOKED_USB_CONNECTED,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.REVOKED_USB_CONNECTED],
                    subject_type="device",
                    subject_id=meta.get("device_id") or dev_name,
                    description=f"Explicitly revoked USB device connected: '{dev_name}' (ID: {meta.get('device_id')}).",
                    evidence_event_ids=[ev_id],
                    metadata={
                        "device_name": dev_name,
                        "device_id": meta.get("device_id"),
                        "vid": meta.get("vendor_id"),
                        "pid": meta.get("product_id"),
                        "is_storage": is_storage,
                        "trust_status": "REVOKED"
                    },
                    timestamp_utc=ts
                ))
            elif trusted != "trusted":
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.UNKNOWN_USB_INSERTED,
                    severity="INFO",
                    weight=self.WEIGHTS[SignalType.UNKNOWN_USB_INSERTED],
                    subject_type="device",
                    subject_id=meta.get("device_id") or dev_name,
                    description=f"Unverified USB peripheral connected: '{dev_name}' (Storage: {is_storage}).",
                    evidence_event_ids=[ev_id],
                    metadata={
                        "device_name": dev_name,
                        "vid": meta.get("vendor_id"),
                        "pid": meta.get("product_id"),
                        "is_storage": is_storage
                    },
                    timestamp_utc=ts
                ))

        # ---------------------------------------------------------------------
        # F. Authentication & Login Events (REPEATED_LOGIN_FAILURES / LOGIN_FAILURE)
        # ---------------------------------------------------------------------
        elif ev_type == EventType.REPEATED_LOGIN_FAILURES:
            acct = event.subject or meta.get("account") or "User"
            fail_count = meta.get("failure_count", 5)

            signals.append(SecuritySignal.create(
                signal_type=SignalType.REPEATED_LOGIN_FAILURES,
                severity="HIGH",
                weight=self.WEIGHTS[SignalType.REPEATED_LOGIN_FAILURES],
                subject_type="account",
                subject_id=acct,
                description=f"Rapid sequence of {fail_count} failed logon attempts observed for account '{acct}'.",
                evidence_event_ids=[ev_id],
                metadata={"account": acct, "failure_count": fail_count},
                timestamp_utc=ts
            ))

        elif ev_type == EventType.LOGIN_FAILURE:
            acct = event.subject or meta.get("account") or "User"
            ev_desc = (event.description or "").lower()
            is_lockout = (
                meta.get("event_id") == 4740 or
                meta.get("is_lockout") or
                "locked out" in ev_desc or
                "lockout" in ev_desc
            )
            if is_lockout:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.ACCOUNT_LOCKED_OUT,
                    severity="MEDIUM",
                    weight=self.WEIGHTS[SignalType.ACCOUNT_LOCKED_OUT],
                    subject_type="account",
                    subject_id=acct,
                    description=f"Account '{acct}' was locked out following authentication failures.",
                    evidence_event_ids=[ev_id],
                    metadata={"account": acct, "event_id": 4740},
                    timestamp_utc=ts
                ))

        return signals

    # -------------------------------------------------------------------------
    # 3. EXTRACT SIGNALS FROM PHASE 1 POSTURE SNAPSHOT
    # -------------------------------------------------------------------------
    def extract_signals_from_posture(self, snapshot: SecuritySnapshot) -> List[SecuritySignal]:
        """Extracts environmental risk signals from Phase 1 Defender & Firewall posture."""
        signals: List[SecuritySignal] = []
        now = datetime.now(timezone.utc)
        def_status = snapshot.defender
        fw_status = snapshot.firewall
        health = getattr(snapshot, "health_evaluation", None) or getattr(snapshot, "health", None)

        # A. Defender Real-Time Protection Disabled
        if def_status and def_status.available and def_status.real_time_protection_enabled is False:
            signals.append(SecuritySignal.create(
                signal_type=SignalType.DEFENDER_RTP_DISABLED,
                severity="HIGH",
                weight=self.WEIGHTS[SignalType.DEFENDER_RTP_DISABLED],
                subject_type="system",
                subject_id="windows_defender",
                description="Windows Defender Real-time Protection is disabled.",
                metadata={"component": "Defender", "setting": "RealTimeProtectionEnabled"},
                timestamp_utc=now
            ))

        # B. Defender Antivirus Disabled
        if def_status and def_status.available and def_status.antivirus_enabled is False:
            signals.append(SecuritySignal.create(
                signal_type=SignalType.DEFENDER_AV_DISABLED,
                severity="HIGH",
                weight=self.WEIGHTS[SignalType.DEFENDER_AV_DISABLED],
                subject_type="system",
                subject_id="windows_defender",
                description="Windows Defender Antivirus engine is reported inactive.",
                metadata={"component": "Defender", "setting": "AntivirusEnabled"},
                timestamp_utc=now
            ))

        # C. Defender Behavior Monitor Disabled
        if def_status and def_status.available and getattr(def_status, "behavior_monitor_enabled", True) is False:
            signals.append(SecuritySignal.create(
                signal_type=SignalType.DEFENDER_BEHAVIOR_MON_DISABLED,
                severity="MEDIUM",
                weight=self.WEIGHTS[SignalType.DEFENDER_BEHAVIOR_MON_DISABLED],
                subject_type="system",
                subject_id="windows_defender",
                description="Windows Defender Behavior Monitor is disabled.",
                metadata={"component": "Defender", "setting": "BehaviorMonitorEnabled"},
                timestamp_utc=now
            ))

        # D. Severe Unresolved Defender Threats
        threats = getattr(snapshot, "recent_threats", None) or getattr(snapshot, "threats", []) or []
        for threat in threats:
            sev = (getattr(threat, "severity", None) or "").upper()
            if sev in ("SEVERE", "HIGH"):
                t_id = getattr(threat, "threat_id", "unknown")
                t_name = getattr(threat, "threat_name", "Unresolved Threat")
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.DEFENDER_SEVERE_THREAT,
                    severity="HIGH",
                    weight=self.WEIGHTS[SignalType.DEFENDER_SEVERE_THREAT],
                    subject_type="system",
                    subject_id=f"threat_{t_id}",
                    description=f"Active Defender detection: {t_name} ({sev}).",
                    metadata={"threat_id": t_id, "threat_name": t_name},
                    timestamp_utc=now
                ))

        # D. Firewall Profiles Disabled
        if fw_status and fw_status.available:
            any_disabled = (
                fw_status.domain_enabled is False or
                fw_status.private_enabled is False or
                fw_status.public_enabled is False
            )
            if any_disabled:
                signals.append(SecuritySignal.create(
                    signal_type=SignalType.FIREWALL_DEGRADED,
                    severity="LOW",
                    weight=self.WEIGHTS[SignalType.FIREWALL_DEGRADED],
                    subject_type="system",
                    subject_id="windows_firewall",
                    description="One or more Windows Firewall protection profiles are inactive.",
                    metadata={
                        "domain": fw_status.domain_enabled,
                        "private": fw_status.private_enabled,
                        "public": fw_status.public_enabled
                    },
                    timestamp_utc=now
                ))

        # E. Posture Degraded to AT_RISK
        health_state = getattr(health, "state", None) or getattr(health, "status", None)
        if health and health_state == "AT_RISK":
            signals.append(SecuritySignal.create(
                signal_type=SignalType.SECURITY_POSTURE_DEGRADED,
                severity="MEDIUM",
                weight=self.WEIGHTS[SignalType.SECURITY_POSTURE_DEGRADED],
                subject_type="system",
                subject_id="security_posture",
                description=f"Overall host defense posture is AT_RISK: {getattr(health, 'summary', 'Host posture degraded')}",
                metadata={"score": getattr(health, "score", 0), "status": health_state},
                timestamp_utc=now
            ))

        return signals

    # -------------------------------------------------------------------------
    # UTILITIES
    # -------------------------------------------------------------------------
    def _is_removable_drive(self, path: str) -> bool:
        """Heuristic check if drive letter is not C: or D:."""
        if not path:
            return False
        m = re.match(r"^([A-Za-z]):", path)
        if m:
            drive_letter = m.group(1).upper()
            return drive_letter not in ("C", "D")
        return False
