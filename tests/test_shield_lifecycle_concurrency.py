"""
tests/test_shield_lifecycle_concurrency.py
Dedicated deterministic concurrency test suite for NEXUS Shield lifecycle reliability:
- Supervision-thread two-phase startup ownership & join-before-start prevention
- Reaper lifecycle ownership, post-join discovery, external termination, & retry recovery
- Event-write admission, in-flight accounting, and drain before baseline reset
- ProcessMonitor warmup cancellation, atomic snapshot publication, & bounded 5-attempt backoff
- End-to-end lifecycle integration, concurrent start/stop, and health transitions

Strict isolation: uses NEXUS_TEST_MODE=1 and disposable temp directories only.
Note on simulated ambiguous startup: tests patching Thread.start() to raise
BaseException without spawning an OS thread simulate pre-bootstrap ambiguity at the
Python API level and verify the fail-closed invariant; they do not prove OS-level
thread non-existence.
"""

import atexit
import os
import shutil
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

# Save original environment state before isolated module setup
_ENV_KEYS = (
    "NEXUS_TEST_MODE",
    "NEXUS_TEST_DATA_DIR",
    "NEXUS_SHIELD_DIR",
    "NEXUS_ALLOW_LIVE_PROVIDERS",
)
_SAVED_ENV = {k: os.environ.get(k) for k in _ENV_KEYS}
_CREATED_MODULE_ROOT = False
_MODULE_TMP_ROOT = None

try:
    _MODULE_TMP_ROOT = os.environ.get("NEXUS_TEST_DATA_DIR")
    if not _MODULE_TMP_ROOT:
        _MODULE_TMP_ROOT = tempfile.mkdtemp(prefix="nexus_shield_lifecycle_conc_")
        _CREATED_MODULE_ROOT = True
        os.environ["NEXUS_TEST_DATA_DIR"] = _MODULE_TMP_ROOT
        atexit.register(shutil.rmtree, _MODULE_TMP_ROOT, True)

    _SHIELD_TMP_DIR = os.path.join(_MODULE_TMP_ROOT, "shield")
    os.makedirs(_SHIELD_TMP_DIR, exist_ok=True)
    os.environ.setdefault("NEXUS_TEST_MODE", "1")
    os.environ.setdefault("NEXUS_SHIELD_DIR", _SHIELD_TMP_DIR)
    os.environ.setdefault("NEXUS_ALLOW_LIVE_PROVIDERS", "0")
except BaseException:
    for _k, _v in _SAVED_ENV.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v
    if _CREATED_MODULE_ROOT and _MODULE_TMP_ROOT:
        shutil.rmtree(_MODULE_TMP_ROOT, ignore_errors=True)
    raise


def tearDownModule():
    """Restores exact original environment variables, removing any that were originally absent."""
    for k, v in _SAVED_ENV.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _join_tracked_threads(test_case: unittest.TestCase, threads) -> None:
    """Joins every tracked helper thread with bounded timeout and fails if any remains alive."""
    alive = []
    for t in threads:
        if t.is_alive():
            t.join(timeout=2.0)
        if t.is_alive():
            alive.append(t.name)
    test_case.assertEqual(alive, [], f"Helper thread(s) failed to terminate before cleanup: {alive}")

from core.system_protection.events import EventSeverity, EventType, ProcessRecord, SecurityEvent
from core.system_protection.event_store import ShieldEventStore
from core.system_protection.monitor_service import ShieldMonitorService
from core.system_protection.process_monitor import ProcessMonitor


def _make_stub_monitors():
    """Creates non-blocking stub monitors returning empty tick lists."""
    pm = ProcessMonitor(initial_warmup=False)
    pm._initialized = True
    pm.tick = MagicMock(return_value=[])

    def _empty_monitor():
        m = MagicMock()
        m.tick.return_value = []
        m.get_status_info.return_value = {}
        return m

    return pm, _empty_monitor(), _empty_monitor(), _empty_monitor(), _empty_monitor(), _empty_monitor()


def _make_isolated_service(tmp_dir: str, process_monitor=None, event_store=None) -> ShieldMonitorService:
    pm, sm, tm, svm, um, lm = _make_stub_monitors()
    if process_monitor is not None:
        pm = process_monitor
    if event_store is None:
        event_store = ShieldEventStore(db_path=os.path.join(tmp_dir, "events.db"))
    return ShieldMonitorService(
        event_store=event_store,
        process_monitor=pm,
        startup_monitor=sm,
        task_monitor=tm,
        service_monitor=svm,
        usb_monitor=um,
        login_monitor=lm,
        trusted_devices=None,
        tick_interval_sec=0.05,
    )


class _LifecycleLockHook:
    """Proxy lock invoking a callback once on a chosen __exit__ without changing production code."""

    def __init__(self, real_lock: threading.Lock, target_exit_count: int, on_exit):
        self._real = real_lock
        self._target = target_exit_count
        self._on_exit = on_exit
        self._exits = 0

    def __enter__(self):
        return self._real.__enter__()

    def __exit__(self, exc_type, exc_val, exc_tb):
        res = self._real.__exit__(exc_type, exc_val, exc_tb)
        self._exits += 1
        if self._exits == self._target:
            self._on_exit()
        return res

    def acquire(self, *args, **kwargs):
        return self._real.acquire(*args, **kwargs)

    def release(self):
        return self._real.release()


class TestSupervisionStartupOwnership(unittest.TestCase):
    """Covers supervision-thread startup ownership (Cases 1-7)."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(dir=_SHIELD_TMP_DIR)
        self.svc = _make_isolated_service(self.tmp_dir)
        self.threads = []

    def tearDown(self):
        try:
            if self.svc._supervision_start_outcome not in ("UNRESOLVED", "INVOKED_AMBIGUOUS") and (
                self.svc._reaper_start_outcome not in ("UNRESOLVED", "INVOKED_AMBIGUOUS")
            ):
                self.svc.stop()
        finally:
            _join_tracked_threads(self, self.threads)
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_stop_between_assignment_and_thread_start_skips_join(self):
        """Cases 1 & 6: stop() between self._thread = t and t.start() cancels pre-commit without join()."""
        assigned_ev = threading.Event()
        stop_done_ev = threading.Event()
        start_called = []
        join_called = []

        real_thread_cls = threading.Thread

        class SpyThread(real_thread_cls):
            def start(self):
                start_called.append(True)
                return super().start()

            def join(self, timeout=None):
                join_called.append(True)
                return super().join(timeout=timeout)

        def _pause_after_assign():
            assigned_ev.set()
            self.assertTrue(stop_done_ev.wait(timeout=2.0), "stop() deadlocked waiting on startup")

        self.svc._lifecycle_lock = _LifecycleLockHook(self.svc._lifecycle_lock, 1, _pause_after_assign)

        def _run_stop():
            self.assertTrue(assigned_ev.wait(timeout=2.0))
            self.svc.stop()
            stop_done_ev.set()

        stopper = threading.Thread(target=_run_stop, daemon=True)
        self.threads.append(stopper)
        stopper.start()

        with patch("core.system_protection.monitor_service.threading.Thread", SpyThread):
            self.svc.start()

        stopper.join(timeout=2.0)
        self.assertFalse(stopper.is_alive())
        self.assertEqual(start_called, [], "Pre-commit cancel must prevent Thread.start()")
        self.assertEqual(join_called, [], "Unstarted thread must never be joined")
        self.assertIsNone(self.svc._thread)
        self.assertEqual(self.svc._service_status, "stopped")
        self.assertTrue(self.svc._finalization_completed)

    def test_02_stop_while_thread_start_in_progress(self):
        """Cases 2 & 5: stop() during Thread.start() waits on startup_done_ev then joins cleanly."""
        in_start_ev = threading.Event()
        stop_cancelled_ev = threading.Event()
        allow_start_return_ev = threading.Event()
        stop_finished_ev = threading.Event()
        real_thread_cls = threading.Thread

        class BlockingStartThread(real_thread_cls):
            def start(self):
                in_start_ev.set()
                self.assert_ok = allow_start_return_ev.wait(timeout=2.0)
                return super().start()

        # Hook _supervision_abort_ev.set() deterministically when stop() enters cancellation
        def _run_stop():
            self.assertTrue(in_start_ev.wait(timeout=2.0))
            with self.svc._lifecycle_lock:
                abort_ev = self.svc._supervision_abort_ev
            if abort_ev is not None:
                orig_abort_set = abort_ev.set

                def _signaling_abort_set():
                    orig_abort_set()
                    stop_cancelled_ev.set()

                abort_ev.set = _signaling_abort_set
            self.svc.stop()
            stop_finished_ev.set()

        stopper = threading.Thread(target=_run_stop, daemon=True, name="stopper-t02")
        self.threads.append(stopper)
        stopper.start()

        def _release_start():
            self.assertTrue(in_start_ev.wait(timeout=2.0))
            self.assertTrue(stop_cancelled_ev.wait(timeout=2.0), "stop() did not enter cancellation path")
            allow_start_return_ev.set()

        releaser = threading.Thread(target=_release_start, daemon=True, name="releaser-t02")
        self.threads.append(releaser)
        releaser.start()

        with patch("core.system_protection.monitor_service.threading.Thread", BlockingStartThread):
            self.svc.start()

        self.assertTrue(stop_finished_ev.wait(timeout=3.0), "stop() did not complete after Thread.start() returned")
        stopper.join(timeout=2.0)
        releaser.join(timeout=2.0)
        self.assertFalse(stopper.is_alive())
        self.assertFalse(releaser.is_alive())
        self.assertIsNone(self.svc._thread)
        self.assertEqual(self.svc._service_status, "stopped")
        self.assertTrue(self.svc._finalization_completed)

    def test_03_startup_failure_before_invocation_records_not_invoked(self):
        """Cases 3 & 5: BaseException after START_COMMITTED but before t.start() rolls back cleanly."""
        real_thread_cls = threading.Thread

        def _abort_before_invoke():
            raise RuntimeError("injected failure before Thread.start()")

        # 2nd __exit__ on _lifecycle_lock is the commit section right before start_invoked = True
        self.svc._lifecycle_lock = _LifecycleLockHook(self.svc._lifecycle_lock, 2, _abort_before_invoke)

        with patch("core.system_protection.monitor_service.threading.Thread", real_thread_cls):
            with self.assertRaises(RuntimeError):
                self.svc.start()

        self.assertEqual(self.svc._supervision_start_outcome, "NOT_INVOKED")
        self.assertEqual(self.svc._supervision_start_state, "UNASSIGNED")
        self.assertIsNone(self.svc._thread)
        self.assertEqual(self.svc._service_status, "stopped")
        self.assertTrue(self.svc._finalization_completed)

    def test_04_ambiguous_startup_failure_after_invocation_fails_closed(self):
        """Cases 4, 5, & 6: Simulated pre-bootstrap BaseException retains ownership and rejects restart."""
        real_thread_cls = threading.Thread

        class AmbiguousStartThread(real_thread_cls):
            def start(self):
                # Simulates interruption inside Thread.start() before _bootstrap_inner sets _started/ident
                raise KeyboardInterrupt("simulated pre-bootstrap interruption")

        with patch("core.system_protection.monitor_service.threading.Thread", AmbiguousStartThread):
            with self.assertRaises(KeyboardInterrupt):
                self.svc.start()

        self.assertEqual(self.svc._supervision_start_outcome, "INVOKED_AMBIGUOUS")
        self.assertEqual(self.svc._supervision_start_state, "STARTUP_UNCERTAIN")
        self.assertIsNotNone(self.svc._thread)
        self.assertEqual(self.svc._service_status, "degraded")
        self.assertFalse(self.svc._finalization_completed)

        # stop() must NOT clear ambiguous ownership or finalize baseline
        self.svc.stop()
        self.assertIsNotNone(self.svc._thread)
        self.assertFalse(self.svc._finalization_completed)
        with self.assertRaises(RuntimeError):
            self.svc.start()

    def test_05_stale_startup_owner_cannot_clobber_newer_lifecycle(self):
        """Case 7: Delayed startup owner's actual finally path cannot overwrite newer lifecycle state."""
        l1_in_start_ev = threading.Event()
        allow_l1_finish_ev = threading.Event()
        l1_exc = []
        real_thread_cls = threading.Thread

        class DelayedL1Thread(real_thread_cls):
            def start(self):
                l1_in_start_ev.set()
                allow_l1_finish_ev.wait(timeout=2.0)
                raise RuntimeError("delayed L1 start failure")

        l1_starter_ref = []

        def _thread_factory(*args, **kwargs):
            if l1_starter_ref and threading.current_thread() is l1_starter_ref[0]:
                return DelayedL1Thread(*args, **kwargs)
            return real_thread_cls(*args, **kwargs)

        def _run_l1_start():
            try:
                self.svc.start()
            except BaseException as exc:
                l1_exc.append(exc)

        l1_starter = real_thread_cls(target=_run_l1_start, daemon=True, name="l1-starter-t05")
        l1_starter_ref.append(l1_starter)
        self.threads.append(l1_starter)

        with patch("core.system_protection.monitor_service.threading.Thread", side_effect=_thread_factory):
            l1_starter.start()
            self.assertTrue(l1_in_start_ev.wait(timeout=2.0))

            # Establish a clean L2 lifecycle while L1's startup owner is still paused before finally
            with self.svc._lifecycle_lock:
                self.svc._thread = None
                self.svc._supervision_start_state = "UNASSIGNED"
                self.svc._supervision_start_outcome = "UNRESOLVED"
                self.svc._running = False
                self.svc._service_status = "stopped"
                self.svc._finalization_completed = True
                self.svc._finalization_pending = False

            self.svc.start()
            l2_id = self.svc._lifecycle_id
            l2_thread = self.svc._thread
            self.assertEqual(l2_id, 2)
            self.assertIsNotNone(l2_thread)

            # Release L1's delayed startup owner so its real finally block executes against L2
            allow_l1_finish_ev.set()
            l1_starter.join(timeout=2.0)
            self.assertFalse(l1_starter.is_alive())
            self.assertEqual(len(l1_exc), 1)

        # L2 ownership and active state must remain completely untouched
        self.assertEqual(self.svc._lifecycle_id, 2)
        self.assertIs(self.svc._thread, l2_thread)
        self.assertEqual(self.svc._supervision_start_state, "ACTIVE")
        self.assertEqual(self.svc._service_status, "running")
        self.svc.stop()


class TestReaperLifecycleOwnership(unittest.TestCase):
    """Covers reaper lifecycle ownership and post-join reconciliation (Cases 8-14)."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(dir=_SHIELD_TMP_DIR)
        self.svc = _make_isolated_service(self.tmp_dir)
        self.threads = []

    def tearDown(self):
        try:
            if (
                self.svc._supervision_start_outcome not in ("UNRESOLVED", "INVOKED_AMBIGUOUS")
                and self.svc._reaper_start_outcome not in ("UNRESOLVED", "INVOKED_AMBIGUOUS")
            ):
                self.svc.stop()
        finally:
            _join_tracked_threads(self, self.threads)
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_06_reaper_created_during_unexpected_supervision_exit_and_external_confirm(self):
        """Cases 8 & 10: Unexpected supervision exit spawns reaper which finalizes after thread exit."""
        reset_done = threading.Event()
        orig_reset = self.svc.process_monitor.reset_baseline

        def _tracked_reset():
            orig_reset()
            reset_done.set()

        self.svc.process_monitor.reset_baseline = _tracked_reset
        self.svc.start()
        # Trigger supervision exit via stop_event without calling stop()
        self.svc._stop_event.set()
        self.assertTrue(reset_done.wait(timeout=3.0), "Reaper failed to finalize after supervision exit")

        # Wait for reaper state to reach COMPLETED, then assert worker did NOT clear its own ownership
        wait_ev = threading.Event()
        for _ in range(100):
            with self.svc._lifecycle_lock:
                if self.svc._reaper_state == "COMPLETED":
                    break
            wait_ev.wait(0.02)

        self.assertIsNotNone(self.svc._reaper_thread, "Worker must not clear _reaper_thread itself")
        self.assertEqual(self.svc._reaper_lifecycle_id, 1, "Worker must not clear _reaper_lifecycle_id itself")

        # External stop() confirms termination and clears ownership
        self.svc.stop()
        self.assertIsNone(self.svc._reaper_lifecycle_id)
        self.assertIsNone(self.svc._reaper_thread)
        self.assertEqual(self.svc._reaper_state, "UNASSIGNED")
        self.assertEqual(self.svc._service_status, "stopped")

    def test_07_stop_discovers_reaper_created_during_supervision_join(self):
        """Cases 9 & 10: stop() re-reads reaper ownership AFTER old_t.join() and reconciles it."""
        self.svc.start()
        lid = self.svc._lifecycle_id

        # Simulate supervision thread spawning reaper inside finally while stop() is joining
        in_join_ev = threading.Event()
        reaper_spawned_ev = threading.Event()
        real_thread = self.svc._thread
        orig_join = real_thread.join

        def _join_with_concurrent_reaper(timeout=None):
            in_join_ev.set()
            self.svc._ensure_reaper_started(lid)
            reaper_spawned_ev.set()
            return orig_join(timeout=timeout)

        real_thread.join = _join_with_concurrent_reaper
        self.svc.stop()

        self.assertTrue(in_join_ev.is_set())
        self.assertTrue(reaper_spawned_ev.is_set())
        self.assertTrue(self.svc._finalization_completed)
        self.assertIsNone(self.svc._reaper_lifecycle_id)
        self.assertIsNone(self.svc._reaper_thread)
        self.assertEqual(self.svc._reaper_state, "UNASSIGNED")

    def test_08_ambiguous_reaper_startup_entered_ev_unset_stays_fail_closed(self):
        """Case 11: Simulated ambiguous reaper Thread.start() keeps ownership and blocks finalization."""
        self.svc._finalization_completed = False
        self.svc._lifecycle_id = 1
        reset_called = []
        self.svc.process_monitor.reset_baseline = lambda: reset_called.append(True)

        real_thread_cls = threading.Thread

        class AmbiguousReaperThread(real_thread_cls):
            def start(self):
                raise KeyboardInterrupt("simulated ambiguous reaper start")

        with patch("core.system_protection.monitor_service.threading.Thread", AmbiguousReaperThread):
            self.svc._ensure_reaper_started(1)

        self.assertEqual(self.svc._reaper_start_outcome, "INVOKED_AMBIGUOUS")
        self.assertEqual(self.svc._reaper_state, "STARTUP_UNCERTAIN")
        self.svc.stop()
        self.assertEqual(reset_called, [], "Baseline reset must not run while ambiguous reaper is unresolved")
        self.assertIsNotNone(self.svc._reaper_thread)
        self.assertIsNotNone(self.svc._reaper_lifecycle_id)
        with self.assertRaises(RuntimeError):
            self.svc.start()

    def test_09_stale_reaper_token_rejected(self):
        """Case 12: _can_release_reaper_ownership_locked rejects mismatched (lid, seq, thread)."""
        fake_t1 = threading.Thread(target=lambda: None)
        fake_t2 = threading.Thread(target=lambda: None)
        with self.svc._lifecycle_lock:
            self.svc._reaper_lifecycle_id = 2
            self.svc._reaper_attempt_seq = 5
            self.svc._reaper_thread = fake_t2
            self.svc._reaper_start_outcome = "INVOKED_RETURNED"

            self.assertFalse(self.svc._can_release_reaper_ownership_locked(1, 5, fake_t2))
            self.assertFalse(self.svc._can_release_reaper_ownership_locked(2, 4, fake_t2))
            self.assertFalse(self.svc._can_release_reaper_ownership_locked(2, 5, fake_t1))
            self.assertTrue(self.svc._can_release_reaper_ownership_locked(2, 5, fake_t2))
            self.svc._clear_reaper_ownership_locked()

    def test_10_repeated_stop_during_pending_reaper_finalization(self):
        """Case 13: Concurrent repeated stop() calls wait and serialize cleanly."""
        in_reset_ev = threading.Event()
        allow_reset_ev = threading.Event()
        reset_count = []

        def _slow_reset():
            reset_count.append(1)
            in_reset_ev.set()
            allow_reset_ev.wait(timeout=2.0)

        self.svc.process_monitor.reset_baseline = _slow_reset
        self.svc.start()
        # Trigger unexpected supervision exit -> reaper enters reset_baseline()
        self.svc._stop_event.set()
        self.assertTrue(in_reset_ev.wait(timeout=3.0))

        barrier = threading.Barrier(2)
        results = []

        def _call_stop():
            barrier.wait(timeout=2.0)
            self.svc.stop()
            results.append("ok")

        t1 = threading.Thread(target=_call_stop, daemon=True)
        t2 = threading.Thread(target=_call_stop, daemon=True)
        self.threads.extend([t1, t2])
        t1.start()
        t2.start()

        allow_reset_ev.set()
        t1.join(timeout=3.0)
        t2.join(timeout=3.0)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        self.assertEqual(results, ["ok", "ok"])
        self.assertEqual(len(reset_count), 1)
        self.assertTrue(self.svc._finalization_completed)
        self.assertIsNone(self.svc._reaper_lifecycle_id)

    def test_11_reaper_retry_exhaustion_and_explicit_stop_recovery(self):
        """Case 14: 3/3 reaper reset failures degrade service; explicit stop() recovers."""
        attempts = [0]

        def _flaky_reset():
            attempts[0] += 1
            if attempts[0] <= 3:
                raise RuntimeError("transient reset error")

        self.svc.process_monitor.reset_baseline = _flaky_reset
        self.svc.REAPER_RETRY_DELAYS_SEC = (0.0, 0.0, 0.0)
        self.svc.start()
        self.svc._stop_event.set()

        # Wait deterministically until reaper finishes its 3 attempts
        reaper_t = None
        deadline = threading.Event()
        for _ in range(100):
            with self.svc._lifecycle_lock:
                if self.svc._reaper_state == "COMPLETED":
                    reaper_t = self.svc._reaper_thread
                    break
            deadline.wait(0.02)

        if reaper_t is not None:
            reaper_t.join(timeout=2.0)
            self.assertFalse(reaper_t.is_alive())

        self.assertEqual(attempts[0], 3)
        self.assertEqual(self.svc._service_status, "degraded")
        self.assertFalse(self.svc._finalization_completed)
        with self.assertRaises(RuntimeError):
            self.svc.start()

        # Explicit stop() performs 4th attempt synchronously and recovers
        self.svc.stop()
        self.assertEqual(attempts[0], 4)
        self.assertTrue(self.svc._finalization_completed)
        self.assertEqual(self.svc._service_status, "stopped")
        self.assertIsNone(self.svc._reaper_lifecycle_id)
        self.svc.start()
        self.svc.stop()


class TestEventWriteAdmissionAndDrain(unittest.TestCase):
    """Covers event-write admission, counter integrity, and drain (Cases 15-19)."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(dir=_SHIELD_TMP_DIR)
        self.svc = _make_isolated_service(self.tmp_dir)
        self.threads = []

    def tearDown(self):
        try:
            self.svc.stop()
        finally:
            _join_tracked_threads(self, self.threads)
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _sample_event(self, idx: int = 1) -> SecurityEvent:
        return SecurityEvent.create(
            event_type=EventType.PROCESS_STARTED,
            title=f"Proc {idx}",
            description="Test event",
            source="process_monitor",
            severity=EventSeverity.INFO,
            subject=f"proc_{idx}",
        )

    def test_12_stop_blocks_until_admitted_write_completes(self):
        """Cases 15 & 18: stop() and reset_baseline() wait while an admitted event write is blocked."""
        write_entered = threading.Event()
        allow_write_exit = threading.Event()
        reset_ran = threading.Event()

        def _blocking_record(evt):
            write_entered.set()
            allow_write_exit.wait(timeout=3.0)
            return True

        self.svc.event_store.record_event = _blocking_record
        self.svc.process_monitor.reset_baseline = lambda: reset_ran.set()

        self.svc.start()
        epoch = self.svc._mutation_epoch

        writer = threading.Thread(
            target=self.svc._record_events,
            args=([self._sample_event(1)], epoch),
            daemon=True,
        )
        self.threads.append(writer)
        writer.start()

        self.assertTrue(write_entered.wait(timeout=2.0))
        self.assertEqual(self.svc._in_flight_event_writes, 1)

        stop_done = threading.Event()

        def _do_stop():
            self.svc.stop()
            stop_done.set()

        stopper = threading.Thread(target=_do_stop, daemon=True)
        self.threads.append(stopper)
        stopper.start()

        # Verify stop() has NOT finalized while write is blocked
        self.assertFalse(stop_done.wait(timeout=0.15))
        self.assertFalse(reset_ran.is_set())
        self.assertFalse(self.svc._finalization_completed)

        allow_write_exit.set()
        self.assertTrue(stop_done.wait(timeout=3.0))
        writer.join(timeout=2.0)
        stopper.join(timeout=2.0)
        self.assertFalse(writer.is_alive())
        self.assertFalse(stopper.is_alive())
        self.assertTrue(reset_ran.is_set())
        self.assertEqual(self.svc._in_flight_event_writes, 0)

    def test_13_counter_decrements_after_success_and_exception(self):
        """Cases 16 & 17: _in_flight_event_writes returns to 0 after normal and failing writes."""
        self.svc._record_events([self._sample_event(1), self._sample_event(2)])
        self.assertEqual(self.svc._in_flight_event_writes, 0)

        self.svc.event_store.record_event = MagicMock(side_effect=RuntimeError("sqlite fail"))
        with self.assertRaises(RuntimeError):
            self.svc._record_events([self._sample_event(3)])
        self.assertEqual(self.svc._in_flight_event_writes, 0)

    def test_14_concurrent_stop_and_write_completion_no_underflow_or_premature_finalization(self):
        """Case 19: Post-cancel completion of an already-admitted write drains without underflow."""
        write_entered = threading.Event()
        allow_write_exit = threading.Event()

        def _slow_record(evt):
            write_entered.set()
            allow_write_exit.wait(timeout=2.0)
            return True

        self.svc.event_store.record_event = _slow_record
        self.svc.start()
        epoch = self.svc._mutation_epoch

        writer = threading.Thread(
            target=self.svc._record_events,
            args=([self._sample_event(1), self._sample_event(2)], epoch),
            daemon=True,
        )
        self.threads.append(writer)
        writer.start()
        self.assertTrue(write_entered.wait(timeout=2.0))

        stopper = threading.Thread(target=self.svc.stop, daemon=True)
        self.threads.append(stopper)
        stopper.start()

        # Wait until stop() has incremented _mutation_epoch, then allow write 1 to finish.
        # Write 2 must NOT be admitted under the stale epoch, and counter must end at exactly 0.
        wait_ev = threading.Event()
        for _ in range(50):
            with self.svc._state_guard_lock:
                if self.svc._mutation_epoch != epoch:
                    break
            wait_ev.wait(0.01)

        allow_write_exit.set()
        writer.join(timeout=2.0)
        stopper.join(timeout=3.0)
        self.assertFalse(writer.is_alive())
        self.assertFalse(stopper.is_alive())
        self.assertEqual(self.svc._in_flight_event_writes, 0)
        self.assertTrue(self.svc._finalization_completed)


class TestProcessMonitorWarmup(unittest.TestCase):
    """Covers ProcessMonitor warmup cancellation, atomicity, and bounded retries (Cases 20-25)."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(dir=_SHIELD_TMP_DIR)
        self.threads = []

    def tearDown(self):
        _join_tracked_threads(self, self.threads)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_15_warmup_cancellation_and_atomic_snapshot_race_prevent_partial_baseline(self):
        """Cases 20, 21, & 23: stop_event mid-enumeration or pre-publish prevents partial baseline."""
        pm = ProcessMonitor(initial_warmup=False)
        stop_ev = threading.Event()
        fake_rec = ProcessRecord(pid=1234, name="test.exe", create_time_raw=100.0)

        def _inspect_and_cancel(p):
            stop_ev.set()
            return fake_rec

        with patch("core.system_protection.process_monitor.psutil") as mock_psutil:
            mock_psutil.pids.return_value = [1234, 5678]
            mock_psutil.Process.return_value = MagicMock()
            with patch.object(pm, "_inspect_process", side_effect=_inspect_and_cancel):
                ok = pm._warmup_baseline(stop_event=stop_ev)

        self.assertFalse(ok)
        self.assertFalse(pm._initialized)
        self.assertFalse(pm._initializing)
        self.assertEqual(pm._known_processes, {})

    def test_16_successful_warmup_publishes_complete_snapshot(self):
        """Case 22: Successful warmup atomically publishes all inspected records."""
        pm = ProcessMonitor(initial_warmup=False)
        rec1 = ProcessRecord(pid=1001, name="a.exe", create_time_raw=10.0)
        rec2 = ProcessRecord(pid=1002, name="b.exe", create_time_raw=20.0)

        with patch("core.system_protection.process_monitor.psutil") as mock_psutil:
            mock_psutil.pids.return_value = [1001, 1002]
            mock_psutil.Process.return_value = MagicMock()
            with patch.object(pm, "_inspect_process", side_effect=[rec1, rec2]):
                ok = pm._warmup_baseline()

        self.assertTrue(ok)
        self.assertTrue(pm._initialized)
        self.assertEqual(len(pm._known_processes), 2)
        self.assertIn((1001, 10.0), pm._known_processes)
        self.assertIn((1002, 20.0), pm._known_processes)

    def test_17_five_attempt_retry_limit_and_2_4_8_16_backoff_and_recovery_reset(self):
        """Cases 24 & 25: 5 attempts with 2/4/8/16s delays, exhaustion, and recovery reset."""
        pm = ProcessMonitor(initial_warmup=False)
        svc = _make_isolated_service(self.tmp_dir, process_monitor=pm)
        try:
            pm.ensure_initialized = MagicMock(return_value=False)
            now = [100.0]

            with patch("core.system_protection.monitor_service.time.monotonic", side_effect=lambda: now[0]):
                for expected_delay in (2.0, 4.0, 8.0, 16.0):
                    base = now[0]
                    with self.assertRaises(RuntimeError):
                        svc._tick_processes()
                    self.assertEqual(svc._next_process_warmup_retry_at, base + expected_delay)
                    # Before backoff elapses, no retry is attempted
                    svc._tick_processes()
                    now[0] += expected_delay

                # 5th failure exhausts retries
                with self.assertRaises(RuntimeError):
                    svc._tick_processes()
                self.assertTrue(svc._process_warmup_exhausted)
                self.assertEqual(pm.ensure_initialized.call_count, 5)

                # Subsequent tick does NOT retry after 5th failure
                with self.assertRaises(RuntimeError):
                    svc._tick_processes()
                self.assertEqual(pm.ensure_initialized.call_count, 5)

            # Recovery on fresh lifecycle resets retry state on success
            svc._process_warmup_failures = 2
            svc._next_process_warmup_retry_at = 0.0
            svc._process_warmup_exhausted = False
            pm.ensure_initialized = MagicMock(return_value=True)
            svc._tick_processes()
            self.assertEqual(svc._process_warmup_failures, 0)
            self.assertEqual(svc._next_process_warmup_retry_at, 0.0)
            self.assertFalse(svc._process_warmup_exhausted)
        finally:
            svc.stop()


class TestLifecycleIntegration(unittest.TestCase):
    """Covers concurrent start/stop, unexpected exit, and status transitions (Cases 26-30)."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(dir=_SHIELD_TMP_DIR)
        self.svc = _make_isolated_service(self.tmp_dir)
        self.threads = []

    def tearDown(self):
        try:
            self.svc.stop()
        finally:
            _join_tracked_threads(self, self.threads)
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_18_concurrent_repeated_start_stop_and_no_duplicate_workers(self):
        """Cases 26 & 29: Concurrent start() calls admit at most one supervision thread per lifecycle."""
        barrier = threading.Barrier(4)
        errors = []

        def _worker():
            barrier.wait(timeout=2.0)
            try:
                self.svc.start()
            except RuntimeError as e:
                errors.append(e)

        workers = [threading.Thread(target=_worker, daemon=True) for _ in range(4)]
        self.threads.extend(workers)
        for w in workers:
            w.start()
        for w in workers:
            w.join(timeout=3.0)
            self.assertFalse(w.is_alive())

        self.assertEqual(errors, [])
        self.assertEqual(self.svc._lifecycle_id, 1)
        self.assertIsNotNone(self.svc._thread)
        self.svc.stop()
        self.assertTrue(self.svc._finalization_completed)

        # Second cycle succeeds cleanly after stop()
        self.svc.start()
        self.assertEqual(self.svc._lifecycle_id, 2)
        self.svc.stop()

    def test_19_unexpected_supervision_exit_health_transitions_and_ordered_reset(self):
        """Cases 27, 28, & 30: Unexpected exit triggers reaper, updates status, and resets only after drain."""
        pm = ProcessMonitor(initial_warmup=False)
        pm.tick = MagicMock(return_value=[])
        in_warmup_ev = threading.Event()
        allow_warmup_fail_ev = threading.Event()

        def _gated_warmup(stop_event=None):
            in_warmup_ev.set()
            allow_warmup_fail_ev.wait(timeout=2.0)
            return False

        pm.ensure_initialized = _gated_warmup
        reset_order = []
        orig_reset = pm.reset_baseline

        def _ordered_reset():
            reset_order.append((svc._in_flight_event_writes, svc._thread is None or not svc._thread.is_alive()))
            orig_reset()

        pm.reset_baseline = _ordered_reset
        svc = _make_isolated_service(self.tmp_dir, process_monitor=pm)
        try:
            svc.start()
            self.assertTrue(in_warmup_ev.wait(timeout=2.0), "First process warmup tick did not start")
            self.assertEqual(svc.get_health()["process_monitor"], "initializing")
            self.assertEqual(svc._service_status, "running")

            # Allow warmup attempt to fail and verify degraded health transition
            allow_warmup_fail_ev.set()
            wait_ev = threading.Event()
            for _ in range(100):
                if svc.get_health()["process_monitor"] == "degraded":
                    break
                wait_ev.wait(0.02)
            self.assertEqual(svc.get_health()["process_monitor"], "degraded")

            # Force unexpected supervision loop exit
            svc._stop_event.set()
            for _ in range(100):
                if svc._finalization_completed:
                    break
                wait_ev.wait(0.02)

            svc.stop()
            self.assertEqual(svc._service_status, "stopped")
            self.assertEqual(svc.get_health()["process_monitor"], "stopped")
            self.assertEqual(reset_order, [(0, True)])
        finally:
            allow_warmup_fail_ev.set()
            svc.stop()


if __name__ == "__main__":
    unittest.main()
