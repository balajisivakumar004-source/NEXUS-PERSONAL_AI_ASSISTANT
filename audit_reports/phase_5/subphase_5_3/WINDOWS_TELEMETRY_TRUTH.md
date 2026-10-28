# NEXUS AI ASSISTANT — PHASE 5 | SUB-PHASE 5.3
## REPORT 4: WINDOWS TELEMETRY TRUTH, EVIDENCE TIERING & UNPRIVILEGED OBSERVATION

**Audit Date**: October 28, 2026  
**Auditor**: Windows Endpoint Security Engineer & Telemetry Integrity Specialist  
**Scope**: Defender, Firewall, Process, Service, Scheduled Task, USB, and Login Telemetry Truth  
**Criteria Evaluated**: Criteria K, L, M from Phase 5.3 Verification Matrix  
**Acceptance Classification**: **PASS_WITH_TELEMETRY_GAPS**  

---

### 1. Executive Summary

A critical mandate of Phase 5.3 is validating **Telemetry Truthfulness**: NEXUS must never report simulated, assumed, or unverified security telemetry as fact. When operating under standard unprivileged Windows user accounts, privileged CIM/WMI namespaces and Security Event Logs are restricted by the OS.

The audit verified that NEXUS faithfully reports telemetry uncertainty, applies evidence-level tiering, and refuses to fabricate green "Protected" indicators when live effective state cannot be confirmed.

**Audit Verdict**: **PASS_WITH_TELEMETRY_GAPS (HONEST, UNBIASED, AND ACCURATE EVIDENCE TIERING)**.

---

### 2. Evaluated Criteria & Telemetry Tiering Architecture

NEXUS implements a three-tier evidence taxonomy in `core/system_protection/telemetry_truth.py`:
1. `TelemetryEvidenceLevel.VERIFIED_LIVE` (Confidence 1.0): Verified directly via administrative CIM/API calls.
2. `TelemetryEvidenceLevel.CONFIGURATION_ONLY` (Confidence 0.3 - 0.5): Read from local registry keys, reflecting static configuration but NOT active running enforcement.
3. `TelemetryEvidenceLevel.UNKNOWN` / `UNAVAILABLE_DUE_TO_PERMISSIONS` (Confidence 0.0): Endpoint cannot be queried; explicitly surfaces permission constraints.

#### Criterion K: Windows Defender Status Truth & CIM Failure Handling
- **Observed Host Behavior**: Executing `Get-MpComputerStatus` via PowerShell CIM on unprivileged Windows 11 raises:  
  `CimException: Access to a CIM resource was not available to the client.`
- **Defensive Handling**:
  - `DefenderMonitor` catches `CimException` / `COMError`.
  - Falls back to querying `HKLM\SOFTWARE\Microsoft\Windows Defender`.
  - Sets `evidence_level: TelemetryEvidenceLevel.CONFIGURATION_ONLY`.
  - Sets `effective_state_verified: False`.
  - Caps `confidence_score: 0.3`.
  - Transparently indicates to user: *"Defender configuration read from registry; active real-time scanning cannot be confirmed without elevation."*
- **Result**: **PASS (Zero hallucinated security state)**.

#### Criterion L: Windows Firewall Profile Truth
- **Observed Host Behavior**: Querying `Get-NetFirewallProfile` via CIM raises permission denials for standard users.
- **Defensive Handling**:
  - `FirewallMonitor` detects CIM unavailability.
  - Inspects registry key `HKLM\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\StandardProfile`.
  - Labels evidence `CONFIGURATION_ONLY` with `confidence_score: 0.3` and `effective_state_verified: False`.
  - If registry read is blocked, flags state as `UNKNOWN` rather than reporting all ports secure.
- **Result**: **PASS (Accurate reflection of policy vs live enforcement)**.

#### Criterion M: Unprivileged Operating System Gaps
- **Login Audit**: `LoginMonitor` attempts to read Windows Security Event Log 4624/4625. On standard user accounts, Windows restricts the Security channel. NEXUS reports `status: "UNAVAILABLE_DUE_TO_PERMISSIONS"` and does not fabricate fake successful logins.
- **Scheduled Tasks**: Unprivileged task queries return `None` or sanitized user-owned tasks only; administrative tasks are reported as unverified.
- **Result**: **PASS (Documented telemetry gaps)**.

---

### 3. Summary of Host Observation & Evidence Classification

| Subsystem | Telemetry Method | Effective State Verified? | Evidence Level | Confidence Score | Audit Finding |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Defender** | CIM -> Registry Fallback | No (Unprivileged) | `CONFIGURATION_ONLY` | 0.3 | Accurately reported |
| **Firewall** | CIM -> Registry Fallback | No (Unprivileged) | `CONFIGURATION_ONLY` | 0.3 | Accurately reported |
| **Processes** | `psutil` Process Snapshot | Yes (User Procs) | `VERIFIED_LIVE` | 0.9 | PID reuse tracked |
| **Services** | Registry Service Key | Partial (Static Config) | `CONFIGURATION_ONLY` | 0.5 | 778 services found |
| **Scheduled Tasks** | `schtasks.exe` Read-Only | No (Elevated Needed) | `UNKNOWN` | 0.0 | Gaps reported |
| **USB Devices** | WMI / Registry | Yes (Plugged Devices) | `VERIFIED_LIVE` | 0.8 | Device IDs tracked |
| **Login Auditing** | Security Event Log | No (Elevation Needed) | `UNAVAILABLE_DUE_TO_PERMISSIONS` | 0.0 | Explicit gap recorded |
