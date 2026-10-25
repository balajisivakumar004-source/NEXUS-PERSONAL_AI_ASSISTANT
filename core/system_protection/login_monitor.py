"""
NEXUS Shield Phase 2: Login and Session Monitoring.

Observes:
- Windows login, logoff, and workstation lock/unlock events
- Multi-channel ingestion:
  - Microsoft-Windows-TerminalServices-LocalSessionManager/Operational (non-elevated fallback)
  - Windows Security Event Log (when elevated permissions allow)
- Graceful degradation: "Unavailable with current permissions" when Security log is restricted
- Burst detection: >= 5 failed logins within 5 minutes triggers REPEATED_LOGIN_FAILURES alert
- Strict Privacy & Security:
  - NO storage or handling of passwords, hashes, tokens, or credentials
  - NO account lockouts or automated session termination (strictly observational)
"""

import json
import logging
import re
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .events import SecurityEvent, EventType, EventSeverity, SessionRecord
from .defender_monitor import _parse_ps_date
from .models import _format_iso_utc, _redact_user_path

logger = logging.getLogger("nexus.shield.login")

LOGIN_PS_OPERATIONAL_COMMAND = (
    "Get-WinEvent -LogName 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational' "
    "-MaxEvents 20 -ErrorAction SilentlyContinue | "
    "Select-Object Id, RecordId, TimeCreated, Message | ConvertTo-Json -Compress"
)

LOGIN_PS_SECURITY_COMMAND = (
    "Get-WinEvent -FilterHashtable @{LogName='Security'; Id=4624,4625,4634,4647,4740,4800,4801} "
    "-MaxEvents 20 -ErrorAction Stop | "
    "Select-Object Id, RecordId, TimeCreated, Message | ConvertTo-Json -Compress"
)


class LoginMonitor:
    """Read-only Windows session and authentication observer."""

    BURST_THRESHOLD = 5
    BURST_WINDOW_SEC = 300.0  # 5 minutes

    def __init__(self, initial_warmup: bool = True):
        self._processed_record_ids: set = set()
        # Account -> List of failure timestamps (float)
        self._failed_login_burst_tracker: Dict[str, List[float]] = defaultdict(list)
        self._recent_sessions: List[SessionRecord] = []
        self._security_log_accessible: Optional[bool] = None
        self._security_log_error: Optional[str] = None
        self._last_query_ts: float = 0.0
        self._cached_raw_results: List[Dict[str, Any]] = []
        self._initialized = False

        if initial_warmup:
            self._warmup_baseline()

    def _warmup_baseline(self) -> None:
        """Establishes baseline record IDs without emitting historical events."""
        raw_events = self._query_events_raw()
        for item in raw_events:
            rec_id = item.get("RecordId") or item.get("id")
            if rec_id is not None:
                self._processed_record_ids.add(str(rec_id))
            parsed_session = self._parse_session_record(item)
            if parsed_session:
                self._recent_sessions.append(parsed_session)

        self._initialized = True
        logger.info(f"LoginMonitor initialized. Baseline record IDs tracked: {len(self._processed_record_ids)}.")

    def _query_events_raw(self) -> List[Dict[str, Any]]:
        """Queries Windows Event Logs safely with fallback and throttling."""
        now_ts = time.time()
        if (now_ts - self._last_query_ts) < 3.0 and self._cached_raw_results:
            return self._cached_raw_results

        results: List[Dict[str, Any]] = []

        # 1. Try Security log first if possible
        try:
            cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", LOGIN_PS_SECURITY_COMMAND]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5.0)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout.strip())
                self._security_log_accessible = True
                self._security_log_error = None
                res = data if isinstance(data, list) else [data]
                self._last_query_ts = now_ts
                self._cached_raw_results = res
                return res
            else:
                self._security_log_accessible = False
                self._security_log_error = "Unavailable with current permissions (Elevated access required)"
        except Exception:
            self._security_log_accessible = False
            self._security_log_error = "Unavailable with current permissions (Elevated access required)"

        # 2. Non-elevated fallback: TerminalServices-LocalSessionManager
        try:
            cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", LOGIN_PS_OPERATIONAL_COMMAND]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5.0)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout.strip())
                res = data if isinstance(data, list) else [data]
                self._last_query_ts = now_ts
                self._cached_raw_results = res
                return res
        except Exception as e:
            logger.debug(f"TerminalServices log query error: {e}")

        self._last_query_ts = now_ts
        self._cached_raw_results = results
        return results

    def _parse_session_record(self, item: Dict[str, Any]) -> Optional[SessionRecord]:
        event_id = item.get("Id")
        msg = str(item.get("Message") or "")
        time_created = _parse_ps_date(item.get("TimeCreated"))
        ts_iso = _format_iso_utc(time_created) if time_created else _format_iso_utc(datetime.now(timezone.utc)) or ""

        # Extract fields via regex from Windows event message
        user_m = re.search(r"(?:User|Account Name):\s*([^\r\n]+)", msg, re.IGNORECASE)
        account = user_m.group(1).strip() if user_m else "Unknown Account"

        sess_m = re.search(r"Session ID:\s*([^\r\n]+)", msg, re.IGNORECASE)
        session_id = sess_m.group(1).strip() if sess_m else None

        addr_m = re.search(r"(?:Source Network Address|Workstation Name):\s*([^\r\n]+)", msg, re.IGNORECASE)
        origin = addr_m.group(1).strip() if addr_m else "LOCAL"

        event_type_str = "Session Event"
        logon_type = "Interactive"

        if event_id in (21, 4624):
            event_type_str = EventType.LOGIN_SUCCESS
        elif event_id in (4625, 4740):
            event_type_str = EventType.LOGIN_FAILURE
        elif event_id in (23, 4634, 4647):
            event_type_str = EventType.LOGOFF
        elif event_id in (24, 4800):
            event_type_str = EventType.SESSION_LOCKED
        elif event_id in (25, 4801):
            event_type_str = EventType.SESSION_UNLOCKED

        return SessionRecord(
            timestamp=ts_iso,
            account=account,
            event_type=event_type_str,
            logon_type=logon_type,
            origin=origin,
            session_id=session_id
        )

    def tick(self, mock_raw_events: Optional[List[Dict[str, Any]]] = None) -> List[SecurityEvent]:
        """
        Polls login and session events, evaluates burst detection, and returns new SecurityEvents.
        """
        events: List[SecurityEvent] = []
        raw_events = mock_raw_events if mock_raw_events is not None else self._query_events_raw()
        now_utc = datetime.now(timezone.utc)
        now_ts = time.time()

        if not self._initialized:
            for item in raw_events:
                rec_id = item.get("RecordId") or item.get("id")
                if rec_id is not None:
                    self._processed_record_ids.add(str(rec_id))
            self._initialized = True
            return []

        for item in raw_events:
            rec_id = item.get("RecordId") or item.get("id")
            rec_id_str = str(rec_id) if rec_id is not None else None

            # Skip already processed records
            if rec_id_str and rec_id_str in self._processed_record_ids:
                continue

            if rec_id_str:
                self._processed_record_ids.add(rec_id_str)

            event_id = item.get("Id")
            msg = str(item.get("Message") or "")
            dt = _parse_ps_date(item.get("TimeCreated")) or now_utc

            user_m = re.search(r"(?:User|Account Name):\s*([^\r\n]+)", msg, re.IGNORECASE)
            account = user_m.group(1).strip() if user_m else "User"

            sess_m = re.search(r"Session ID:\s*([^\r\n]+)", msg, re.IGNORECASE)
            session_id = sess_m.group(1).strip() if sess_m else "Console"

            addr_m = re.search(r"(?:Source Network Address|Workstation Name):\s*([^\r\n]+)", msg, re.IGNORECASE)
            origin = addr_m.group(1).strip() if addr_m else "LOCAL"

            mapped_type: Optional[str] = None
            title = ""
            desc = ""
            sev = EventSeverity.INFO

            if event_id in (21, 4624):
                mapped_type = EventType.LOGIN_SUCCESS
                title = f"User Login Succeeded: {account}"
                desc = f"Successful logon authenticated for account '{account}' from {origin}."
                sev = EventSeverity.INFO
            elif event_id == 4625:
                mapped_type = EventType.LOGIN_FAILURE
                title = f"Logon Failed: {account}"
                desc = f"Failed logon attempt observed for account '{account}' from {origin}."
                sev = EventSeverity.LOW
                # Record for burst detection
                self._failed_login_burst_tracker[account].append(now_ts)
            elif event_id == 4740:
                mapped_type = EventType.LOGIN_FAILURE
                title = f"Account Locked Out: {account}"
                desc = f"Account lockout observed for account '{account}' from {origin} (Event ID 4740)."
                sev = EventSeverity.HIGH
            elif event_id in (23, 4634, 4647):
                mapped_type = EventType.LOGOFF
                title = f"User Logged Off: {account}"
                desc = f"Session disconnected/logoff recorded for account '{account}'."
                sev = EventSeverity.INFO
            elif event_id in (24, 4800):
                mapped_type = EventType.SESSION_LOCKED
                title = "Workstation Locked"
                desc = f"Local session was locked for user '{account}'."
                sev = EventSeverity.INFO
            elif event_id in (25, 4801):
                mapped_type = EventType.SESSION_UNLOCKED
                title = "Workstation Unlocked"
                desc = f"Local session was unlocked by user '{account}'."
                sev = EventSeverity.INFO

            if mapped_type:
                evt = SecurityEvent.create(
                    event_type=mapped_type,
                    title=title,
                    description=desc,
                    source="login_monitor",
                    severity=sev,
                    subject=account,
                    metadata={
                        "account": account,
                        "origin": origin,
                        "session_id": session_id,
                        "event_id": event_id,
                    },
                    evidence={
                        "event_id": event_id,
                        "record_id": rec_id_str,
                        "origin": origin,
                        "detected_at": _format_iso_utc(dt),
                    },
                    timestamp_utc=dt
                )
                events.append(evt)

                # Append to recent sessions view model
                self._recent_sessions.insert(0, SessionRecord(
                    timestamp=_format_iso_utc(dt) or "",
                    account=account,
                    event_type=mapped_type,
                    logon_type="Interactive",
                    origin=origin,
                    session_id=session_id
                ))
                if len(self._recent_sessions) > 50:
                    self._recent_sessions = self._recent_sessions[:50]

        # -------------------------------------------------------------
        # BURST DETECTION FOR FAILED LOGINS (Section 21)
        # -------------------------------------------------------------
        # Prune old timestamps past BURST_WINDOW_SEC
        for acct, timestamps in list(self._failed_login_burst_tracker.items()):
            valid_ts = [t for t in timestamps if (now_ts - t) <= self.BURST_WINDOW_SEC]
            if len(valid_ts) >= self.BURST_THRESHOLD:
                # Emit REPEATED_LOGIN_FAILURES alert
                burst_evt = SecurityEvent.create(
                    event_type=EventType.REPEATED_LOGIN_FAILURES,
                    title=f"Repeated Logon Failures: {acct}",
                    description=f"Observed {len(valid_ts)} failed logon attempts within 5 minutes for account '{acct}'.",
                    source="login_monitor",
                    severity=EventSeverity.HIGH,
                    subject=acct,
                    metadata={"account": acct, "failure_count": len(valid_ts), "window_seconds": int(self.BURST_WINDOW_SEC)},
                    evidence={"burst_count": len(valid_ts), "detected_at": _format_iso_utc(now_utc)},
                    timestamp_utc=now_utc
                )
                events.append(burst_evt)
                # Clear tracker for this account to prevent immediate re-alerting
                self._failed_login_burst_tracker[acct] = []
            else:
                self._failed_login_burst_tracker[acct] = valid_ts

        return events

    def get_session_records(self) -> List[SessionRecord]:
        """Returns recent session records for UI rendering."""
        return list(self._recent_sessions)

    def get_status_info(self) -> Dict[str, Any]:
        """Returns monitor health and permission visibility status."""
        return {
            "security_log_accessible": self._security_log_accessible,
            "security_log_status": "Active" if self._security_log_accessible else (self._security_log_error or "Unavailable with current permissions"),
            "operational_channel": "Microsoft-Windows-TerminalServices-LocalSessionManager/Operational",
            "recent_sessions_count": len(self._recent_sessions),
        }
