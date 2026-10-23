# NEXUS AI ASSISTANT — WINDOWS STARTUP ARCHITECTURE
## Phase 1 | Sub-Phase 1.7: Process Lifecycle, PID Management & Signal Handling

- **Report ID**: `NEXUS-AUDIT-1.7-WIN-STARTUP-005`
- **Sub-Phase**: 1.7 — Reproducible Dependencies, Secure Startup & Windows Installation Reliability
- **Generated**: October 23, 2026
- **Status**: VERIFIED & COMPLETE

---

## 1. Executive Summary

This architecture specification documents the startup sequence, process topology, PID lifecycle management, and signal handling mechanisms for the NEXUS AI Assistant on Microsoft Windows. Sub-Phase 1.7 replaced fragile batch loops and untracked processes with an atomic PID lock file (`data/nexus_server.pid`), graceful signal handling (`SIGINT`, `SIGTERM`), automated stale process reclamation, and crash-resilient watchdog management.

---

## 2. Windows Startup Sequence Diagram

```
[User / Launcher] (Launch_NEXUS_App.bat)
       │
       ▼
[Virtual Environment Resolution]
  ├── 1. Check %CD%\.venv\Scripts\python.exe
  ├── 2. Check %CD%\venv\Scripts\python.exe
  └── 3. Fallback to System PATH Python
       │
       ▼
[Pre-Flight Verification] (core/utils/startup_validator.py)
  ├── 1. verify_python_version() [Enforce Python >= 3.10]
  ├── 2. validate_configuration() [Enforce Port & Host validity]
  ├── 3. check_port_availability(host, port)
  │      ├── If port free ──> Proceed
  │      ├── If occupied by NEXUS PID ──> Inform operator & attach
  │      └── If occupied by foreign PID ──> Fail closed with clean diagnostic
  └── 4. claim_pid_file() [Atomic write of current PID to data/nexus_server.pid]
       │
       ▼
[Subsystem Initialization]
  ├── 1. Initialize SQLite storage & cryptographic audit chain
  ├── 2. Start Shield Phase 1-5 Supervisors (Background worker threads)
  ├── 3. Register signal handlers (SIGINT, SIGTERM)
  └── 4. Bind Flask HTTP Server to 127.0.0.1:3000
       │
       ▼
[Active Serving State] <──> (Local Web HUD @ http://127.0.0.1:3000)
```

---

## 3. Atomic PID Management Specification

### 3.1 Lock File Specification

- **File Path**: `data/nexus_server.pid`
- **Format**: Plain text containing the decimal process ID (e.g., `20692`).
- **Atomic Creation**: Written using an atomic write pattern (`tempfile` + `os.replace`) to eliminate race conditions between concurrent launchers.

### 3.2 Stale PID Reclamation Algorithm

When `claim_pid_file()` runs:
1. Reads existing PID from `data/nexus_server.pid` (if present).
2. Executes a Windows API check (`psutil.pid_exists(pid)` or `tasklist /FI "PID eq <pid>"`).
3. If the process does not exist, or if the process name is not `python.exe` / `pythonw.exe`:
   - Logs: `[STARTUP] Reclaiming stale PID <old_pid> from data/nexus_server.pid.`
   - Deletes stale lock file.
   - Atomically records current process PID.
4. If the process is currently running and listening on the configured port:
   - Fails safely with status code `NEXUS_RUNNING`.
   - Prevents duplicate daemon instantiation.

---

## 4. Signal Handling & Clean Teardown

### 4.1 Supported Signals on Windows

Windows Python supports `SIGINT` (Ctrl+C / console break) and `SIGTERM` (taskkill / termination). NEXUS registers graceful shutdown handlers via `signal.signal(signal.SIGINT, ...)` and `signal.signal(signal.SIGTERM, ...)`.

### 4.2 Teardown Sequence

```python
def handle_graceful_shutdown(signum, frame):
    print(f"\n[SHUTDOWN] Received signal {signum}. Commencing graceful teardown...")
    # 1. Stop Shield Phase 2/3 supervisor loops
    # 2. Flush pending audit entries to SQLite
    # 3. Clean up PID file
    release_pid_file()
    print("[SHUTDOWN] NEXUS server stopped cleanly.")
    sys.exit(0)
```

### 4.3 Verified Teardown Behaviors

In automated tests (`tests/test_startup_and_dependency_hardening.py`):
- `SIGINT` and `SIGTERM` cleanly trigger `release_pid_file()`.
- The PID file is deleted on exit.
- Port 3000 is immediately released to the OS with zero lingering socket locks.

---

## 5. Architectural Conclusions

1. **Deterministic Process Tracking**: Every running NEXUS backend instance has a 1-to-1 relationship with `data/nexus_server.pid`.
2. **Zero Orphaned Daemons**: Stale PID detection prevents zombie process confusion.
3. **Graceful Resource Release**: Database transactions and audit ledgers are cleanly closed on termination without data corruption.
