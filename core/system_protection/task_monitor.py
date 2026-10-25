"""
NEXUS Shield Phase 2: Windows Scheduled Task Persistence Monitoring.

Observes:
- Active Windows Scheduled Tasks inventory via read-only schtasks query
- Task Name, Task Path, State, Enabled/Disabled, Action Executable, Triggers, Principal
- Added (TASK_ADDED), Removed (TASK_REMOVED), and Changed (TASK_CHANGED) detection
- Strict Privacy & Security:
  - Zero execution, zero task creation, zero task deletion or modification
  - Redaction of sensitive commandline arguments and embedded credentials
  - Honest permission tracking (UNAVAILABLE_DUE_TO_PERMISSIONS) on restricted environments
"""

import csv
import io
import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from .events import SecurityEvent, EventType, EventSeverity, TaskRecord
from .process_monitor import _sanitize_cmdline
from .models import _format_iso_utc, _redact_user_path

logger = logging.getLogger("nexus.shield.tasks")


class TaskMonitor:
    """Read-only observer for Windows Scheduled Tasks inventory and persistence changes."""

    def __init__(self, initial_warmup: bool = True):
        # Key: task_full_name -> TaskRecord
        self._baseline: Dict[str, TaskRecord] = {}
        self._status = "UNINITIALIZED"
        self._error_message: Optional[str] = None
        self._initialized = False

        if initial_warmup:
            self._warmup_baseline()

    def _query_tasks_raw(self) -> List[Dict[str, str]]:
        """Queries schtasks.exe safely with /fo csv /v."""
        cmd = ["schtasks.exe", "/query", "/fo", "csv", "/v"]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            if proc.returncode == 0 and proc.stdout.strip():
                self._status = "VERIFIED_ON_WINDOWS"
                self._error_message = None
                return self._parse_csv_output(proc.stdout)
            else:
                stderr_text = proc.stderr.strip() if proc.stderr else f"Exit code {proc.returncode}"
                if "invalid" in stderr_text.lower() or "denied" in stderr_text.lower() or "rpc" in stderr_text.lower():
                    self._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"
                else:
                    self._status = "COLLECTION_ERROR"
                self._error_message = stderr_text
                logger.debug(f"schtasks query returned non-zero: {stderr_text}")
                return []
        except subprocess.TimeoutExpired:
            self._status = "TIMEOUT"
            self._error_message = "schtasks query timed out after 5.0s"
            return []
        except Exception as e:
            self._status = "UNAVAILABLE_DUE_TO_PERMISSIONS" if "access" in str(e).lower() else "COLLECTION_ERROR"
            self._error_message = str(e)
            logger.debug(f"Failed to execute schtasks: {e}")
            return []

    def _parse_csv_output(self, csv_text: str) -> List[Dict[str, str]]:
        """Parses CSV output from schtasks /query /fo csv /v."""
        records: List[Dict[str, str]] = []
        try:
            reader = csv.DictReader(io.StringIO(csv_text))
            for row in reader:
                task_name = row.get("TaskName") or row.get("Task Name")
                if task_name:
                    records.append(row)
        except Exception as e:
            logger.debug(f"Error parsing schtasks CSV: {e}")
        return records

    def collect_current_state(
        self,
        mock_records: Optional[List[Dict[str, str]]] = None
    ) -> Dict[str, TaskRecord]:
        """Collects current scheduled tasks and normalizes them into TaskRecords."""
        raw_items = mock_records if mock_records is not None else self._query_tasks_raw()
        results: Dict[str, TaskRecord] = {}
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""

        for row in raw_items:
            full_path = (row.get("TaskName") or row.get("Task Name") or "").strip()
            if not full_path:
                continue

            # Split path and leaf name
            parts = full_path.rsplit("\\", 1)
            name = parts[-1] if len(parts) > 1 else full_path
            path = parts[0] if len(parts) > 1 and parts[0] else "\\"

            state = row.get("Status") or row.get("Scheduled Task State") or "Unknown"
            state_flag = (row.get("Scheduled Task State") or "").strip().lower()
            enabled = (state_flag != "disabled")

            action_raw = row.get("Task To Run") or row.get("Action") or ""
            action_sanitized = _sanitize_cmdline(action_raw) if action_raw and action_raw != "N/A" else None

            author = row.get("Author") or "N/A"
            principal = row.get("Run As User") or author
            triggers = row.get("Schedule") or row.get("Schedule Type") or "N/A"
            last_run = row.get("Last Run Time") or None
            next_run = row.get("Next Run Time") or None

            rec = TaskRecord(
                name=name,
                path=full_path,
                state=state,
                enabled=enabled,
                action_type="Execute",
                action_path=action_sanitized,
                triggers=triggers,
                principal=principal,
                last_run_time=last_run if last_run != "N/A" else None,
                next_run_time=next_run if next_run != "N/A" else None,
                status="Active",
                first_seen=now_iso
            )
            results[full_path] = rec

        return results

    def _warmup_baseline(self) -> None:
        """Captures initial tasks snapshot without emitting events."""
        current = self.collect_current_state()
        for k, v in current.items():
            v.status = "Baseline"
            self._baseline[k] = v
        self._initialized = True
        logger.info(f"TaskMonitor initialized with {len(self._baseline)} tasks (status: {self._status}).")

    def tick(
        self,
        mock_raw_items: Optional[List[Dict[str, str]]] = None,
        mock_state: Optional[Dict[str, TaskRecord]] = None
    ) -> List[SecurityEvent]:
        """
        Polls scheduled tasks, detects added, removed, or modified tasks,
        and returns new SecurityEvents.
        """
        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)

        if mock_state is not None:
            current = mock_state
            self._status = "VERIFIED_WITH_MOCKS_ONLY"
        else:
            current = self.collect_current_state(mock_records=mock_raw_items)

        if not self._initialized:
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

        # 1. Added Tasks (TASK_ADDED)
        for key in added_keys:
            rec = current[key]
            rec.status = "Added since baseline"
            self._baseline[key] = rec

            evt = SecurityEvent.create(
                event_type=EventType.TASK_ADDED,
                title=f"Scheduled Task Added: {rec.name}",
                description=f"New scheduled task '{rec.name}' observed at '{rec.path}'. Action: {rec.action_path or 'N/A'}. Principal: {rec.principal}.",
                source="task_monitor",
                severity=EventSeverity.MEDIUM,
                subject=rec.name,
                metadata={
                    "name": rec.name,
                    "path": rec.path,
                    "action_path": rec.action_path,
                    "triggers": rec.triggers,
                    "principal": rec.principal,
                    "enabled": rec.enabled,
                },
                evidence={
                    "task_path": rec.path,
                    "action": rec.action_path,
                    "principal": rec.principal,
                    "detected_at": _format_iso_utc(now_utc),
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 2. Removed Tasks (TASK_REMOVED)
        for key in removed_keys:
            old_rec = self._baseline.pop(key)
            evt = SecurityEvent.create(
                event_type=EventType.TASK_REMOVED,
                title=f"Scheduled Task Removed: {old_rec.name}",
                description=f"Scheduled task '{old_rec.name}' at '{old_rec.path}' was removed from the system.",
                source="task_monitor",
                severity=EventSeverity.INFO,
                subject=old_rec.name,
                metadata={"name": old_rec.name, "path": old_rec.path},
                evidence={
                    "task_path": old_rec.path,
                    "removed_at": _format_iso_utc(now_utc)
                },
                timestamp_utc=now_utc
            )
            events.append(evt)

        # 3. Changed Tasks (TASK_CHANGED)
        for key in common_keys:
            cur = current[key]
            old = self._baseline[key]

            action_changed = (cur.action_path != old.action_path)
            trigger_changed = (cur.triggers != old.triggers)
            principal_changed = (cur.principal != old.principal)
            enabled_changed = (cur.enabled != old.enabled)

            if action_changed or trigger_changed or principal_changed or enabled_changed:
                cur.status = "Modified since baseline"
                self._baseline[key] = cur

                changes = []
                if action_changed:
                    changes.append(f"action: '{old.action_path}' -> '{cur.action_path}'")
                if trigger_changed:
                    changes.append(f"triggers: '{old.triggers}' -> '{cur.triggers}'")
                if principal_changed:
                    changes.append(f"principal: '{old.principal}' -> '{cur.principal}'")
                if enabled_changed:
                    changes.append(f"enabled: {old.enabled} -> {cur.enabled}")

                change_desc = "; ".join(changes)
                sev = EventSeverity.HIGH if action_changed or principal_changed else EventSeverity.MEDIUM

                evt = SecurityEvent.create(
                    event_type=EventType.TASK_CHANGED,
                    title=f"Scheduled Task Modified: {cur.name}",
                    description=f"Scheduled task '{cur.name}' configuration changed ({change_desc}).",
                    source="task_monitor",
                    severity=sev,
                    subject=cur.name,
                    metadata={
                        "name": cur.name,
                        "path": cur.path,
                        "action_changed": action_changed,
                        "trigger_changed": trigger_changed,
                        "principal_changed": principal_changed,
                        "enabled_changed": enabled_changed,
                    },
                    evidence={
                        "task_path": cur.path,
                        "changes": change_desc,
                        "previous_action": old.action_path,
                        "new_action": cur.action_path,
                        "detected_at": _format_iso_utc(now_utc),
                    },
                    timestamp_utc=now_utc
                )
                events.append(evt)

        return events

    def get_tasks(self, limit: int = 200) -> List[TaskRecord]:
        """Returns snapshot of current tracked scheduled tasks sorted by path and name."""
        tasks = list(self._baseline.values())
        tasks.sort(key=lambda x: (x.path.lower(), x.name.lower()))
        return tasks[:limit]

    def get_status_info(self) -> Dict[str, Any]:
        """Returns status metadata regarding Task Scheduler availability."""
        return {
            "status": self._status,
            "error_message": self._error_message,
            "tasks_count": len(self._baseline),
        }
