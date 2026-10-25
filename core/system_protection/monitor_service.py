"""
NEXUS Shield Phase 2: Central Security Monitoring Supervisor Service.

Orchestrates:
- ProcessMonitor (processes, PID reuse, creation/termination)
- StartupMonitor (registry and startup directories baseline drift, WOW6432Node)
- TaskMonitor (Windows Scheduled Tasks inventory & persistence drift)
- ServiceMonitor (Windows Services inventory & persistence drift)
- UsbMonitor (device connections/disconnections & pseudonymized identity)
- TrustedDeviceManager (owner-controlled trusted device classification)
- LoginMonitor (sessions, logins, and burst detection)
- ShieldEventStore (local SQLite persistent store with deduplication and retention)

Provides:
- Non-blocking daemon background worker loop
- Strict Failure Isolation (a failure in one monitor never impacts the others)
- Health reporting and execution latency metrics
- Safe, read-only query interfaces for HTTP endpoints
"""

import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .events import (
    SecurityEvent,
    EventType,
    EventSeverity,
    ProcessRecord,
    StartupRecord,
    UsbDeviceRecord,
    SessionRecord,
    TaskRecord,
    ServiceRecord,
    TrustedDeviceRecord,
)
from .event_store import ShieldEventStore
from .process_monitor import ProcessMonitor
from .startup_monitor import StartupMonitor
from .task_monitor import TaskMonitor
from .service_monitor import ServiceMonitor
from .usb_monitor import UsbMonitor
from .login_monitor import LoginMonitor
from .trusted_devices import TrustedDeviceManager, trusted_device_manager
from .models import _format_iso_utc

logger = logging.getLogger("nexus.shield.monitor_service")


class ShieldMonitorService:
    """Supervises and coordinates continuous read-only security monitoring."""

    def __init__(
        self,
        event_store: Optional[ShieldEventStore] = None,
        process_monitor: Optional[ProcessMonitor] = None,
        startup_monitor: Optional[StartupMonitor] = None,
        task_monitor: Optional[TaskMonitor] = None,
        service_monitor: Optional[ServiceMonitor] = None,
        usb_monitor: Optional[UsbMonitor] = None,
        login_monitor: Optional[LoginMonitor] = None,
        trusted_devices: Optional[TrustedDeviceManager] = None,
        tick_interval_sec: float = 1.0
    ):
        self.event_store = event_store or ShieldEventStore()
        self.process_monitor = process_monitor or ProcessMonitor()
        self.startup_monitor = startup_monitor or StartupMonitor()
        self.task_monitor = task_monitor or TaskMonitor()
        self.service_monitor = service_monitor or ServiceMonitor()
        self.usb_monitor = usb_monitor or UsbMonitor()
        self.login_monitor = login_monitor or LoginMonitor()
        self.trusted_devices = trusted_devices or trusted_device_manager

        self.tick_interval_sec = tick_interval_sec
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        # Telemetry & Health tracking
        self._monitor_statuses = {
            "process_monitor": "healthy",
            "startup_monitor": "healthy",
            "task_monitor": "healthy",
            "service_monitor": "healthy",
            "usb_monitor": "healthy",
            "login_monitor": "healthy",
        }
        self._timings_ms: Dict[str, float] = {
            "process_monitor_ms": 0.0,
            "startup_monitor_ms": 0.0,
            "task_monitor_ms": 0.0,
            "service_monitor_ms": 0.0,
            "usb_monitor_ms": 0.0,
            "login_monitor_ms": 0.0,
            "event_store_ms": 0.0,
        }
        self._errors: List[str] = []
        self._events_processed_total = 0
        self._events_deduplicated_total = 0

        # Schedule stagger counters
        self._last_process_tick = 0.0
        self._last_startup_tick = 0.0
        self._last_task_tick = 0.0
        self._last_service_tick = 0.0
        self._last_usb_tick = 0.0
        self._last_login_tick = 0.0

    def start(self) -> None:
        """Starts monitoring supervisor in a background daemon thread."""
        if self._running:
            return
        self._running = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._supervision_loop,
            name="NEXUSShieldMonitorThread",
            daemon=True
        )
        self._thread.start()
        logger.info("NEXUS Shield Phase 2 Monitoring Service started.")

    def stop(self) -> None:
        """Gracefully signals monitor thread to terminate."""
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        logger.info("NEXUS Shield Phase 2 Monitoring Service stopped.")

    def _supervision_loop(self) -> None:
        """Main non-blocking supervision tick loop."""
        while not self._stop_event.is_set():
            loop_start = time.time()

            try:
                # 1. Process Monitor (every 2.0s)
                if (loop_start - self._last_process_tick) >= 2.0:
                    self._run_isolated_monitor("process_monitor", self._tick_processes)
                    self._last_process_tick = time.time()

                # 2. USB Monitor (every 3.5s)
                if (loop_start - self._last_usb_tick) >= 3.5:
                    self._run_isolated_monitor("usb_monitor", self._tick_usb)
                    self._last_usb_tick = time.time()

                # 3. Startup Monitor (every 5.0s)
                if (loop_start - self._last_startup_tick) >= 5.0:
                    self._run_isolated_monitor("startup_monitor", self._tick_startup)
                    self._last_startup_tick = time.time()

                # 4. Login Monitor (every 4.0s)
                if (loop_start - self._last_login_tick) >= 4.0:
                    self._run_isolated_monitor("login_monitor", self._tick_login)
                    self._last_login_tick = time.time()

                # 5. Service Monitor (every 15.0s)
                if (loop_start - self._last_service_tick) >= 15.0:
                    self._run_isolated_monitor("service_monitor", self._tick_services)
                    self._last_service_tick = time.time()

                # 6. Task Monitor (every 30.0s)
                if (loop_start - self._last_task_tick) >= 30.0:
                    self._run_isolated_monitor("task_monitor", self._tick_tasks)
                    self._last_task_tick = time.time()

            except Exception as e:
                logger.error(f"Unexpected error in shield supervision loop: {e}", exc_info=True)

            self._stop_event.wait(timeout=self.tick_interval_sec)

    def _run_single_tick_test(self) -> None:
        """Helper for test harness to run one synchronous cycle across all monitors."""
        self._run_isolated_monitor("process_monitor", self._tick_processes)
        self._run_isolated_monitor("startup_monitor", self._tick_startup)
        self._run_isolated_monitor("usb_monitor", self._tick_usb)
        self._run_isolated_monitor("login_monitor", self._tick_login)
        self._run_isolated_monitor("service_monitor", self._tick_services)
        self._run_isolated_monitor("task_monitor", self._tick_tasks)

    def _run_isolated_monitor(self, name: str, func: Any) -> None:
        """Runs a monitor function with isolated error handling and latency tracking."""
        t0 = time.time()
        try:
            func()
            self._timings_ms[f"{name}_ms"] = round((time.time() - t0) * 1000.0, 2)
            self._monitor_statuses[name] = "healthy"
        except Exception as e:
            self._timings_ms[f"{name}_ms"] = round((time.time() - t0) * 1000.0, 2)
            self._monitor_statuses[name] = "degraded"
            err_msg = f"{name} error: {str(e)}"
            logger.warning(err_msg)
            if err_msg not in self._errors:
                self._errors.append(err_msg)
                if len(self._errors) > 10:
                    self._errors.pop(0)

    def _tick_processes(self) -> None:
        events = self.process_monitor.tick()
        self._record_events(events)

    def _tick_startup(self) -> None:
        events = self.startup_monitor.tick()
        self._record_events(events)

    def _tick_tasks(self) -> None:
        events = self.task_monitor.tick()
        self._record_events(events)

    def _tick_services(self) -> None:
        events = self.service_monitor.tick()
        self._record_events(events)

    def _tick_usb(self) -> None:
        events = self.usb_monitor.tick()
        self._record_events(events)

    def _tick_login(self) -> None:
        events = self.login_monitor.tick()
        self._record_events(events)

    def _record_events(self, events: List[SecurityEvent]) -> None:
        if not events:
            return
        t0 = time.time()
        for evt in events:
            self._events_processed_total += 1
            is_new = self.event_store.record_event(evt)
            if not is_new:
                self._events_deduplicated_total += 1
        self._timings_ms["event_store_ms"] = round((time.time() - t0) * 1000.0, 2)

    # -----------------------------------------------------------------
    # READ-ONLY QUERY INTERFACES FOR HTTP API
    # -----------------------------------------------------------------
    def get_events(
        self,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        since: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        evts = self.event_store.get_events(
            event_type=event_type,
            severity=severity,
            since=since,
            limit=limit
        )
        return [e.to_dict() for e in evts]

    def get_recent_events(self, limit: int = 20) -> List[Dict[str, Any]]:
        evts = self.event_store.get_recent_events(limit=limit)
        return [e.to_dict() for e in evts]

    def get_running_processes(self, limit: int = 100) -> List[Dict[str, Any]]:
        procs = self.process_monitor.get_running_processes(limit=limit)
        return [p.to_dict() for p in procs]

    def get_startup_entries(self) -> List[Dict[str, Any]]:
        entries = self.startup_monitor.get_startup_entries()
        return [e.to_dict() for e in entries]

    def get_scheduled_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        tasks = self.task_monitor.get_tasks(limit=limit)
        return [t.to_dict() for t in tasks]

    def get_services(self, limit: int = 100) -> List[Dict[str, Any]]:
        services = self.service_monitor.get_services(limit=limit)
        return [s.to_dict() for s in services]

    def get_connected_devices(self) -> List[Dict[str, Any]]:
        devs = self.usb_monitor.get_devices()
        return [d.to_dict() for d in devs]

    def get_recent_sessions(self) -> List[Dict[str, Any]]:
        sessions = self.login_monitor.get_session_records()
        return [s.to_dict() for s in sessions]

    def get_trusted_devices(self) -> List[Dict[str, Any]]:
        if not self.trusted_devices:
            return []
        devs = self.trusted_devices.list_trusted_devices()
        return [d.to_dict() for d in devs]

    def enroll_trusted_device(
        self,
        device_id: str,
        name: str,
        vendor_id: Optional[str] = None,
        product_id: Optional[str] = None,
        label: Optional[str] = None,
        enrolled_by: str = "owner",
        notes: Optional[str] = None
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        if not self.trusted_devices:
            return False, "Trusted device manager is uninitialized or unavailable in test mode", None
        success, msg, rec = self.trusted_devices.enroll_device(
            device_id=device_id,
            name=name,
            vendor_id=vendor_id,
            product_id=product_id,
            label=label,
            enrolled_by=enrolled_by,
            notes=notes
        )
        if success and rec:
            evt = SecurityEvent.create(
                event_type=EventType.TRUSTED_DEVICE_ENROLLED,
                title=f"Trusted Device Enrolled: {rec.name}",
                description=f"Device '{rec.name}' ({rec.device_id}) was enrolled into trusted registry by {enrolled_by}.",
                source="trusted_devices",
                severity=EventSeverity.INFO,
                subject=rec.name,
                metadata=rec.to_dict(),
                evidence={"device_id": rec.device_id, "enrolled_by": enrolled_by}
            )
            self.event_store.record_event(evt)
            return True, msg, rec.to_dict()
        return False, msg, None

    def revoke_trusted_device(
        self,
        device_id: str,
        revoked_by: str = "owner",
        reason: Optional[str] = None
    ) -> Tuple[bool, str]:
        if not self.trusted_devices:
            return False, "Trusted device manager is uninitialized or unavailable in test mode"
        success, msg = self.trusted_devices.revoke_device(
            device_id=device_id,
            revoked_by=revoked_by,
            reason=reason
        )
        if success:
            evt = SecurityEvent.create(
                event_type=EventType.TRUSTED_DEVICE_REVOKED,
                title=f"Trusted Device Revoked: {device_id}",
                description=f"Trust for device '{device_id}' was revoked by {revoked_by}. Reason: {reason or 'Owner revocation'}.",
                source="trusted_devices",
                severity=EventSeverity.MEDIUM,
                subject=device_id,
                metadata={"device_id": device_id, "revoked_by": revoked_by, "reason": reason},
                evidence={"device_id": device_id, "revoked_by": revoked_by}
            )
            self.event_store.record_event(evt)
        return success, msg

    def get_health(self) -> Dict[str, Any]:
        """Returns monitor health telemetry according to Section 24 specification."""
        last_event = self.event_store.get_last_event_time()
        cnt_24h = self.event_store.get_event_count_24h()

        return {
            "running": self._running,
            "process_monitor": self._monitor_statuses.get("process_monitor", "unknown"),
            "startup_monitor": self._monitor_statuses.get("startup_monitor", "unknown"),
            "task_monitor": self._monitor_statuses.get("task_monitor", "unknown"),
            "service_monitor": self._monitor_statuses.get("service_monitor", "unknown"),
            "usb_monitor": self._monitor_statuses.get("usb_monitor", "unknown"),
            "login_monitor": self._monitor_statuses.get("login_monitor", "unknown"),
            "last_event_at": last_event,
            "event_count_24h": cnt_24h,
            "timings_ms": dict(self._timings_ms),
            "events_processed": self._events_processed_total,
            "events_deduplicated": self._events_deduplicated_total,
            "login_details": self.login_monitor.get_status_info(),
            "task_details": self.task_monitor.get_status_info(),
            "service_details": self.service_monitor.get_status_info(),
            "errors": list(self._errors),
        }


# Global Singleton Service
shield_monitor_service = ShieldMonitorService()
