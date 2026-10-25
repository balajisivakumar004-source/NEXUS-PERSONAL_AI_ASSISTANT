# NEXUS SHIELD SUB-PHASE 2.1 — PROCESS & STARTUP MONITORING GAP AUDIT
**Subsystem**: Process Execution Tracking & Startup Persistence Auditing  
**Document**: `audit_reports/phase_2/subphase_2_1/PROCESS_AND_STARTUP_MONITORING_AUDIT.md`  
**Date**: October 25, 2026  
**Auditor**: Independent Windows Endpoint Security Audit Team  
**Status**: AUDITED — ROBUST CORE POLLING WITH COVERAGE GAPS IN TRANSIENT & TASK PERSISTENCE  

---

## 1. Executive Summary

This audit assesses the design, implementation, and endpoint surveillance fidelity of NEXUS Shield's **Process Monitor** (`core/system_protection/process_monitor.py`) and **Startup Monitor** (`core/system_protection/startup_monitor.py`).

Modern endpoint attacks heavily rely on process execution anomalies (living-off-the-land binaries, unquoted service paths, execution from temporary directories) and auto-start persistence mechanisms. A defensive monitor must provide continuous visibility while minimizing host performance overhead and respecting operating system access boundaries.

The audit found that both modules are **fully functional, thread-safe, and integrated into the unified event bus**. However, the current polling-based model presents measurable blind spots for transient processes, and persistence monitoring lacks coverage for Windows Scheduled Tasks and Services.

---

## 2. Process Monitor Implementation Review (`process_monitor.py`)

### 2.1 Execution Model & Telemetry Extraction
- **Polling Loop**: Background worker thread executing every **2.0 seconds**.
- **Process Iteration**: Utilizes `psutil.process_iter(['pid', 'name', 'exe', 'cmdline', 'ppid', 'username', 'create_time'])`.
- **Publisher Verification**: In-process PE metadata extraction via `ctypes.windll.version` (`GetFileVersionInfoW`, `VerQueryValueW`), identifying the signed publisher without external subprocess spawning.
- **SHA-256 Binary Hashing**: Computes SHA-256 for newly discovered binaries. Implements an LRU file-hash cache keyed by `(file_path, file_size, mtime)` to prevent redundant I/O hashing of unchanged binaries.
- **Event Emission**: Emits `PROCESS_STARTED` and `PROCESS_STOPPED` events into `ShieldEventStore`.

### 2.2 Security Heuristics in Process Monitoring
The monitor flags execution anomalies during discovery:
1. **Suspicious Execution Directories**: Binaries running out of `%TEMP%`, `%APPDATA%`, `C:\Users\Public`, or `C:\PerfLogs`.
2. **Unsigned / Invalid Publisher**: Detects missing digital signatures or unrecognized signers.
3. **Parent-Child Discrepancies**: Flags anomalous parentage, such as `WINWORD.EXE` or `EXCEL.EXE` spawning `powershell.exe`, `cmd.exe`, or `cscript.exe`.

---

## 3. Startup Monitor Implementation Review (`startup_monitor.py`)

### 3.1 Persistence Locations Monitored
The monitor scans six primary autorun locations every **10.0 seconds**:
1. `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
2. `HKCU\Software\Microsoft\Windows\CurrentVersion\RunOnce`
3. `HKLM\Software\Microsoft\Windows\CurrentVersion\Run`
4. `HKLM\Software\Microsoft\Windows\CurrentVersion\RunOnce`
5. User Startup Directory (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`)
6. Common Startup Directory (`%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs\Startup`)

### 3.2 Baseline Snapshot & Drift Detection
- On initialization, the monitor generates a cryptographic hash baseline of all current startup entries.
- On subsequent evaluation cycles, entries are diffed against the baseline.
- Drift produces discrete, structured events: `STARTUP_ENTRY_ADDED`, `STARTUP_ENTRY_MODIFIED`, and `STARTUP_ENTRY_REMOVED`.

---

## 4. Identified Architectural & Technical Gaps

### GAP-PROC-01: Polling Blind Spot for Transient Micro-Processes
- **Symptom**: Because process discovery operates on a 2.0-second polling interval, short-lived processes (e.g. `cmd.exe /c whoami` or `powershell.exe -enc ...` completing in <500ms) will not be captured if they spawn and terminate between poll iterations.
- **Risk**: Missed living-off-the-land reconnaissance commands executed by attackers or malicious macros.
- **Remediation Plan**: In Sub-phase 2.3, augment polling with event-driven WMI process creation tracing via `Win32_ProcessStartTrace` (WMI event listener in a dedicated background worker) or Windows Event ID 4688 (Process Creation with Command Line Auditing enabled).

### GAP-PROC-02: PID Recycling Ambiguity
- **Symptom**: Windows aggressively recycles Process IDs (PIDs). A high-churn environment could see a terminated PID reassigned to a new process between poll cycles.
- **Risk**: Event correlation could inadvertently link the parentage or actions of a recycled PID to an unrelated new process.
- **Remediation Plan**: Maintain an internal composite identifier `f"{pid}_{int(create_time)}"` across all correlation and event tracking engines.

### GAP-START-01: Exclusion of Windows Scheduled Tasks
- **Symptom**: `startup_monitor.py` does not monitor Windows Task Scheduler entries (`C:\Windows\System32\Tasks` or `ITaskService` COM).
- **Risk**: Modern malware frequently establishes persistence via scheduled tasks (`schtasks /create`) rather than registry Run keys.
- **Remediation Plan**: Implement `ScheduledTaskMonitor` querying `ITaskService` COM API or parsing `schtasks.exe /query /fo CSV` every 30 seconds.

### GAP-START-02: Exclusion of Windows Services Auto-Start Monitoring
- **Symptom**: Does not track creation or modification of Windows Services (`HKLM\SYSTEM\CurrentControlSet\Services`).
- **Risk**: Persistence via malicious service installation goes undetected by the startup monitor.
- **Remediation Plan**: Add `HKLM\SYSTEM\CurrentControlSet\Services` enumeration filtering on `Start = 2` (Automatic) and `Start = 3` (Manual), alerting on new service registrations.

---

## 5. Process & Startup Capability Audit Matrix

| Capability Requirement | Implementation State | Verification Method | Notes |
|---|---|---|---|
| Active Process Enumeration | **VERIFIED** | `psutil` integration test | Full PID, name, exe capture |
| Process Publisher Extraction | **VERIFIED** | `ctypes.windll.version` | Safe in-process PE parsing |
| Binary SHA-256 Hashing | **VERIFIED** | Hash calculation & LRU cache | Verified with test binaries |
| Parent-Child Process Hierarchy | **VERIFIED** | PPID tracking | Accurate tree representation |
| `PROCESS_STARTED` Event Emission | **VERIFIED** | Event Store verification | Emitted with complete payload |
| `PROCESS_STOPPED` Event Emission | **VERIFIED** | Event Store verification | Emitted with duration stats |
| Run / RunOnce Registry Monitoring | **VERIFIED** | Registry test entries | HKCU and HKLM covered |
| Startup Folder Monitoring | **VERIFIED** | Directory scan verification | User and Common folders covered |
| Baseline Drift & Change Detection | **VERIFIED** | Snapshot diff testing | Added, modified, removed events |
| Event-Driven Process Trace (WMI/ETW) | **NOT IMPLEMENTED** | Source Inspection | Relies on 2.0s polling |
| Windows Scheduled Tasks Auditing | **NOT IMPLEMENTED** | Source Inspection | Persistence blind spot |
| Windows Services Persistence Auditing | **NOT IMPLEMENTED** | Source Inspection | Service registry not audited |

---

## 6. Audit Conclusion & Recommended Phase 2 Enhancements

The Process and Startup monitoring modules are **robustly engineered for base-level visibility**, but must be upgraded from pure polling to hybrid event-driven monitoring to achieve enterprise-grade endpoint protection:
1. Implement `Win32_ProcessStartTrace` WMI event subscription for zero-latency process capture.
2. Add composite `(pid, create_time)` entity tracking to prevent PID collision anomalies.
3. Integrate `ScheduledTaskMonitor` and `WindowsServicesMonitor` into `StartupMonitor`.
