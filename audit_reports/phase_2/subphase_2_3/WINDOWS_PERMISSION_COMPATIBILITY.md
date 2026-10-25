# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## WINDOWS PERMISSION COMPATIBILITY & PRIVILEGE BOUNDARIES

### Executive Summary
A critical architectural requirement of NEXUS is seamless operation across various Windows user security levels (Standard User, UAC Medium Integrity, Administrator, and Sandboxed environments). Software that crashes or produces false alarms when executing without administrative elevation is unacceptable in enterprise or consumer environments.

This report documents the privilege boundary testing and graceful degradation design across all Sub-Phase 2.3 collectors.

---

### 1. Privilege Matrix Across Telemetry Sources

| Collector Subsystem | Standard User Mode | Elevated (Admin) Mode | Fallback / Degradation Strategy |
| :--- | :--- | :--- | :--- |
| **Process Monitoring** | Full process enumeration (PIDs, names, create times). Limited access to foreign process cmdlines. | Full command-line inspection and elevated hash computation. | Traps `psutil.AccessDenied` and `NoSuchProcess` safely; records neutral location signals without crashing. |
| **Startup Persistence** | Full read access to HKCU and HKLM Run keys; full access to user and common startup folders. | Full read access. | Standard users have native read permissions across all registered Run/RunOnce hives. |
| **Windows Services** | Full read access to `HKLM\SYSTEM\CurrentControlSet\Services` via `winreg`. | Full read access. | Replaced `OpenSCManager` (which failed with WinError 5) with in-process registry reading. |
| **Scheduled Tasks** | `schtasks.exe /query` returns inventory when Task Scheduler RPC is available. | Full query access. | When RPC is restricted by sandbox, reports `UNAVAILABLE_DUE_TO_PERMISSIONS` instead of failing. |
| **USB Devices** | Full read access to `SYSTEM\CurrentControlSet\Enum\USB*`. | Full read access. | Native read access across USB hardware descriptors. |
| **Login Monitoring** | Reads `TerminalServices-LocalSessionManager` log. | Reads `Security` event log. | Detects elevation failure on Security log, smoothly falls back to TerminalServices channel, and reports honest status. |

---

### 2. Fail-Safe Architectural Rules Enforced

1. **No False Positives from Permission Denials**:
   - Lack of permission to read a specific foreign process or security log is treated as a known visibility limitation, NEVER as an indicator of compromise or malware.
2. **Zero Privilege Elevation Escalation**:
   - NEXUS Shield never requests UAC elevation prompts during background monitoring sweeps.
   - Operations that require administrative rights (such as enrolling a trusted device) are authenticated strictly at the application API layer via owner sessions.
3. **Truthful API Contracts**:
   - Status reporting explicitly states `UNAVAILABLE_DUE_TO_PERMISSIONS` with clear reason codes when a component is constrained by operating system access control lists.
