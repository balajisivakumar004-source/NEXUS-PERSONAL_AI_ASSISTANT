# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## WINDOWS LOGIN & ACCESS EVENT MONITORING HARDENING

### Executive Summary
Monitoring interactive logins, logoffs, session locks, and failed authentication attempts provides early warning against unauthorized physical access or brute-force credential stuffing. In Windows, authentication telemetry is split between high-privilege event channels (Security event log) and standard channels (TerminalServices operational log).

Sub-Phase 2.3 hardened `core/system_protection/login_monitor.py` to support multi-channel ingestion, account lockout (Event ID 4740) mapping, rate-limited query throttling, and conservative burst detection.

---

### 1. Multi-Channel Ingestion & Graceful Degradation

Windows restricts access to `Get-WinEvent -LogName 'Security'` to administrators and members of the Event Log Readers security group. Running under standard user privileges raises access errors.

To address this cleanly:
1. **Primary High-Privilege Channel**:
   - `Get-WinEvent -FilterHashtable @{LogName='Security'; Id=4624,4625,4634,4647,4740,4800,4801}`
   - When accessible, captures full authentication logon types, network origin, and account lockouts.
2. **Standard Non-Elevated Fallback Channel**:
   - `Get-WinEvent -LogName 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational'`
   - Event IDs 21 (Logon), 22 (Shell start), 23 (Logoff), 24 (Disconnect), 25 (Reconnect).
   - Fully readable by standard desktop users without elevation.
3. **Truthful Permission Metadata**:
   - When Security log access is denied, `LoginMonitor.get_status_info()` truthfully reports:
     `"security_log_accessible": False`
     `"security_log_status": "Unavailable with current permissions (Elevated access required)"`

---

### 2. Account Lockout (Event ID 4740) & Event Normalization

Event ID 4740 indicates that the Windows Local Security Authority (LSA) locked a user account due to repeated failed logon attempts.
- In Sub-Phase 2.3, Event ID 4740 is specifically parsed:
  ```python
  elif event_id == 4740:
      mapped_type = EventType.LOGIN_FAILURE
      title = f"Account Locked Out: {account}"
      desc = f"Account lockout observed for account '{account}' from {origin} (Event ID 4740)."
      sev = EventSeverity.HIGH
  ```
- Ensures security operators and the HUD immediately receive an elevated HIGH severity alert on account lockouts.

---

### 3. Rate-Limiting & Burst Detection

1. **PowerShell Query Throttling**:
   - Spawning `Get-WinEvent` too frequently wastes CPU cycles.
   - An in-memory 3.0-second query throttle (`_last_query_ts`) returns cached event results when polled rapidly within a single tick window.
2. **Burst Detection Engine**:
   - Tracks failed login timestamps per account in `_failed_login_burst_tracker`.
   - Threshold: `>= 5 failed logons within 5 minutes (300 seconds)`.
   - On exceeding threshold, emits `REPEATED_LOGIN_FAILURES` at `EventSeverity.HIGH`.
   - Clears tracker for that account immediately following alert emission to prevent cascading alert storms.
