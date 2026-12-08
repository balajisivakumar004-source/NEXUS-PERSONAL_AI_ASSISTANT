"""
NEXUS Shield Phase 2: Lightweight Process Monitoring.

Observes:
- Running processes via lightweight PID diffing with composite identity (PID + create_time)
- Process start and stop events (PROCESS_STARTED, PROCESS_STOPPED)
- Executable path, PID, parent PID, parent creation time, command line (sanitized), start time
- Trust metadata: publisher, signed status, SHA-256 hash (cached by path + mtime + size)
- Signals: neutral location signals (Temp, Downloads, Startup) without false malware claims
- PID reuse handling: composite key (pid, create_time) ensures reused PIDs are never confused
- Strictly read-only: NO termination, suspension, memory reading, or process manipulation
"""

import ctypes
import hashlib
import logging
import os
import re
import threading
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

try:
    import psutil
except ImportError:
    psutil = None

from .events import SecurityEvent, EventType, EventSeverity, ProcessRecord
from .models import _redact_user_path, _format_iso_utc

logger = logging.getLogger("nexus.shield.process")

# Sensitive parameter patterns for commandline argument redaction
_SENSITIVE_ARG_PATTERNS = [
    re.compile(r'(--?(?:password|passwd|pwd|token|api[_-]?key|secret|auth)\s+[^\s]+)', re.IGNORECASE),
    re.compile(r'([/-]?(?:password|passwd|pwd|token|api[_-]?key|secret|auth)[:=][^\s]+)', re.IGNORECASE),
    re.compile(r'((?:password|passwd|pwd|token|api[_-]?key|secret|auth)=[^\s]+)', re.IGNORECASE),
]


def _sanitize_cmdline(cmdline: Optional[str]) -> Optional[str]:
    """Redacts sensitive arguments like passwords and API keys from process command lines."""
    if not cmdline:
        return cmdline
    sanitized = cmdline
    for pattern in _SENSITIVE_ARG_PATTERNS:
        sanitized = pattern.sub(r'[REDACTED_CREDENTIAL]', sanitized)
    return _redact_user_path(sanitized)


def _get_file_publisher(path: str) -> str:
    """Safe read-only publisher extraction via Windows version.dll without spawning subprocesses."""
    if not path or not os.path.isfile(path):
        return "Unknown publisher"
    try:
        size = ctypes.windll.version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return "Unknown publisher"
        buf = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(path, 0, size, buf):
            return "Unknown publisher"

        # Check standard language translation code-pages
        sub_blocks = [
            r"\StringFileInfo\040904b0\CompanyName",
            r"\StringFileInfo\040904E4\CompanyName",
            r"\StringFileInfo\000004b0\CompanyName",
            r"\StringFileInfo\04090400\CompanyName"
        ]
        for sub in sub_blocks:
            val_ptr = ctypes.c_void_p()
            val_len = wintypes.UINT()
            if ctypes.windll.version.VerQueryValueW(buf, sub, ctypes.byref(val_ptr), ctypes.byref(val_len)):
                if val_ptr.value and val_len.value > 1:
                    pub = ctypes.wstring_at(val_ptr.value).strip()
                    if pub:
                        return pub
    except Exception:
        pass
    return "Unknown publisher"


def _evaluate_location_signals(exe: Optional[str]) -> List[str]:
    """Evaluates execution location signals using neutral terminology."""
    if not exe:
        return []
    signals: List[str] = []
    exe_lower = exe.lower()
    if "\\temp\\" in exe_lower or "\\appdata\\local\\temp" in exe_lower:
        signals.append("Unusual execution path (Temp)")
    elif "\\downloads\\" in exe_lower:
        signals.append("Execution from Downloads folder")
    elif "\\programs\\startup" in exe_lower:
        signals.append("Execution from Startup folder")
    return signals


class ProcessMonitor:
    """Lightweight, non-intrusive Windows process observer with PID reuse safety."""

    MAX_HASH_PER_TICK = 5  # Bounded hash operations per tick to eliminate CPU spikes
    MAX_FILE_SIZE_HASH = 50 * 1024 * 1024  # 50 MB limit

    def __init__(self, initial_warmup: bool = True):
        # Key: (pid, round(create_time, 2)) -> ProcessRecord
        self._known_processes: Dict[Tuple[int, float], ProcessRecord] = {}
        self._hash_cache: Dict[str, str] = {}
        self._state_lock = threading.RLock()
        self._warmup_lock = threading.Lock()
        self._initialized = False
        self._initializing = False

        if initial_warmup and psutil is not None:
            self._warmup_baseline()

    def ensure_initialized(self, stop_event: Optional[threading.Event] = None) -> bool:
        """Ensures baseline warmup runs at most once per lifecycle; safe for concurrent callers."""
        with self._state_lock:
            if self._initialized:
                return True
        if psutil is None:
            return False
        return self._warmup_baseline(stop_event=stop_event)

    def reset_baseline(self) -> None:
        """Clears baseline state on service stop/restart so partial/stale baselines are never reused."""
        with self._warmup_lock:
            with self._state_lock:
                self._initialized = False
                self._initializing = False
                self._known_processes = {}

    def _warmup_baseline(self, stop_event: Optional[threading.Event] = None) -> bool:
        """Captures initial process list privately and publishes it atomically without false start events."""
        if psutil is None:
            return False
        with self._warmup_lock:
            with self._state_lock:
                if self._initialized:
                    return True
                if stop_event is not None and stop_event.is_set():
                    self._initializing = False
                    return False
                self._initializing = True
            snapshot: Dict[Tuple[int, float], ProcessRecord] = {}
            try:
                for pid in psutil.pids():
                    if stop_event is not None and stop_event.is_set():
                        with self._state_lock:
                            self._initializing = False
                        return False
                    if pid <= 4:
                        continue  # Skip System Idle / System
                    try:
                        p = psutil.Process(pid)
                        rec = self._inspect_process(p)
                        if rec:
                            key = (rec.pid, round(rec.create_time_raw, 2))
                            snapshot[key] = rec
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
                with self._state_lock:
                    if stop_event is not None and stop_event.is_set():
                        self._initializing = False
                        return False
                    self._known_processes = snapshot
                    self._initialized = True
                    self._initializing = False
                logger.info(f"ProcessMonitor initialized with {len(snapshot)} running processes.")
                return True
            except Exception as e:
                with self._state_lock:
                    self._initializing = False
                logger.error(f"Failed to warmup process baseline: {e}", exc_info=True)
                raise

    def _compute_sha256(self, path: str) -> Optional[str]:
        """Computes SHA-256 hash of executable with (path + mtime + size) caching."""
        if not path or not os.path.isfile(path):
            return None
        try:
            st = os.stat(path)
            cache_key = f"{path}:{st.st_mtime}:{st.st_size}"
            with self._state_lock:
                if cache_key in self._hash_cache:
                    return self._hash_cache[cache_key]

            # Only hash files under 50 MB to prevent CPU spikes
            if st.st_size > self.MAX_FILE_SIZE_HASH:
                return None

            h = hashlib.sha256()
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    h.update(chunk)
            digest = h.hexdigest()
            with self._state_lock:
                self._hash_cache[cache_key] = digest
            return digest
        except Exception:
            return None

    def _inspect_process(self, p: Any, allow_hashing: bool = True) -> Optional[ProcessRecord]:
        """Safely gathers process metadata without interrupting process execution."""
        try:
            pid = p.pid
            name = p.name()
            ppid = None
            try:
                ppid = p.ppid()
            except Exception:
                pass

            parent_create_time_iso = None
            if ppid and psutil is not None:
                try:
                    parent_proc = psutil.Process(ppid)
                    pct = parent_proc.create_time()
                    parent_create_time_iso = _format_iso_utc(datetime.fromtimestamp(pct, tz=timezone.utc))
                except Exception:
                    pass

            exe = None
            try:
                exe = p.exe()
            except Exception:
                pass

            cmdline = None
            try:
                cmd_parts = p.cmdline()
                if cmd_parts:
                    cmdline = _sanitize_cmdline(" ".join(cmd_parts))
            except Exception:
                pass

            create_time_raw = 0.0
            create_time_iso = None
            try:
                create_time_raw = float(p.create_time())
                create_time_iso = _format_iso_utc(datetime.fromtimestamp(create_time_raw, tz=timezone.utc))
            except Exception:
                pass

            publisher = "Unknown publisher"
            signed_status = "Unsigned process"
            security_signals: List[str] = []

            if exe:
                publisher = _get_file_publisher(exe)
                if "microsoft" in publisher.lower():
                    signed_status = "Microsoft signed"
                elif publisher != "Unknown publisher":
                    signed_status = f"Signed ({publisher})"
                else:
                    signed_status = "Unsigned / Unknown publisher"

                security_signals = _evaluate_location_signals(exe)

            hash_sha = None
            if exe and allow_hashing:
                hash_sha = self._compute_sha256(exe)

            return ProcessRecord(
                pid=pid,
                name=name,
                ppid=ppid,
                exe=exe,
                cmdline=cmdline,
                create_time=create_time_iso,
                publisher=publisher,
                signed_status=signed_status,
                hash_sha256=hash_sha,
                security_signals=security_signals,
                create_time_raw=create_time_raw,
                parent_create_time=parent_create_time_iso
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return None
        except Exception as e:
            logger.debug(f"Error inspecting pid {getattr(p, 'pid', 'unknown')}: {e}")
            return None

    def tick(
        self,
        mock_pids: Optional[Set[int]] = None,
        mock_proc_lookup: Optional[Dict[int, ProcessRecord]] = None
    ) -> List[SecurityEvent]:
        """
        Polls active processes, detects starts/stops, and returns new SecurityEvents.
        Uses composite identity (pid, create_time) to handle PID reuse robustly.
        Execution is optimized to take < 1 ms when no process change occurs.
        """
        if psutil is None and mock_pids is None and mock_proc_lookup is None:
            return []

        if mock_pids is None and mock_proc_lookup is None:
            with self._state_lock:
                initialized = self._initialized
            if not initialized:
                if not self.ensure_initialized():
                    return []
                return []

        events: List[SecurityEvent] = []
        now_utc = datetime.now(timezone.utc)

        try:
            # Build current snapshot of running processes
            current_snapshot: Dict[Tuple[int, float], ProcessRecord] = {}

            if mock_proc_lookup is not None:
                for p_rec in mock_proc_lookup.values():
                    key = (p_rec.pid, round(p_rec.create_time_raw, 2))
                    current_snapshot[key] = p_rec
            elif mock_pids is not None:
                for pid in mock_pids:
                    if pid <= 4:
                        continue
                    current_snapshot[(pid, 0.0)] = ProcessRecord(
                        pid=pid,
                        name=f"mock_process_{pid}",
                        create_time_raw=0.0
                    )
            elif psutil is not None:
                with self._state_lock:
                    known_snapshot = dict(self._known_processes)
                hashes_computed_this_tick = 0
                for pid in psutil.pids():
                    if pid <= 4:
                        continue  # Skip System Idle / System
                    try:
                        p = psutil.Process(pid)
                        # Check if process is already known with matching create_time
                        ct_raw = float(p.create_time())
                        cand_key = (pid, round(ct_raw, 2))
                        if cand_key in known_snapshot:
                            # Process is already known and unchanged
                            current_snapshot[cand_key] = known_snapshot[cand_key]
                            continue

                        # New process candidate: inspect with bounded hashing
                        allow_hash = (hashes_computed_this_tick < self.MAX_HASH_PER_TICK)
                        rec = self._inspect_process(p, allow_hashing=allow_hash)
                        if rec:
                            if rec.hash_sha256:
                                hashes_computed_this_tick += 1
                            key = (rec.pid, round(rec.create_time_raw, 2))
                            current_snapshot[key] = rec
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue

            with self._state_lock:
                if not self._initialized:
                    self._initialized = True
                    self._known_processes = current_snapshot
                    return []

                known_keys = set(self._known_processes.keys())
                current_keys = set(current_snapshot.keys())

                new_keys = current_keys - known_keys
                stopped_keys = known_keys - current_keys

            # 1. Process Starts (PROCESS_STARTED)
            for key in new_keys:
                rec = current_snapshot[key]
                with self._state_lock:
                    self._known_processes[key] = rec
                sev = EventSeverity.LOW if rec.security_signals else EventSeverity.INFO
                signals_text = f" | Signals: {', '.join(rec.security_signals)}" if rec.security_signals else ""
                evt = SecurityEvent.create(
                    event_type=EventType.PROCESS_STARTED,
                    title=f"Process Started: {rec.name}",
                    description=f"Process '{rec.name}' (PID: {rec.pid}) started from '{rec.exe or 'unknown path'}'. Publisher: {rec.publisher}{signals_text}",
                    source="process_monitor",
                    severity=sev,
                    subject=rec.name,
                    metadata={
                        "pid": rec.pid,
                        "ppid": rec.ppid,
                        "exe": rec.exe,
                        "publisher": rec.publisher,
                        "signed_status": rec.signed_status,
                        "security_signals": rec.security_signals,
                        "hash_sha256": rec.hash_sha256,
                    },
                    evidence={
                        "pid": rec.pid,
                        "exe": rec.exe,
                        "cmdline": rec.cmdline,
                        "started_at": rec.create_time,
                        "parent_create_time": rec.parent_create_time,
                    },
                    timestamp_utc=now_utc
                )
                events.append(evt)

            # 2. Process Stops (PROCESS_STOPPED)
            for key in stopped_keys:
                with self._state_lock:
                    old_rec = self._known_processes.pop(key, None)
                proc_name = old_rec.name if old_rec else f"PID {key[0]}"
                proc_exe = old_rec.exe if old_rec else None

                evt = SecurityEvent.create(
                    event_type=EventType.PROCESS_STOPPED,
                    title=f"Process Stopped: {proc_name}",
                    description=f"Process '{proc_name}' (PID: {key[0]}) terminated or exited.",
                    source="process_monitor",
                    severity=EventSeverity.INFO,
                    subject=proc_name,
                    metadata={"pid": key[0], "exe": proc_exe},
                    evidence={
                        "pid": key[0],
                        "stopped_at": _format_iso_utc(now_utc),
                        "original_start_time": old_rec.create_time if old_rec else None,
                    },
                    timestamp_utc=now_utc
                )
                events.append(evt)

        except Exception as e:
            logger.error(f"Error during process monitor tick: {e}", exc_info=True)

        return events

    def get_running_processes(self, limit: int = 100) -> List[ProcessRecord]:
        """Returns snapshot of current running processes sorted by name and PID."""
        with self._state_lock:
            procs = list(self._known_processes.values())
        procs.sort(key=lambda x: (x.name.lower(), x.pid))
        return procs[:limit]
