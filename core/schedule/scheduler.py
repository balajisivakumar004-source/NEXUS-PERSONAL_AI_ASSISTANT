"""
NEXUS Scheduler Engine
Production background scheduling daemon with singleton leader locking,
restart safety, duplicate fire prevention, missed reminder grace window,
atomic occurrence claiming, structured telemetry, and shell-safe Windows notifications.

Core Principle:
"PERSISTENCE PROVES CREATION. fired_occurrences PROVES EXECUTION. VISIBLE TOAST PROVES DELIVERY."
"""

from __future__ import annotations
import base64
import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional
import zoneinfo

try:
    import psutil
except ImportError:
    psutil = None

from .models import ScheduleItem, ItemType, ItemStatus, _format_iso_utc, _parse_iso_utc, format_12hr
from .db import ScheduleDatabase, DEFAULT_DB_PATH
from .recurrence import compute_next_occurrence
from core.config.test_isolation import is_test_mode, resolve_path_for_mode

logger = logging.getLogger("nexus.scheduler")

MISSED_REMINDER_GRACE_MINUTES = 60

DEFAULT_LOCK_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "scheduler.lock")
)


# =====================================================================
# PROCESS LEADER LOCK (Section 21 & 22)
# =====================================================================
class SchedulerLeaderLock:
    """
    Ensures only ONE scheduler process actively ticks and fires reminders,
    preventing duplicate firings across multiple servers or worker processes.
    """

    def __init__(self, lock_path: Optional[str] = None):
        if lock_path is None or (lock_path == DEFAULT_LOCK_PATH and is_test_mode()):
            self.lock_path = str(
                resolve_path_for_mode(
                    DEFAULT_LOCK_PATH,
                    "scheduler.lock",
                    "NEXUS_SCHEDULER_LOCK_FILE",
                    auxiliary_suffixes=(f".tmp.{os.getpid()}",),
                )
            )
        else:
            self.lock_path = lock_path
        self._owned = False
        self._owner_id = f"PID_{os.getpid()}_{threading.get_ident()}"
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)

    def try_acquire_or_renew(self, timeout_seconds: float = 12.0) -> bool:
        now_ts = time.time()
        now_iso = _format_iso_utc(datetime.now(timezone.utc))
        try:
            if os.path.exists(self.lock_path):
                try:
                    with open(self.lock_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    owner_pid = data.get("pid")
                    last_ts = data.get("timestamp", 0)

                    pid_alive = False
                    if psutil and owner_pid:
                        pid_alive = psutil.pid_exists(owner_pid)
                    elif owner_pid:
                        try:
                            os.kill(owner_pid, 0)
                            pid_alive = True
                        except OSError:
                            pid_alive = False

                    # If another alive process holds it and heartbeat is fresh, cannot acquire
                    if pid_alive and (now_ts - last_ts < timeout_seconds) and (owner_pid != os.getpid()):
                        self._owned = False
                        return False
                except Exception:
                    pass

            # Acquire or renew lock
            lock_data = {
                "owner_id": self._owner_id,
                "pid": os.getpid(),
                "timestamp": now_ts,
                "heartbeat_at": now_iso
            }
            temp_path = f"{self.lock_path}.tmp.{os.getpid()}"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(lock_data, f)
            os.replace(temp_path, self.lock_path)
            self._owned = True
            return True
        except Exception as e:
            logger.debug(f"Lock acquire error: {e}")
            return False

    def release(self):
        if self._owned and os.path.exists(self.lock_path):
            try:
                os.remove(self.lock_path)
            except Exception:
                pass
            self._owned = False

    @property
    def is_owned(self) -> bool:
        return self._owned


# =====================================================================
# WINDOWS NOTIFICATION DISPATCHER (Section 7)
# =====================================================================
def send_windows_notification_sync(title: str, message: str) -> Dict[str, Any]:
    """
    Dispatches a native Windows Toast or System Tray Balloon notification synchronously.
    Uses UTF-8 JSON payload encoded in Base64 and PowerShell -EncodedCommand to eliminate
    shell escaping, quote interpolation, and Unicode/emoji issues.
    """
    t0 = time.perf_counter()
    payload = json.dumps({"title": title, "message": message}, ensure_ascii=False)
    b64_payload = base64.b64encode(payload.encode("utf-8")).decode("ascii")

    ps_script = f"""
$b64 = '{b64_payload}'
$bytes = [System.Convert]::FromBase64String($b64)
$json = [System.Text.Encoding]::UTF8.GetString($bytes)
$obj = ConvertFrom-Json $json

$title = $obj.title
$msg = $obj.message
$delivered = $false
$backend = 'none'
$err = ''

try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $template = [string]::Format('<toast><visual><binding template="ToastGeneric"><text>{{0}}</text><text>{{1}}</text></binding></visual></toast>', [System.Security.SecurityElement]::Escape($title), [System.Security.SecurityElement]::Escape($msg))
    $xml.LoadXml($template)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('NEXUS Personal AI')
    $notifier.Show($toast)
    $delivered = $true
    $backend = 'windows_toast'
}} catch {{
    $err = $_.Exception.Message
    try {{
        Add-Type -AssemblyName System.Windows.Forms | Out-Null
        Add-Type -AssemblyName System.Drawing | Out-Null
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.BalloonTipTitle = $title
        $notify.BalloonTipText = $msg
        $notify.Visible = $True
        $notify.ShowBalloonTip(3000)
        Start-Sleep -Milliseconds 600
        $notify.Dispose()
        $delivered = $true
        $backend = 'notify_icon'
    }} catch {{
        $err = $err + ' | Balloon: ' + $_.Exception.Message
        $backend = 'failed'
    }}
}}

[PSCustomObject]@{{
    delivered = $delivered
    backend = $backend
    error = $err
}} | ConvertTo-Json -Compress
"""
    encoded_command = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_command],
            capture_output=True,
            text=True,
            timeout=10
        )
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        out_text = proc.stdout.strip()
        if out_text.startswith("{") and out_text.endswith("}"):
            res_obj = json.loads(out_text)
            return {
                "success": bool(res_obj.get("delivered")),
                "backend": res_obj.get("backend", "none"),
                "duration_ms": duration_ms,
                "error": res_obj.get("error") or (proc.stderr.strip() if proc.returncode != 0 else None)
            }
        else:
            return {
                "success": False,
                "backend": "failed",
                "duration_ms": duration_ms,
                "error": proc.stderr.strip() or out_text
            }
    except Exception as e:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "success": False,
            "backend": "failed",
            "duration_ms": duration_ms,
            "error": str(e)
        }


def send_windows_notification(title: str, message: str, async_delivery: bool = True) -> Dict[str, Any]:
    """
    Dispatches Windows notification with async/sync option.
    In async mode, spawns daemon thread and logs structured [WINDOWS_NOTIFY].
    """
    if not async_delivery:
        return send_windows_notification_sync(title, message)

    def _runner():
        res = send_windows_notification_sync(title, message)
        err_str = res.get("error") or "none"
        notify_log = f"[WINDOWS_NOTIFY] attempted=true success={'true' if res['success'] else 'false'} backend={res['backend']} duration_ms={res['duration_ms']:.1f} error={err_str}"
        logger.info(notify_log)
        print(notify_log)

    threading.Thread(target=_runner, daemon=True, name="NexusWindowsNotifyThread").start()
    return {"attempted": True, "async": True}


# =====================================================================
# SCHEDULER ENGINE
# =====================================================================
class SchedulerEngine:
    """
    Background scheduler monitoring active tasks and reminders against system clock.
    Provides singleton leader locking, restart safety, graceful missed reminder handling,
    and comprehensive runtime health metadata.
    """

    def __init__(
        self,
        db: Optional[ScheduleDatabase] = None,
        check_interval_seconds: float = 1.0,
        enable_desktop_notifications: bool = True,
        on_reminder_fired: Optional[Callable[[Dict[str, Any]], None]] = None,
        lock_path: str = DEFAULT_LOCK_PATH
    ):
        self.db = db or ScheduleDatabase()
        self.check_interval_seconds = check_interval_seconds
        self.enable_desktop_notifications = enable_desktop_notifications
        self.on_reminder_fired = on_reminder_fired

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._pending_ui_notifications: List[Dict[str, Any]] = []

        # Process Leader Lock (Section 21)
        self._leader_lock = SchedulerLeaderLock(lock_path)
        self.is_leader = False

        # Health & Telemetry Metrics (Section 3 & 4)
        self.tick_count: int = 0
        self.last_tick_at: Optional[datetime] = None
        self.last_tick_duration_ms: float = 0.0
        self.error_count: int = 0
        self.last_error: Optional[str] = None

        # Perform restart recovery on initialization
        self.recover_on_startup()

    def start(self):
        """Starts background monitoring thread."""
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, daemon=True, name="NexusSchedulerThread")
            self._thread.start()
            start_msg = f"SchedulerEngine started tick_interval={self.check_interval_seconds:.1f}s thread_alive=true"
            logger.info(start_msg)
            print(start_msg)

    def stop(self):
        """Stops background monitoring thread and releases leader lock."""
        with self._lock:
            self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._leader_lock.release()
        self.is_leader = False
        logger.info("SchedulerEngine stopped.")

    def is_healthy(self) -> bool:
        """Returns True if scheduler thread is alive and running."""
        return self._running and (self._thread is not None and self._thread.is_alive())

    def get_health_status(self) -> Dict[str, Any]:
        """Exposes health metadata for GET /api/schedule/health (Section 3)."""
        now_utc = datetime.now(timezone.utc)
        active_items = self.db.list_items(status=ItemStatus.ACTIVE.value, limit=500)
        next_due: Optional[datetime] = None

        for it in active_items:
            eff = it.get_effective_time_utc()
            if eff and eff >= now_utc:
                if next_due is None or eff < next_due:
                    next_due = eff

        return {
            "scheduler_running": self.is_healthy(),
            "is_leader": self.is_leader,
            "pid": os.getpid(),
            "tick_interval_s": self.check_interval_seconds,
            "tick_count": self.tick_count,
            "last_tick_at": _format_iso_utc(self.last_tick_at) if self.last_tick_at else None,
            "last_tick_duration_ms": self.last_tick_duration_ms,
            "active_items": len(active_items),
            "next_due_at": _format_iso_utc(next_due) if next_due else None,
            "scheduler_last_error": self.last_error,
            "scheduler_error_count": self.error_count
        }

    def recover_on_startup(self):
        """
        Section 26 & 27:
        On startup, loads active items, evaluates missed reminders within 60-min grace window,
        and ensures no duplicate firings occur.
        """
        now_utc = datetime.now(timezone.utc)
        active_items = self.db.list_items(status=ItemStatus.ACTIVE.value, limit=500)

        recovered_count = 0
        for item in active_items:
            target_utc = item.get_effective_time_utc()
            if not target_utc:
                continue

            # Check if this item is in the past
            if target_utc <= now_utc:
                occurrence_key = _format_iso_utc(target_utc)
                if not occurrence_key:
                    continue

                # Check if already fired before crash/restart
                if self.db.has_occurrence_fired(item.id, occurrence_key):
                    continue

                diff_minutes = (now_utc - target_utc).total_seconds() / 60.0

                if diff_minutes <= MISSED_REMINDER_GRACE_MINUTES:
                    # Within grace window -> fire missed reminder!
                    self._fire_item(item, target_utc, is_missed_recovery=True)
                    recovered_count += 1
                else:
                    # Outside grace window -> mark as missed / overdue
                    if item.item_type == ItemType.TASK.value:
                        item.status = ItemStatus.OVERDUE.value
                        self.db.update_item(item, audit_action="overdue", details={"reason": f"Past {MISSED_REMINDER_GRACE_MINUTES}m grace window on startup"})
                    else:
                        item.status = ItemStatus.MISSED.value
                        self.db.update_item(item, audit_action="missed", details={"reason": f"Offline past {MISSED_REMINDER_GRACE_MINUTES}m grace window"})
                    log_msg = f"[SCHEDULE_RECOVERY] Expired item '{item.title}' marked {item.status} ({diff_minutes:.1f}m past due)"
                    logger.info(log_msg)
                    print(log_msg)

        if recovered_count > 0:
            logger.info(f"[SCHEDULE_RECOVERY] Startup recovery: fired {recovered_count} missed reminders within grace window.")

    def _run_loop(self):
        """
        Daemon thread loop with top-level exception handling preventing silent thread death (Section 4).
        """
        while self._running:
            t_start = time.perf_counter()
            try:
                # Leader lock check / renewal (Section 21)
                if self._leader_lock.try_acquire_or_renew():
                    self.is_leader = True
                    self.check_and_trigger()
                else:
                    self.is_leader = False
                    logger.debug("SchedulerEngine standby: leader lock held by another process.")
            except Exception as e:
                self.error_count += 1
                self.last_error = f"{type(e).__name__}: {str(e)}"
                logger.exception(f"[SCHEDULER_LOOP_ERROR] Error in scheduler tick: {e}")
                print(f"[SCHEDULER_LOOP_ERROR] Error in scheduler tick: {e}")
            finally:
                self.tick_count += 1
                self.last_tick_at = datetime.now(timezone.utc)
                self.last_tick_duration_ms = round((time.perf_counter() - t_start) * 1000, 2)

            time.sleep(self.check_interval_seconds)

    def check_and_trigger(self) -> List[Dict[str, Any]]:
        """
        Primary execution tick:
        Evaluates active items against current UTC time.
        Dispatches notifications and advances recurrence rules.
        """
        now_utc = datetime.now(timezone.utc)

        # Query all active items due up to right now
        due_items = self.db.list_items(status=ItemStatus.ACTIVE.value, to_utc=now_utc, limit=100)
        fired_payloads: List[Dict[str, Any]] = []

        for item in due_items:
            target_utc = item.get_effective_time_utc()
            if not target_utc or target_utc > now_utc:
                continue

            occurrence_str = _format_iso_utc(target_utc)
            if not occurrence_str:
                continue

            # DUPLICATE PREVENTION: Atomically check if occurrence already fired
            if self.db.has_occurrence_fired(item.id, occurrence_str):
                continue

            payload = self._fire_item(item, target_utc)
            if payload:
                fired_payloads.append(payload)

        return fired_payloads

    def _fire_item(
        self,
        item: ScheduleItem,
        target_utc: datetime,
        is_missed_recovery: bool = False
    ) -> Optional[Dict[str, Any]]:
        """
        Atomic firing pipeline executing the exact runtime sequence:
        1. [SCHEDULE_FIRE]
        2. [SCHEDULE_CLAIM] (DB atomic primary key insert)
        3. [TIME_AUDIT]
        4. [INAPP_NOTIFY]
        5. [WINDOWS_NOTIFY]
        6. [SCHEDULE_STATE]
        """
        occurrence_str = _format_iso_utc(target_utc)
        if not occurrence_str:
            return None

        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc)
        lateness_ms = round((now_utc - target_utc).total_seconds() * 1000, 1)

        # 1. SCHEDULE_FIRE Telemetry (Section 2)
        fire_log = (
            f"[SCHEDULE_FIRE] item_id={item.id} title=\"{item.title}\" "
            f"scheduled_utc={occurrence_str} now_utc={now_iso} lateness_ms={lateness_ms}"
        )
        logger.info(fire_log)
        print(fire_log)

        # 2. SCHEDULE_CLAIM Telemetry (Section 2 & 9)
        execution_key = f"{item.id}:{occurrence_str}"
        recorded = self.db.record_fired_occurrence(item.id, occurrence_str, status="fired")
        claim_log = f"[SCHEDULE_CLAIM] execution_key={execution_key} claimed={'true' if recorded else 'false'}"
        logger.info(claim_log)
        print(claim_log)

        if not recorded:
            # Already fired by concurrent worker or previous tick
            return None

        time_display = item.display_time()

        # 3. Time Audit Log (Section 6)
        time_audit_log = (
            f"[TIME_AUDIT] input_local_time=\"{time_display}\" timezone={item.timezone} "
            f"stored_utc={occurrence_str} due_eval_utc={now_iso}"
        )
        logger.info(time_audit_log)
        print(time_audit_log)

        item.notification_sent = True
        item.notification_sent_at = now_utc

        diff_seconds = (now_utc - target_utc).total_seconds()
        if is_missed_recovery:
            mins_ago = int(diff_seconds // 60)
            timing_label = f"Missed reminder ({mins_ago}m ago)"
        elif diff_seconds > 60:
            mins_ago = int(diff_seconds // 60)
            timing_label = f"Started {mins_ago}m ago"
        else:
            timing_label = "Due now"

        notification_id = f"notif_{item.id}_{int(now_utc.timestamp())}"
        notification_payload = {
            "notification_id": notification_id,
            "id": item.id,
            "title": item.title,
            "type": item.item_type,
            "display_time": time_display,
            "timing_label": timing_label,
            "description": item.description,
            "location": item.location,
            "priority": item.priority,
            "message": f"{item.title} ({time_display})",
            "fired_at_utc": now_iso,
            "is_missed_recovery": is_missed_recovery
        }

        # 4. INAPP_NOTIFY Telemetry (Section 2 & 8)
        with self._lock:
            self._pending_ui_notifications.append(notification_payload)
        inapp_log = f"[INAPP_NOTIFY] queued=true notification_id={notification_id}"
        logger.info(inapp_log)
        print(inapp_log)

        # 5. WINDOWS_NOTIFY Telemetry (Section 2 & 7)
        if self.enable_desktop_notifications:
            title_prefix = "⏰ Reminder" if item.item_type == ItemType.REMINDER.value else f"📋 {item.item_type.capitalize()}"
            body = f"{item.title}\n{timing_label} · {time_display}"

            def _notify_runner():
                res = send_windows_notification_sync(title_prefix, body)
                err_str = res.get("error") or "none"
                win_log = (
                    f"[WINDOWS_NOTIFY] attempted=true success={'true' if res['success'] else 'false'} "
                    f"backend={res['backend']} duration_ms={res['duration_ms']:.1f} error={err_str}"
                )
                logger.info(win_log)
                print(win_log)

            threading.Thread(target=_notify_runner, daemon=True, name="NexusWindowsNotifyRunner").start()
        else:
            win_log = "[WINDOWS_NOTIFY] attempted=false success=false backend=disabled duration_ms=0.0 error=disabled_by_config"
            logger.info(win_log)
            print(win_log)

        if self.on_reminder_fired:
            try:
                self.on_reminder_fired(notification_payload)
            except Exception as e:
                logger.error(f"Error in on_reminder_fired callback: {e}")

        # 6. SCHEDULE_STATE Update & Telemetry (Section 2)
        status_before = item.status
        if item.recurrence_rule:
            next_utc = compute_next_occurrence(item.recurrence_rule, target_utc, after_dt=now_utc)
            if next_utc:
                item.start_at_utc = next_utc
                item.notification_sent = False
                item.notification_sent_at = None
                item.notification_delivered = False
                self.db.update_item(
                    item,
                    audit_action="recurrence_advanced",
                    details={"previous_occurrence": occurrence_str, "next_occurrence": _format_iso_utc(next_utc)}
                )
            else:
                item.status = ItemStatus.COMPLETED.value
                item.completed_at = now_utc
                self.db.update_item(item, audit_action="completed", details={"reason": "Recurrence ended"})
        else:
            if item.item_type == ItemType.REMINDER.value:
                item.status = ItemStatus.COMPLETED.value
                item.completed_at = now_utc
                self.db.update_item(item, audit_action="completed", details={"reason": "One-time reminder fired"})
            else:
                self.db.update_item(item, audit_action="notification_sent")

        status_after = item.status
        state_log = f"[SCHEDULE_STATE] status_before={status_before} status_after={status_after}"
        logger.info(state_log)
        print(state_log)

        logger.info(f"Fired {item.item_type} '{item.title}' [ID: {item.id}] (occurrence: {occurrence_str})")
        return notification_payload

    # -----------------------------------------------------------------
    # SNOOZE (Section 29)
    # -----------------------------------------------------------------
    def snooze_item(
        self,
        item_id: str,
        minutes: int = 10,
        new_time_str: Optional[str] = None
    ) -> Optional[ScheduleItem]:
        """Snoozes an item by X minutes or to a specific new time."""
        item = self.db.get_item(item_id)
        if not item:
            return None

        now_utc = datetime.now(timezone.utc)
        if minutes > 0:
            new_target_utc = now_utc + timedelta(minutes=minutes)
        else:
            new_target_utc = now_utc + timedelta(minutes=10)

        item.start_at_utc = new_target_utc
        item.status = ItemStatus.ACTIVE.value
        item.notification_sent = False
        item.notification_sent_at = None
        item.notification_delivered = False

        res = self.db.update_item(
            item,
            audit_action="snoozed",
            details={"snooze_minutes": minutes, "new_time": item.display_time()}
        )
        logger.info(f"Snoozed item '{item.title}' [ID: {item.id}] for {minutes}m -> {item.display_time()}")
        return res

    # -----------------------------------------------------------------
    # IN-APP NOTIFICATIONS (Section 8)
    # -----------------------------------------------------------------
    def get_pending_notifications(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._pending_ui_notifications)

    def acknowledge_notifications(self, ids: List[str]) -> bool:
        if not ids:
            return True
        id_set = set(ids)
        with self._lock:
            self._pending_ui_notifications = [
                n for n in self._pending_ui_notifications
                if n.get("id") not in id_set and n.get("notification_id") not in id_set
            ]
        return True
