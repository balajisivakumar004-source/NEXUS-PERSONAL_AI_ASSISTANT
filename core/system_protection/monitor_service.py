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

    WARMUP_MAX_ATTEMPTS = 5
    WARMUP_RETRY_DELAYS_SEC = (2.0, 4.0, 8.0, 16.0)
    REAPER_RETRY_DELAYS_SEC = (0.0, 0.5, 1.0)
    REAPER_STARTUP_WAIT_TIMEOUT_S = 0.25
    SUPERVISION_STARTUP_WAIT_TIMEOUT_S = 0.25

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
        self.process_monitor = process_monitor or ProcessMonitor(initial_warmup=False)
        self.startup_monitor = startup_monitor or StartupMonitor()
        self.task_monitor = task_monitor or TaskMonitor()
        self.service_monitor = service_monitor or ServiceMonitor()
        self.usb_monitor = usb_monitor or UsbMonitor()
        self.login_monitor = login_monitor or LoginMonitor()
        self.trusted_devices = trusted_devices or trusted_device_manager

        self.tick_interval_sec = tick_interval_sec

        # Strict lock hierarchy:
        # 1. _lifecycle_lock (never held across start(), join(), wait(), sleep(), reset_baseline(), or SQLite I/O)
        # 2. _finalization_lock (acquired outside _lifecycle_lock; wraps ProcessMonitor.reset_baseline())
        # 3. _state_guard_lock / _event_drain_cond (shares _state_guard_lock)
        # 4. _event_write_lock (acquired outside _state_guard_lock around SQLite writes)
        self._lifecycle_lock = threading.Lock()
        self._finalization_lock = threading.Lock()
        self._state_guard_lock = threading.Lock()
        self._event_drain_cond = threading.Condition(self._state_guard_lock)
        self._event_write_lock = threading.Lock()

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lifecycle_id: int = 0
        self._mutation_epoch: int = 0
        self._service_status: str = "stopped"
        self._stop_cancelled_for_lifecycle: bool = True
        self._finalization_pending: bool = False
        self._finalization_completed: bool = True
        self._in_flight_event_writes: int = 0

        # Supervision-thread two-phase startup coordination state
        self._supervision_start_state: str = "UNASSIGNED"
        self._supervision_start_outcome: str = "UNRESOLVED"
        self._supervision_cancel_requested: bool = False
        self._supervision_start_gate: Optional[threading.Event] = None
        self._supervision_abort_ev: Optional[threading.Event] = None
        self._supervision_entered_ev: Optional[threading.Event] = None
        self._supervision_startup_done_ev: Optional[threading.Event] = None

        # Bounded ProcessMonitor warmup retry state
        self._process_warmup_failures: int = 0
        self._next_process_warmup_retry_at: float = 0.0
        self._process_warmup_exhausted: bool = False

        # One-shot reaper & two-phase startup ownership state
        self._reaper_lifecycle_id: Optional[int] = None
        self._reaper_attempt_seq: int = 0
        self._reaper_state: str = "UNASSIGNED"
        self._reaper_start_outcome: str = "UNRESOLVED"
        self._reaper_thread: Optional[threading.Thread] = None
        self._reaper_cancel_requested: bool = False
        self._reaper_start_gate: Optional[threading.Event] = None
        self._reaper_abort_ev: Optional[threading.Event] = None
        self._reaper_entered_ev: Optional[threading.Event] = None
        self._reaper_startup_done_ev: Optional[threading.Event] = None

        # Telemetry & Health tracking
        self._monitor_statuses = {
            "process_monitor": "healthy" if getattr(self.process_monitor, "_initialized", False) else "initializing",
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

    def _can_release_reaper_ownership_locked(
        self,
        lifecycle_id: Optional[int],
        attempt_seq: int,
        reaper_t: Optional[threading.Thread],
    ) -> bool:
        """Checks outcome-specific proof rules under _lifecycle_lock before clearing reaper ownership."""
        if (
            lifecycle_id is None
            or self._reaper_lifecycle_id != lifecycle_id
            or self._reaper_attempt_seq != attempt_seq
            or self._reaper_thread is not reaper_t
        ):
            return False
        if self._reaper_start_outcome == "NOT_INVOKED":
            return True
        if self._reaper_start_outcome == "INVOKED_RETURNED":
            return reaper_t is not None and not reaper_t.is_alive()
        if self._reaper_start_outcome == "INVOKED_AMBIGUOUS":
            entered_ev = self._reaper_entered_ev
            return (
                entered_ev is not None
                and entered_ev.is_set()
                and reaper_t is not None
                and not reaper_t.is_alive()
            )
        return False

    def _clear_reaper_ownership_locked(self) -> None:
        """Resets reaper ownership fields under _lifecycle_lock after proof rules pass."""
        self._reaper_thread = None
        self._reaper_lifecycle_id = None
        self._reaper_state = "UNASSIGNED"
        self._reaper_start_outcome = "UNRESOLVED"
        self._reaper_cancel_requested = False
        self._reaper_start_gate = None
        self._reaper_abort_ev = None
        self._reaper_entered_ev = None
        self._reaper_startup_done_ev = None

    def start(self) -> None:
        """Starts monitoring supervisor in a background daemon thread."""
        start_gate = threading.Event()
        abort_ev = threading.Event()
        entered_ev = threading.Event()
        startup_done_ev = threading.Event()
        committed = False
        start_invoked = False
        start_returned = False
        t: Optional[threading.Thread] = None
        lid = 0

        try:
            with self._lifecycle_lock:
                if self._running and self._service_status in ("starting", "running"):
                    return

                if (
                    self._reaper_thread is not None
                    and self._finalization_completed
                    and not self._finalization_pending
                    and self._reaper_state in ("COMPLETED", "ABORTED")
                    and self._can_release_reaper_ownership_locked(
                        self._reaper_lifecycle_id,
                        self._reaper_attempt_seq,
                        self._reaper_thread,
                    )
                ):
                    self._clear_reaper_ownership_locked()

                if (
                    not self._finalization_completed
                    or self._finalization_pending
                    or self._thread is not None
                    or self._supervision_start_state != "UNASSIGNED"
                    or self._reaper_lifecycle_id is not None
                    or self._reaper_thread is not None
                    or self._reaper_state != "UNASSIGNED"
                ):
                    raise RuntimeError(
                        "ShieldMonitorService cannot start: previous lifecycle cleanup is incomplete or unresolved."
                    )

                self._lifecycle_id += 1
                lid = self._lifecycle_id
                stop_event = threading.Event()
                self._stop_event = stop_event
                self._stop_cancelled_for_lifecycle = False
                self._finalization_completed = False
                self._finalization_pending = False
                self._service_status = "starting"
                self._running = True
                self._supervision_start_state = "STARTING"
                self._supervision_start_outcome = "UNRESOLVED"
                self._supervision_cancel_requested = False
                self._supervision_start_gate = start_gate
                self._supervision_abort_ev = abort_ev
                self._supervision_entered_ev = entered_ev
                self._supervision_startup_done_ev = startup_done_ev

                with self._state_guard_lock:
                    self._mutation_epoch += 1
                    epoch = self._mutation_epoch
                    self._process_warmup_failures = 0
                    self._next_process_warmup_retry_at = 0.0
                    self._process_warmup_exhausted = False
                    if not getattr(self.process_monitor, "_initialized", False):
                        self._monitor_statuses["process_monitor"] = "initializing"

                t = threading.Thread(
                    target=self._supervision_loop,
                    args=(lid, epoch, stop_event, start_gate, abort_ev, entered_ev),
                    name="NEXUSShieldMonitorThread",
                    daemon=True,
                )
                self._thread = t

            with self._lifecycle_lock:
                if (
                    self._lifecycle_id != lid
                    or self._thread is not t
                    or self._supervision_start_state != "STARTING"
                    or self._supervision_cancel_requested
                ):
                    return
                self._supervision_start_state = "START_COMMITTED"
                committed = True

            start_invoked = True
            t.start()
            start_returned = True
        finally:
            if t is not None:
                if not committed or not start_invoked:
                    with self._lifecycle_lock:
                        if self._lifecycle_id == lid and self._thread is t:
                            self._supervision_start_outcome = "NOT_INVOKED"
                            self._supervision_start_state = "UNASSIGNED"
                            self._supervision_cancel_requested = False
                            self._supervision_start_gate = None
                            self._supervision_abort_ev = None
                            self._supervision_entered_ev = None
                            self._supervision_startup_done_ev = None
                            self._thread = None
                            self._running = False
                            self._service_status = "stopped"
                            self._finalization_completed = True
                            self._finalization_pending = False
                    startup_done_ev.set()
                elif start_returned:
                    start_gate.set()
                    with self._lifecycle_lock:
                        if (
                            self._lifecycle_id == lid
                            and self._thread is t
                            and self._supervision_start_state == "START_COMMITTED"
                        ):
                            self._supervision_start_outcome = "INVOKED_RETURNED"
                            if self._supervision_cancel_requested:
                                self._supervision_start_state = "ABORT_REQUESTED"
                            else:
                                self._supervision_start_state = "ACTIVE"
                                self._service_status = "running"
                    startup_done_ev.set()
                else:
                    abort_ev.set()
                    start_gate.set()
                    stop_event.set()
                    with self._lifecycle_lock:
                        if self._lifecycle_id == lid and self._thread is t:
                            self._supervision_start_outcome = "INVOKED_AMBIGUOUS"
                            if entered_ev.is_set() or t.is_alive():
                                self._supervision_start_state = "ABORT_REQUESTED"
                            else:
                                self._supervision_start_state = "STARTUP_UNCERTAIN"
                            self._running = False
                            self._service_status = "degraded"
                            self._finalization_pending = True
                            self._finalization_completed = False
                    startup_done_ev.set()

        if start_returned:
            logger.info("NEXUS Shield Phase 2 Monitoring Service started.")

    def stop(self) -> None:
        """Gracefully signals monitor thread to terminate and confirms external drain/finalization."""
        with self._lifecycle_lock:
            if (
                self._service_status == "stopped"
                and self._finalization_completed
                and not self._finalization_pending
                and self._thread is None
                and self._supervision_start_state == "UNASSIGNED"
                and self._reaper_lifecycle_id is None
                and self._reaper_thread is None
                and self._reaper_state == "UNASSIGNED"
            ):
                return

            self._running = False
            if self._service_status not in ("stopped", "degraded"):
                self._service_status = "stopping"
            self._finalization_pending = True

            lid = self._lifecycle_id
            old_t = self._thread
            stop_event = self._stop_event
            sup_startup_done_ev = self._supervision_startup_done_ev
            if not self._stop_cancelled_for_lifecycle:
                self._stop_cancelled_for_lifecycle = True
                with self._state_guard_lock:
                    self._mutation_epoch += 1

            self._supervision_cancel_requested = True
            if self._supervision_abort_ev is not None:
                self._supervision_abort_ev.set()

        stop_event.set()

        if old_t is not None:
            if sup_startup_done_ev is not None:
                sup_startup_done_ev.wait(timeout=self.SUPERVISION_STARTUP_WAIT_TIMEOUT_S)

            with self._lifecycle_lock:
                sup_matches = (self._lifecycle_id == lid and self._thread is old_t)
                sup_outcome = self._supervision_start_outcome if sup_matches else "NONE"
                sup_entered_ev = self._supervision_entered_ev if sup_matches else None
                sup_abort_ev = self._supervision_abort_ev if sup_matches else None
                sup_start_gate = self._supervision_start_gate if sup_matches else None

            if sup_matches:
                sup_entered = sup_entered_ev is not None and sup_entered_ev.is_set()
                if sup_outcome == "UNRESOLVED" or (sup_outcome == "INVOKED_AMBIGUOUS" and not sup_entered):
                    with self._lifecycle_lock:
                        if self._lifecycle_id == lid and not self._finalization_completed:
                            self._service_status = "degraded"
                            self._finalization_pending = True
                    return

                if old_t is not threading.current_thread() and (sup_entered or old_t.is_alive()):
                    if sup_abort_ev is not None:
                        sup_abort_ev.set()
                    if sup_start_gate is not None:
                        sup_start_gate.set()
                    old_t.join()

        with self._event_drain_cond:
            while self._in_flight_event_writes > 0:
                self._event_drain_cond.wait()

        # Re-read current reaper ownership AFTER supervision thread termination and event drain.
        with self._lifecycle_lock:
            reaper_lid = self._reaper_lifecycle_id
            reaper_seq = self._reaper_attempt_seq
            reaper_t = self._reaper_thread
            startup_done_ev = self._reaper_startup_done_ev
            abort_ev = self._reaper_abort_ev
            if reaper_lid == lid:
                self._reaper_cancel_requested = True
                if abort_ev is not None:
                    abort_ev.set()
                if self._reaper_state == "STARTING":
                    self._reaper_state = "ABORT_REQUESTED"

        if reaper_lid is not None:
            if startup_done_ev is not None:
                startup_done_ev.wait(timeout=self.REAPER_STARTUP_WAIT_TIMEOUT_S)

            with self._lifecycle_lock:
                still_matches = (
                    self._reaper_lifecycle_id == reaper_lid
                    and self._reaper_attempt_seq == reaper_seq
                    and self._reaper_thread is reaper_t
                )
                outcome = self._reaper_start_outcome if still_matches else "NONE"
                entered_ev = self._reaper_entered_ev if still_matches else None
                abort_ev = self._reaper_abort_ev if still_matches else None
                start_gate = self._reaper_start_gate if still_matches else None

            if still_matches:
                entered = entered_ev is not None and entered_ev.is_set()
                if outcome == "UNRESOLVED" or (outcome == "INVOKED_AMBIGUOUS" and not entered):
                    with self._lifecycle_lock:
                        if self._lifecycle_id == lid and not self._finalization_completed:
                            self._service_status = "degraded"
                            self._finalization_pending = True
                    return

                if reaper_t is not None and reaper_t is not threading.current_thread():
                    if entered or reaper_t.is_alive():
                        if abort_ev is not None:
                            abort_ev.set()
                        if start_gate is not None:
                            start_gate.set()
                        reaper_t.join()

        finalized = self._try_finalize_lifecycle(lid)
        if finalized and reaper_lid is not None:
            with self._lifecycle_lock:
                if self._can_release_reaper_ownership_locked(reaper_lid, reaper_seq, reaper_t):
                    self._clear_reaper_ownership_locked()

        if finalized:
            logger.info("NEXUS Shield Phase 2 Monitoring Service stopped.")

    def _try_finalize_lifecycle(self, lifecycle_id: int) -> bool:
        """Idempotently resets lifecycle baseline and marks stopped after thread exit and write drain."""
        with self._finalization_lock:
            with self._lifecycle_lock:
                if self._lifecycle_id != lifecycle_id:
                    return False
                if self._finalization_completed:
                    return True
                if self._thread is not None:
                    sup_entered = self._supervision_entered_ev is not None and self._supervision_entered_ev.is_set()
                    if self._supervision_start_outcome == "UNRESOLVED" or (
                        self._supervision_start_outcome == "INVOKED_AMBIGUOUS" and not sup_entered
                    ):
                        return False
                    if self._thread.is_alive():
                        return False
                with self._event_drain_cond:
                    if self._in_flight_event_writes > 0:
                        return False

            try:
                if hasattr(self.process_monitor, "reset_baseline"):
                    self.process_monitor.reset_baseline()
            except Exception as e:
                logger.error(f"Failed to reset ProcessMonitor baseline during finalization: {e}", exc_info=True)
                with self._lifecycle_lock:
                    if self._lifecycle_id == lifecycle_id and not self._finalization_completed:
                        self._finalization_pending = True
                        self._service_status = "degraded"
                return False

            with self._lifecycle_lock:
                if self._lifecycle_id != lifecycle_id:
                    return False
                with self._state_guard_lock:
                    self._monitor_statuses["process_monitor"] = "stopped"
                    self._process_warmup_failures = 0
                    self._next_process_warmup_retry_at = 0.0
                    self._process_warmup_exhausted = False
                self._thread = None
                self._supervision_start_state = "UNASSIGNED"
                self._supervision_start_outcome = "UNRESOLVED"
                self._supervision_cancel_requested = False
                self._supervision_start_gate = None
                self._supervision_abort_ev = None
                self._supervision_entered_ev = None
                self._supervision_startup_done_ev = None
                self._running = False
                self._finalization_completed = True
                self._finalization_pending = False
                self._service_status = "stopped"
            return True

    def _ensure_reaper_started(self, lifecycle_id: int) -> None:
        """Spawns at most one lifecycle reaper using two-phase commit and outcome tracking."""
        startup_done_ev = threading.Event()
        start_gate = threading.Event()
        abort_ev = threading.Event()
        entered_ev = threading.Event()
        committed = False
        start_invoked = False
        start_returned = False
        reaper_t: Optional[threading.Thread] = None
        seq = 0

        try:
            with self._lifecycle_lock:
                if (
                    self._lifecycle_id != lifecycle_id
                    or self._finalization_completed
                    or self._reaper_lifecycle_id is not None
                    or self._reaper_state != "UNASSIGNED"
                ):
                    return
                self._reaper_attempt_seq += 1
                seq = self._reaper_attempt_seq
                self._reaper_lifecycle_id = lifecycle_id
                self._reaper_state = "RESERVED"
                self._reaper_start_outcome = "UNRESOLVED"
                self._reaper_cancel_requested = False
                self._reaper_startup_done_ev = startup_done_ev
                self._reaper_start_gate = start_gate
                self._reaper_abort_ev = abort_ev
                self._reaper_entered_ev = entered_ev
                old_t = self._thread

                reaper_t = threading.Thread(
                    target=self._reaper_worker,
                    args=(lifecycle_id, seq, old_t, start_gate, abort_ev, entered_ev),
                    name=f"NEXUSShieldReaper-{lifecycle_id}-{seq}",
                    daemon=True,
                )
                self._reaper_thread = reaper_t
                self._reaper_state = "STARTING"

            with self._lifecycle_lock:
                if (
                    self._reaper_lifecycle_id != lifecycle_id
                    or self._reaper_attempt_seq != seq
                    or self._reaper_state != "STARTING"
                    or self._reaper_cancel_requested
                ):
                    return
                self._reaper_state = "START_COMMITTED"
                committed = True

            start_invoked = True
            reaper_t.start()
            start_returned = True
        except BaseException:
            pass
        finally:
            if not committed or not start_invoked:
                with self._lifecycle_lock:
                    if self._reaper_lifecycle_id == lifecycle_id and self._reaper_attempt_seq == seq:
                        self._reaper_start_outcome = "NOT_INVOKED"
                        self._clear_reaper_ownership_locked()
                startup_done_ev.set()
            elif start_returned:
                start_gate.set()
                with self._lifecycle_lock:
                    if (
                        self._reaper_lifecycle_id == lifecycle_id
                        and self._reaper_attempt_seq == seq
                        and self._reaper_state == "START_COMMITTED"
                    ):
                        self._reaper_start_outcome = "INVOKED_RETURNED"
                        self._reaper_state = "ABORT_REQUESTED" if self._reaper_cancel_requested else "ACTIVE"
                startup_done_ev.set()
            else:
                abort_ev.set()
                start_gate.set()
                with self._lifecycle_lock:
                    if self._reaper_lifecycle_id == lifecycle_id and self._reaper_attempt_seq == seq:
                        self._reaper_start_outcome = "INVOKED_AMBIGUOUS"
                        if reaper_t is not None and (entered_ev.is_set() or reaper_t.is_alive()):
                            self._reaper_state = "ABORT_REQUESTED"
                        else:
                            self._reaper_state = "STARTUP_UNCERTAIN"
                startup_done_ev.set()

    def _reaper_worker(
        self,
        lifecycle_id: int,
        attempt_seq: int,
        old_t: Optional[threading.Thread],
        start_gate: threading.Event,
        abort_ev: threading.Event,
        entered_ev: threading.Event,
    ) -> None:
        """Waits for old supervision thread exit and event drain, then runs bounded finalization."""
        entered_ev.set()
        final_state = "COMPLETED"
        try:
            start_gate.wait()
            if abort_ev.is_set():
                final_state = "ABORTED"
                return

            if old_t is not None and old_t is not threading.current_thread():
                old_t.join()

            with self._event_drain_cond:
                while self._in_flight_event_writes > 0:
                    self._event_drain_cond.wait()

            for delay in self.REAPER_RETRY_DELAYS_SEC:
                if abort_ev.is_set():
                    final_state = "ABORTED"
                    return
                if delay > 0.0:
                    time.sleep(delay)
                if abort_ev.is_set():
                    final_state = "ABORTED"
                    return
                if self._try_finalize_lifecycle(lifecycle_id):
                    return

            with self._lifecycle_lock:
                if self._lifecycle_id == lifecycle_id and not self._finalization_completed:
                    self._finalization_pending = True
                    self._service_status = "degraded"
        except BaseException:
            final_state = "ABORTED"
            with self._lifecycle_lock:
                if self._lifecycle_id == lifecycle_id and not self._finalization_completed:
                    self._finalization_pending = True
                    self._service_status = "degraded"
        finally:
            with self._lifecycle_lock:
                if self._reaper_lifecycle_id == lifecycle_id and self._reaper_attempt_seq == attempt_seq:
                    self._reaper_state = final_state

    def _supervision_loop(
        self,
        lifecycle_id: Optional[int] = None,
        mutation_epoch: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
        start_gate: Optional[threading.Event] = None,
        abort_ev: Optional[threading.Event] = None,
        entered_ev: Optional[threading.Event] = None,
    ) -> None:
        """Main non-blocking supervision tick loop."""
        if entered_ev is not None:
            entered_ev.set()
        lid = self._lifecycle_id if lifecycle_id is None else lifecycle_id
        epoch = self._mutation_epoch if mutation_epoch is None else mutation_epoch
        ev = self._stop_event if stop_event is None else stop_event

        try:
            if start_gate is not None:
                start_gate.wait()
            if abort_ev is not None and abort_ev.is_set():
                return

            while not ev.is_set():
                loop_start = time.time()

                try:
                    # 1. Process Monitor (every 2.0s)
                    if (loop_start - self._last_process_tick) >= 2.0:
                        self._run_isolated_monitor(
                            "process_monitor",
                            lambda: self._tick_processes(mutation_epoch=epoch, stop_event=ev),
                            mutation_epoch=epoch,
                        )
                        self._last_process_tick = time.time()

                    # 2. USB Monitor (every 3.5s)
                    if (loop_start - self._last_usb_tick) >= 3.5:
                        self._run_isolated_monitor(
                            "usb_monitor",
                            lambda: self._tick_usb(mutation_epoch=epoch),
                            mutation_epoch=epoch,
                        )
                        self._last_usb_tick = time.time()

                    # 3. Startup Monitor (every 5.0s)
                    if (loop_start - self._last_startup_tick) >= 5.0:
                        self._run_isolated_monitor(
                            "startup_monitor",
                            lambda: self._tick_startup(mutation_epoch=epoch),
                            mutation_epoch=epoch,
                        )
                        self._last_startup_tick = time.time()

                    # 4. Login Monitor (every 4.0s)
                    if (loop_start - self._last_login_tick) >= 4.0:
                        self._run_isolated_monitor(
                            "login_monitor",
                            lambda: self._tick_login(mutation_epoch=epoch),
                            mutation_epoch=epoch,
                        )
                        self._last_login_tick = time.time()

                    # 5. Service Monitor (every 15.0s)
                    if (loop_start - self._last_service_tick) >= 15.0:
                        self._run_isolated_monitor(
                            "service_monitor",
                            lambda: self._tick_services(mutation_epoch=epoch),
                            mutation_epoch=epoch,
                        )
                        self._last_service_tick = time.time()

                    # 6. Task Monitor (every 30.0s)
                    if (loop_start - self._last_task_tick) >= 30.0:
                        self._run_isolated_monitor(
                            "task_monitor",
                            lambda: self._tick_tasks(mutation_epoch=epoch),
                            mutation_epoch=epoch,
                        )
                        self._last_task_tick = time.time()

                except Exception as e:
                    logger.error(f"Unexpected error in shield supervision loop: {e}", exc_info=True)

                ev.wait(timeout=self.tick_interval_sec)
        finally:
            with self._lifecycle_lock:
                if self._lifecycle_id == lid and not self._finalization_completed:
                    self._running = False
                    if self._service_status not in ("stopped", "degraded"):
                        self._service_status = "stopping"
                    self._finalization_pending = True
                    if not self._stop_cancelled_for_lifecycle:
                        self._stop_cancelled_for_lifecycle = True
                        with self._state_guard_lock:
                            self._mutation_epoch += 1
            self._ensure_reaper_started(lid)

    def _run_single_tick_test(self) -> None:
        """Helper for test harness to run one synchronous cycle across all monitors."""
        self._run_isolated_monitor("process_monitor", self._tick_processes)
        self._run_isolated_monitor("startup_monitor", self._tick_startup)
        self._run_isolated_monitor("usb_monitor", self._tick_usb)
        self._run_isolated_monitor("login_monitor", self._tick_login)
        self._run_isolated_monitor("service_monitor", self._tick_services)
        self._run_isolated_monitor("task_monitor", self._tick_tasks)

    def _run_isolated_monitor(self, name: str, func: Any, mutation_epoch: Optional[int] = None) -> None:
        """Runs a monitor function with isolated error handling and epoch-safe latency tracking."""
        with self._state_guard_lock:
            effective_epoch = self._mutation_epoch if mutation_epoch is None else mutation_epoch
            if self._mutation_epoch != effective_epoch:
                return
        t0 = time.time()
        try:
            func()
            elapsed = round((time.time() - t0) * 1000.0, 2)
            with self._state_guard_lock:
                if self._mutation_epoch == effective_epoch:
                    self._timings_ms[f"{name}_ms"] = elapsed
                    if name == "process_monitor" and not getattr(self.process_monitor, "_initialized", False):
                        self._monitor_statuses[name] = "initializing"
                    else:
                        self._monitor_statuses[name] = "healthy"
        except Exception as e:
            elapsed = round((time.time() - t0) * 1000.0, 2)
            err_msg = f"{name} error: {str(e)}"
            logger.warning(err_msg)
            with self._state_guard_lock:
                if self._mutation_epoch == effective_epoch:
                    self._timings_ms[f"{name}_ms"] = elapsed
                    self._monitor_statuses[name] = "degraded"
                    if err_msg not in self._errors:
                        self._errors.append(err_msg)
                        if len(self._errors) > 10:
                            self._errors.pop(0)

    def _tick_processes(
        self,
        mutation_epoch: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        with self._state_guard_lock:
            effective_epoch = self._mutation_epoch if mutation_epoch is None else mutation_epoch
            if self._mutation_epoch != effective_epoch:
                return
            ev = self._stop_event if stop_event is None else stop_event
            if ev.is_set():
                return

        if not getattr(self.process_monitor, "_initialized", False) and hasattr(self.process_monitor, "ensure_initialized"):
            with self._state_guard_lock:
                if self._mutation_epoch != effective_epoch or ev.is_set():
                    return
                if self._process_warmup_exhausted:
                    raise RuntimeError("ProcessMonitor baseline warmup exhausted after 5 attempts")
                if time.monotonic() < self._next_process_warmup_retry_at:
                    return

            ok = False
            warmup_exc: Optional[Exception] = None
            try:
                ok = self.process_monitor.ensure_initialized(stop_event=ev)
            except Exception as e:
                warmup_exc = e

            if ok:
                with self._state_guard_lock:
                    if self._mutation_epoch == effective_epoch:
                        self._process_warmup_failures = 0
                        self._next_process_warmup_retry_at = 0.0
                        self._process_warmup_exhausted = False
                return

            with self._state_guard_lock:
                if self._mutation_epoch != effective_epoch or ev.is_set():
                    return
                self._process_warmup_failures += 1
                failures = self._process_warmup_failures
                if failures >= self.WARMUP_MAX_ATTEMPTS:
                    self._process_warmup_exhausted = True
                    self._next_process_warmup_retry_at = float("inf")
                    if warmup_exc is not None:
                        raise RuntimeError(
                            f"ProcessMonitor baseline warmup exhausted after {failures} attempts: {warmup_exc}"
                        ) from warmup_exc
                    raise RuntimeError(f"ProcessMonitor baseline warmup exhausted after {failures} attempts")
                delay = self.WARMUP_RETRY_DELAYS_SEC[failures - 1]
                self._next_process_warmup_retry_at = time.monotonic() + delay
                if warmup_exc is not None:
                    raise RuntimeError(
                        f"ProcessMonitor baseline warmup aborted or incomplete (attempt {failures}/{self.WARMUP_MAX_ATTEMPTS}): {warmup_exc}"
                    ) from warmup_exc
                raise RuntimeError(
                    f"ProcessMonitor baseline warmup aborted or incomplete (attempt {failures}/{self.WARMUP_MAX_ATTEMPTS})"
                )

        events = self.process_monitor.tick()
        self._record_events(events, mutation_epoch=effective_epoch)

    def _tick_startup(self, mutation_epoch: Optional[int] = None) -> None:
        events = self.startup_monitor.tick()
        self._record_events(events, mutation_epoch=mutation_epoch)

    def _tick_tasks(self, mutation_epoch: Optional[int] = None) -> None:
        events = self.task_monitor.tick()
        self._record_events(events, mutation_epoch=mutation_epoch)

    def _tick_services(self, mutation_epoch: Optional[int] = None) -> None:
        events = self.service_monitor.tick()
        self._record_events(events, mutation_epoch=mutation_epoch)

    def _tick_usb(self, mutation_epoch: Optional[int] = None) -> None:
        events = self.usb_monitor.tick()
        self._record_events(events, mutation_epoch=mutation_epoch)

    def _tick_login(self, mutation_epoch: Optional[int] = None) -> None:
        events = self.login_monitor.tick()
        self._record_events(events, mutation_epoch=mutation_epoch)

    def _record_events(self, events: List[SecurityEvent], mutation_epoch: Optional[int] = None) -> None:
        if not events:
            return
        with self._state_guard_lock:
            effective_epoch = self._mutation_epoch if mutation_epoch is None else mutation_epoch
            if self._mutation_epoch != effective_epoch:
                return

        t0 = time.time()
        for evt in events:
            with self._event_drain_cond:
                if self._mutation_epoch != effective_epoch:
                    return
                self._in_flight_event_writes += 1
                self._events_processed_total += 1
            try:
                with self._event_write_lock:
                    is_new = self.event_store.record_event(evt)
                if not is_new:
                    with self._state_guard_lock:
                        if self._mutation_epoch == effective_epoch:
                            self._events_deduplicated_total += 1
            finally:
                with self._event_drain_cond:
                    if self._in_flight_event_writes > 0:
                        self._in_flight_event_writes -= 1
                    if self._in_flight_event_writes == 0:
                        self._event_drain_cond.notify_all()

        elapsed = round((time.time() - t0) * 1000.0, 2)
        with self._state_guard_lock:
            if self._mutation_epoch == effective_epoch:
                self._timings_ms["event_store_ms"] = elapsed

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
            with self._event_write_lock:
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
            with self._event_write_lock:
                self.event_store.record_event(evt)
        return success, msg

    def get_health(self) -> Dict[str, Any]:
        """Returns monitor health telemetry according to Section 24 specification."""
        last_event = self.event_store.get_last_event_time()
        cnt_24h = self.event_store.get_event_count_24h()

        with self._state_guard_lock:
            running = self._running
            statuses = dict(self._monitor_statuses)
            timings = dict(self._timings_ms)
            processed = self._events_processed_total
            deduplicated = self._events_deduplicated_total
            errors = list(self._errors)

        return {
            "running": running,
            "process_monitor": statuses.get("process_monitor", "unknown"),
            "startup_monitor": statuses.get("startup_monitor", "unknown"),
            "task_monitor": statuses.get("task_monitor", "unknown"),
            "service_monitor": statuses.get("service_monitor", "unknown"),
            "usb_monitor": statuses.get("usb_monitor", "unknown"),
            "login_monitor": statuses.get("login_monitor", "unknown"),
            "last_event_at": last_event,
            "event_count_24h": cnt_24h,
            "timings_ms": timings,
            "events_processed": processed,
            "events_deduplicated": deduplicated,
            "login_details": self.login_monitor.get_status_info(),
            "task_details": self.task_monitor.get_status_info(),
            "service_details": self.service_monitor.get_status_info(),
            "errors": errors,
        }


# Global Singleton Service
shield_monitor_service = ShieldMonitorService()
