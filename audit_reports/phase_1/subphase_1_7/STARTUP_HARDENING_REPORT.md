# NEXUS AI ASSISTANT — STARTUP HARDENING REPORT
## Phase 1 | Sub-Phase 1.7: Launcher Hardening, Port Collision Management & Watchdog Circuit Breakers

- **Report ID**: `NEXUS-AUDIT-1.7-STARTUP-HDN-006`
- **Sub-Phase**: 1.7 — Reproducible Dependencies, Secure Startup & Windows Installation Reliability
- **Generated**: October 23, 2026
- **Status**: VERIFIED & COMPLETE

---

## 1. Executive Summary

This report documents the hardening of Windows launcher scripts, port collision detection, and watchdog supervision in the NEXUS AI Assistant. Prior to Sub-Phase 1.7, port verification in `Launch_NEXUS_App.bat` utilized loose substring matching (`findstr :3000`) which could trigger false positives from unrelated ports (e.g. `13000`, `30000`, `53000`). Furthermore, the background watchdog script lacked crash-loop dampening, risking rapid-fire process spawn storms during configuration or dependency errors.

Sub-Phase 1.7 resolved all launcher vulnerabilities, implemented exact regex port matching, established an automated crash-loop circuit breaker, and integrated pre-flight port availability inspection.

---

## 2. Hardened `Launch_NEXUS_App.bat` Improvements

### 2.1 Exact Regex Port Inspection

Legacy batch code:
```batch
netstat -ano | findstr :3000 >nul
```
*Vulnerability*: Matches any remote or local port containing substring `3000` (e.g. `53000`, `30001`, `13000`).

Hardened implementation in `Launch_NEXUS_App.bat`:
```batch
netstat -ano | findstr /R /C:":3000 .*LISTENING" >nul
```
*Improvement*: Uses strict regular expression (`/R`) requiring `:3000` followed by whitespace and `LISTENING`. Only a genuine listening socket on TCP port 3000 satisfies this check.

### 2.2 Virtual Environment Discovery

The launcher automatically detects virtual environments in the following order:
1. `.venv\Scripts\python.exe`
2. `venv\Scripts\python.exe`
3. Global `python.exe`

If no virtual environment is present, it alerts the operator with installation guidance before launching.

---

## 3. Port Collision Diagnostic Modes (`core/utils/startup_validator.py`)

When the backend attempts to bind to its configured host and port, `check_port_availability()` executes:

| Scenario | Condition | System Action | Diagnostic Output |
| :--- | :--- | :--- | :--- |
| **PORT_AVAILABLE** | Socket bind test succeeds | Proceeds with startup | `[STARTUP] Host 127.0.0.1 port 3000 is available.` |
| **NEXUS_RUNNING** | Port occupied & PID matches `data/nexus_server.pid` | Fails closed / attaches | `[STARTUP] NEXUS backend is already active on PID <pid>.` |
| **PORT_OCCUPIED_OTHER** | Port occupied by third-party process | Fails closed | `[FATAL] Port 3000 is occupied by external process PID <pid>. Please terminate the conflicting process or change PORT in .env.` |

This prevents corrupting an already-running server and avoids cryptic `[WinError 10048] Only one usage of each socket address is normally permitted` stack traces.

---

## 4. Watchdog Supervisor Hardening (`scripts/run_server_watchdog.py`)

### 4.1 Rapid-Crash Circuit Breaker

To prevent catastrophic CPU exhaustion and fork bombing during missing dependency or database lock errors, the watchdog incorporates an adaptive crash loop circuit breaker:

- **Threshold**: 4 rapid crashes within 4 seconds.
- **Action**: The circuit breaker trips into `OPEN` state, halting process restarts for **30 seconds** and printing a prominent operator warning:
  ```
  [WATCHDOG CRITICAL] Rapid crash loop detected (4 crashes within 4s).
  [WATCHDOG CIRCUIT BREAKER] Cooling down for 30s to prevent system thrashing...
  ```

### 4.2 Duplicate Instance Prevention

Before spawning `python server/server.py`, `run_server_watchdog.py` verifies whether an existing instance is already alive and responding on `http://127.0.0.1:3000/api/auth/status`. If alive, it attaches to the existing instance instead of launching a second process.

---

## 5. Verification & Test Evidence

All startup hardening improvements were tested and confirmed in `tests/test_startup_and_dependency_hardening.py`:
- `test_01_port_availability_when_free`: **PASS**
- `test_02_port_availability_when_nexus_running`: **PASS**
- `test_03_port_availability_when_occupied_by_other`: **PASS**
- `test_04_pid_file_lifecycle_and_reclamation`: **PASS**
- `test_05_stale_pid_cleanup`: **PASS**
- `test_06_python_version_verification`: **PASS**
- `test_07_watchdog_circuit_breaker`: **PASS**
- `test_08_config_port_validation`: **PASS**
- `test_09_config_host_validation`: **PASS**
- `test_10_config_secret_redaction`: **PASS**
