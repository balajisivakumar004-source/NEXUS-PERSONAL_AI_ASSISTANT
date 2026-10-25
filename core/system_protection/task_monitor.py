"""
NEXUS Shield Phase 2 & 2.4: Windows Scheduled Task Persistence Monitoring & Safeguards.

Observes:
- Active Windows Scheduled Tasks inventory via read-only schtasks query
- Task Name, Task Path, State, Enabled/Disabled, Action Executable, Triggers, Principal
- Added (TASK_ADDED), Removed (TASK_REMOVED), and Changed (TASK_CHANGED) detection
- Strict Privacy & Security:
  - Zero execution, zero task creation, zero task deletion or modification
  - Redaction of sensitive commandline arguments and embedded credentials
  - Honest permission tracking (UNAVAILABLE_DUE_TO_PERMISSIONS) on restricted environments
- Mandatory Safeguard A (Sub-Phase 2.4):
  - Inaccessible Task Scheduler telemetry is UNKNOWN or UNAVAILABLE_DUE_TO_PERMISSIONS
  - Missing data is NEVER treated as an empty successful inventory
  - Inaccessible tasks are NEVER classified as suspicious merely because collection failed
  - NEVER generate TASK_REMOVED events when prior successful inventory is followed by failure
  - NEVER generate fabricated TASK_ADDED or TASK_CHANGED events
  - Preserves last successful observation with explicit freshness metadata (expired if stale)
  - Suppresses task-drift correlation when source continuity is lost
  - On recovery, establishes a trustworthy baseline before producing change alerts
"""

import csv
import io
import logging
import os
import re
import subprocess
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from .events import SecurityEvent, EventType, EventSeverity, TaskRecord
from .process_monitor import _sanitize_cmdline
from .models import _format_iso_utc, _redact_user_path

logger = logging.getLogger("nexus.shield.tasks")


class TaskMonitor:
    """Read-only observer for Windows Scheduled Tasks inventory and persistence changes."""

    MAX_SNAPSHOT_AGE_SEC = 3600.0  # 1 hour before snapshot is considered expired

    def __init__(self, initial_warmup: bool = True):
        # Key: task_full_name -> TaskRecord
        self._baseline: Dict[str, TaskRecord] = {}
        self._status = "UNINITIALIZED"
        self._error_message: Optional[str] = None
        self._initialized = False

        # Safeguard A: Freshness, continuity, and recovery tracking
        self._last_successful_observation_utc: Optional[datetime] = None
        self._last_successful_raw_count: int = 0
        self._source_continuity_lost: bool = False
        self._recovery_pending: bool = False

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
    ) -> Optional[Dict[str, TaskRecord]]:
        """
        Collects current scheduled tasks and normalizes them into TaskRecords.
        Returns None if collection failed (e.g. permission denied, timeout, error).
        Never treats failed collection as an empty inventory.
        """
        if mock_records is not None:
            raw_items = mock_records
            self._status = "VERIFIED_WITH_MOCKS_ONLY"
            self._error_message = None
        else:
            raw_items = self._query_tasks_raw()
            if self._status in ("UNAVAILABLE_DUE_TO_PERMISSIONS", "COLLECTION_ERROR", "TIMEOUT"):
                self._source_continuity_lost = True
                return None

        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc) or ""
        results: Dict[str, TaskRecord] = {}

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
            # Preserve exact path key for caller lookups
            results[full_path] = rec

        # Safeguard A: Track successful collection metrics
        self._last_successful_observation_utc = now_utc
        self._last_successful_raw_count = len(results)

        if self._source_continuity_lost:
            # Mark recovery pending so the next tick resets baseline cleanly without false alerts
            self._recovery_pending = True
            self._source_continuity_lost = False

        return results

    def _warmup_baseline(self) -> None:
        """Captures initial tasks snapshot without emitting events."""
        current = self.collect_current_state()
        if current is not None:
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
        Safeguard A: Enforces zero false removal/addition alerts when telemetry is unavailable.
        """
        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)

        if mock_state is not None:
            current = dict(mock_state)
            self._status = "VERIFIED_WITH_MOCKS_ONLY"
            self._last_successful_observation_utc = now_utc
            self._last_successful_raw_count = len(current)
            if self._source_continuity_lost:
                self._recovery_pending = True
                self._source_continuity_lost = False
        else:
            current = self.collect_current_state(mock_records=mock_raw_items)

        # Safeguard A Rule 1: If collection failed, do NOT calculate drift or generate TASK_REMOVED
        if current is None:
            logger.debug(f"Scheduled task collection failed ({self._status}). Suppressing drift calculation.")
            self._source_continuity_lost = True
            return []

        # Safeguard A Rule 2: On recovery from lost continuity, establish baseline first without false alerts
        if self._recovery_pending:
            logger.info("Task Scheduler source recovered. Re-establishing baseline without drift alerts.")
            self._baseline = {}
            for k, v in current.items():
                v.status = "Baseline"
                self._baseline[k] = v
            self._recovery_pending = False
            self._source_continuity_lost = False
            return []

        if not self._initialized:
            for k, v in current.items():
                v.status = "Baseline"
                self._baseline[k] = v
            self._initialized = True
            return []

        # Safeguard A Rule 3: Partial inventory protection
        # If inventory dropped drastically (> 80% drop) unexpectedly,
        # flag as partial inventory and do not generate mass deletions.
        if (
            len(self._baseline) >= 10 and
            len(current) < (0.2 * len(self._baseline))
        ):
            logger.warning(
                f"Partial task inventory detected ({len(current)} vs baseline {len(self._baseline)}). "
                "Suppressing removals to avoid false alerts."
            )
            return []

        # Case-insensitive maps for order and casing invariant diffing
        current_map = {k.lower(): (k, v) for k, v in current.items()}
        baseline_map = {k.lower(): (k, v) for k, v in self._baseline.items()}

        current_keys = set(current_map.keys())
        baseline_keys = set(baseline_map.keys())

        added_keys = current_keys - baseline_keys
        removed_keys = baseline_keys - current_keys
        common_keys = current_keys & baseline_keys

        # 1. Added Tasks (TASK_ADDED)
        for key in added_keys:
            orig_k, rec = current_map[key]
            rec.status = "Added since baseline"
            self._baseline[orig_k] = rec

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
            orig_k, old_rec = baseline_map[key]
            self._baseline.pop(orig_k, None)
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
            orig_cur_k, cur = current_map[key]
            orig_old_k, old = baseline_map[key]

            action_changed = (cur.action_path != old.action_path)
            trigger_changed = (cur.triggers != old.triggers)
            principal_changed = (cur.principal != old.principal)
            enabled_changed = (cur.enabled != old.enabled)

            if action_changed or trigger_changed or principal_changed or enabled_changed:
                cur.status = "Modified since baseline"
                if orig_old_k != orig_cur_k:
                    self._baseline.pop(orig_old_k, None)
                self._baseline[orig_cur_k] = cur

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
        """
        Returns status metadata regarding Task Scheduler availability,
        freshness, and continuity safeguards.
        """
        now = datetime.now(timezone.utc)
        freshness_age = None
        is_expired = False

        if self._last_successful_observation_utc:
            freshness_age = (now - self._last_successful_observation_utc).total_seconds()
            is_expired = (freshness_age > self.MAX_SNAPSHOT_AGE_SEC)
        else:
            is_expired = True

        return {
            "status": self._status,
            "error_message": self._error_message,
            "tasks_count": len(self._baseline),
            "is_initialized": self._initialized,
            "source_continuity_lost": self._source_continuity_lost,
            "last_successful_observation_utc": _format_iso_utc(self._last_successful_observation_utc) if self._last_successful_observation_utc else None,
            "freshness_age_sec": round(freshness_age, 1) if freshness_age is not None else None,
            "is_expired": is_expired,
        }
