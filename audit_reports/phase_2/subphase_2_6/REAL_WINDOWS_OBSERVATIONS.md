# NEXUS Shield Sub-Phase 2.6: Real Windows Host Observations

## 1. Scope & Execution Principles
In accordance with Sub-Phase 2.6 safety directives:
- All live Windows host evaluations are strictly **read-only observations**.
- No operating system configurations, registry keys, Windows Defender policies, or Windows Firewall rules were modified.
- No real malware was executed or simulated with live binaries; zero processes were terminated.

---

## 2. Windows Endpoint Subsystems Evaluation

### A. Windows Defender Telemetry
- **Method**: Execution of `Get-MpComputerStatus` via PowerShell in sandboxed environment.
- **Observed Behavior**:
  - In restricted CIM/WMI sandboxes, direct WMI queries return `CimException: Access to a CIM resource was not available to the client.`
  - NEXUS Shield correctly handles this exception, falling back gracefully to configuration-only registry checks (`HKLM\SOFTWARE\Policies\Microsoft\Windows Defender`).
  - The HUD faithfully displays `COLLECTION_ERROR` or `CONFIGURATION_ONLY` badge and does NOT claim unverified active protection.

### B. Windows Firewall Telemetry
- **Method**: Execution of `Get-NetFirewallProfile` via PowerShell.
- **Observed Behavior**:
  - Authoritative firewall profile status queries evaluate Domain, Private, and Public profiles.
  - Where authoritative WMI is accessible, profiles return `Enabled: True`.
  - When timed out or restricted, Shield records status `UNKNOWN` or `COLLECTION_ERROR` without fabricating an outage.

### C. Running Processes
- **Method**: Enumeration via `psutil.process_iter()`.
- **Observed Behavior**:
  - Successfully enumerates active Windows processes, PIDs, executable paths, memory RSS, and CPU utilization.
  - Correctly flags unsigned processes in temp directories as `SUSPICIOUS_INDICATOR` without escalating to confirmed malware incident.

### D. Startup Entries
- **Method**: Inspection of Registry `Run` keys (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, `HKLM\Software\Microsoft\Windows\CurrentVersion\Run`) and user Startup folder.
- **Observed Behavior**:
  - Correctly enumerates registered auto-start applications.
  - Read-only; zero keys created or modified.

### E. Scheduled Tasks
- **Method**: Execution of `schtasks /query /fo csv /v`.
- **Observed Behavior**:
  - Under restricted permissions, `schtasks.exe` returns non-zero exit code or access denied.
  - NEXUS Shield assigns `UNAVAILABLE_DUE_TO_PERMISSIONS` and displays banner `#shield-tasks-perm-banner`.
  - Zero task deletion events are falsely generated.

### F. Windows Services
- **Method**: Enumeration via `psutil.win_service_iter()`.
- **Observed Behavior**:
  - Successfully lists installed system services, display names, and start types.

### G. USB Removable Storage Devices
- **Method**: WMI query against `Win32_PnPEntity` and `Win32_DiskDrive`.
- **Observed Behavior**:
  - Connected USB mass storage devices are enumerated.
  - Hardware serial numbers are hashed with SHA-256 (`id_hash`).
  - Unknown devices are listed as `UNKNOWN`, never falsely assumed to be malicious.

### H. Interactive Logins
- **Method**: Enumeration via `psutil.users()`.
- **Observed Behavior**:
  - Reports current active Windows user session, terminal, and logon timestamp.
