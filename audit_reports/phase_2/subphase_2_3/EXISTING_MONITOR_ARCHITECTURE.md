# NEXUS SHIELD — SUB-PHASE 2.3 ARCHITECTURAL ASSESSMENT
## EXISTING MONITORING ARCHITECTURE & EXTENSION BLUEPRINT

### Executive Summary
Prior to Sub-Phase 2.3, NEXUS Shield maintained basic collectors for Windows Defender and Firewall telemetry (hardened in Sub-Phase 2.2), alongside nascent process and startup polling modules. However, several critical endpoint security monitoring domains remained either unimplemented, prone to PID reuse confusion, lacking credential redaction, or exposing raw hardware identifiers.

This report establishes the baseline evaluation of the existing monitoring architecture and details the design decisions made during Sub-Phase 2.3 to complete all Phase 2 endpoint visibility capabilities.

---

### 1. Existing Component Analysis (Pre-Sub-Phase 2.3)

| Component | Pre-2.3 State | Identified Deficiencies / Vulnerabilities |
| :--- | :--- | :--- |
| **Process Monitoring** | Integer PID keyed dictionary | Vulnerable to kernel PID recycling; command lines recorded plaintext tokens and passwords; unconstrained file hashing caused CPU thrashing. |
| **Startup Persistence** | HKCU & HKLM CurrentVersion\Run | Omitted 32-bit `WOW6432Node` registry subkeys and directory persistence; lacked before/after evidence on `STARTUP_CHANGED`. |
| **Scheduled Tasks** | Completely Missing | Zero visibility into Windows Scheduled Tasks persistence; missing `schtasks` integration. |
| **Windows Services** | Missing / Proposed `psutil` | Attempting `psutil.win_service_iter()` failed with WinError 5 (`OpenSCManager` access denied) without administrator privilege. |
| **USB Device Monitoring** | Naive Registry Read | Emitted raw device instance strings exposing hardware serial numbers; lacked trusted device policy engine. |
| **Authentication & Logins** | Basic Event ID 4624/4625 | No detection of Account Lockouts (Event ID 4740); lacking rate-limiting on query loop. |
| **Monitor Supervisor** | Disconnected intervals | Monitored components lacked unified lifecycle, error isolation, and standardized REST endpoints. |

---

### 2. Hardened Architecture Blueprint

```
                      +---------------------------------------+
                      |         Flask Backend / HUD API       |
                      | (/api/shield/tasks, /services, etc.)  |
                      +-------------------+-------------------+
                                          |
                                          v
                      +---------------------------------------+
                      |        ShieldMonitorService           |
                      | (Thread-safe Coordinator & Supervisor)|
                      +-------------------+-------------------+
                                          |
        +------------------+--------------+---------------+------------------+
        |                  |              |               |                  |
        v                  v              v               v                  v
+---------------+  +---------------+  +-------+  +-----------------+  +--------------+
|ProcessMonitor |  |StartupMonitor |  |TaskMon|  | ServiceMonitor  |  |  UsbMonitor  |
|(PID+Time,     |  |(HKCU/HKLM Run |  |(CSV   |  |(In-Process      |  |(HMAC Pseudo- |
| Redaction,    |  | WOW6432Node,  |  | /fo   |  | Registry Read,  |  |  onymization,|
| Bounded Hash) |  | Startup Dirs) |  | /v)   |  | 0 Subprocesses) |  | Trust Engine)|
+---------------+  +---------------+  +-------+  +-----------------+  +--------------+
        |                  |              |               |                  |
        +------------------+--------------+---------------+------------------+
                                          | Emits Normalized SecurityEvents
                                          v
                      +---------------------------------------+
                      |           ShieldEventStore            |
                      |   (Deduplication & SQLite History)    |
                      +---------------------------------------+
```

---

### 3. Key Design Principles Enforced

1. **Strictly Defensive Read-Only Boundary**:
   - Zero termination of processes.
   - Zero modification of registry keys or startup entries.
   - Zero OS driver blocking or USB ejection.
   - Zero mutation of user accounts or passwords.
   - Generic PC Control remains permanently decommissioned.

2. **In-Process Registry Enumeration for Windows Services**:
   - Rather than executing subprocesses or failing on `OpenSCManager`, NEXUS directly queries `HKLM\SYSTEM\CurrentControlSet\Services` using Python's native `winreg`.
   - Enumerates 780+ system services in ~200ms with zero subprocess spawning and zero privilege elevation.

3. **Composite Identity & Argument Redaction**:
   - Solves Windows PID recycling by indexing processes via `(pid, round(create_time_raw, 2))`.
   - Redacts authentication tokens, API keys, and passwords using regular expression filters prior to event emission.

4. **Privacy-Preserving Hardware Pseudonymization**:
   - Raw hardware serial numbers from USB descriptors are sanitized and hashed with an installation-keyed HMAC-SHA256 salt.
   - Yields clean, stable identifiers (`USB_VID_PID_<HASH>`) without leaking physical hardware serials.
