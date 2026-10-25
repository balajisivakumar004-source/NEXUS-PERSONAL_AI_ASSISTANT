# NEXUS SHIELD SUB-PHASE 2.1 — DEFENSIVE ACTION POLICY & APPROVAL AUDIT
**Subsystem**: Defensive Action Authorization, Approval Tokens, TOCTOU Validation & Execution  
**Document**: `audit_reports/phase_2/subphase_2_1/DEFENSIVE_ACTION_POLICY_AUDIT.md`  
**Date**: October 25, 2026  
**Auditor**: Independent Windows Endpoint Security Audit Team  
**Status**: AUDITED — ROBUST SAFETY BOUNDARIES WITH TOCTOU HARDENING GAPS  

---

## 1. Executive Summary

This audit assesses the implementation, security boundaries, and authorization controls governing defensive actions within NEXUS Shield:
- **Action Models & Enums**: `core/system_protection/policy_models.py`
- **Audit Persistence**: `core/system_protection/action_store.py`
- **Policy Engine**: `core/system_protection/policy_engine.py`
- **Human Approval Service**: `core/system_protection/approval_service.py`
- **Action Executor**: `core/system_protection/action_executor.py`

A critical architectural mandate of NEXUS Shield is the **permanent containment of remote-control risk**. Unlike generic PC control systems, NEXUS Shield strictly prohibits arbitrary command execution, arbitrary file deletion, and generic process termination. All protective operations are restricted to a closed, deterministic enum executed through safe, platform-native interfaces under explicit owner authorization.

The audit confirms that the action subsystem enforces **strict dry-run safety by default**, cryptographically bound approval challenges, and immutable audit logging. Key gaps include timeout bounds on antimalware remediation and formal undo/rollback workflows.

---

## 2. Allowlisted Defensive Action Boundaries

Defensive actions are strictly constrained to the `DefensiveActionType` enum. Any action identifier not present in this enum is rejected at schema validation time:

| Action Identifier | Target Component | Invocation Mechanism | Approval Required? | Default Cooldown |
|---|---|---|---|---|
| `REQUEST_DEFENDER_QUICK_SCAN` | Microsoft Defender | `MpCmdRun.exe -Scan -ScanType 1` | No (Low Impact) | 600s |
| `REQUEST_DEFENDER_CUSTOM_SCAN` | Microsoft Defender | `MpCmdRun.exe -Scan -ScanType 3 -File <path>` | No (Low Impact) | 300s |
| `REQUEST_DEFENDER_REMEDIATION` | Active Threat Detection | `MpCmdRun.exe -Restore -Path` or clean | **YES (Owner Challenge)** | 120s |
| `LOCK_WORKSTATION_FOR_SECURITY_POLICY`| Windows Desktop Session | `ctypes.windll.user32.LockWorkStation()` | **YES (Owner Challenge)** | 60s |
| `MARK_DEVICE_UNTRUSTED` | Device Allowlist Registry | SQLite `trusted_devices` update | No (Low Impact) | 10s |
| `ACKNOWLEDGE_THREAT` | Threat Incident Store | Incident status transition | No (Low Impact) | None |
| `SUPPRESS_FALSE_POSITIVE` | Threat Incident Store | Threat suppression rule creation | **YES (Owner Challenge)** | None |

### Explicitly Excluded & Prohibited Actions
- `TERMINATE_PROCESS`: Strictly excluded. NEXUS Shield does not kill processes directly; it relies on Defender remediation to neutralize active malware binaries.
- `DELETE_FILE`: Strictly excluded. No arbitrary file deletion primitives exist.
- `RUN_SHELL_COMMAND`: Strictly excluded. No dynamic shell dispatching.

---

## 3. Human-in-the-Loop Approval Workflow (`approval_service.py`)

To prevent automated runaway execution or privilege escalation via compromised internal components, high-impact actions require explicit owner challenge approval:

```
[Threat Escalation / Policy Trigger]
               │
               ▼
[PolicyEngine.evaluate_action(action_request)]
               │
               ├─► Requires Approval? ──► NO ──► Execute Directly via ActionExecutor
               │
               ▼ YES
[ApprovalService.create_challenge()]
   - Generates Cryptographic Challenge Token (secrets.token_urlsafe(32))
   - Records Expiry TTL (300 seconds)
   - Emits PENDING_APPROVAL Status to Action Store & HUD
               │
               ▼
[Owner Reviews Incident Details & Action Parameters in HUD]
               │
   ┌───────────┴───────────┐
   ▼                       ▼
[APPROVE]               [REJECT]
Submits Token           Action Transitioned to REJECTED
via POST /approve       Audit Logged
   │
   ▼ Token Validated & Consumed (Single-Use)
[ActionExecutor.execute()]
```

---

## 4. Time-Of-Check to Time-Of-Use (TOCTOU) Validation (`action_executor.py`)

A major security flaw in automated remediation systems is the TOCTOU race condition—where a file, threat, or device state changes between the moment approval is requested and the moment the action executes.

`ActionExecutor` implements double-verification guards:
1. **Defender Remediation Verification**:
   - **Pre-execution Check**: Inspects `Get-MpThreatDetection` to verify that the target threat ID is still actively flagged by the engine. If the threat was already quarantined or cleared by the user, execution is aborted with `STATE_ALREADY_RESOLVED`.
   - **Post-execution Verification**: Queries Defender status after remediation to confirm the threat has transitioned to `Cleaned` or `Quarantined`.
2. **Workstation Locking Safeguard**:
   - Invokes `user32.LockWorkStation()` directly in-process. Does not spawn external scripts or rundll32.exe. Returns boolean success.
3. **Custom Scan Path Validation**:
   - Resolves target path to absolute canonical path via `os.path.realpath()`.
   - Verifies path exists on a local fixed drive and contains no control characters, newlines, or command injection metacharacters.

---

## 5. Execution Modes: Dry-Run vs. Active

To guarantee zero accidental disruption during development, testing, and audits, `ActionExecutor` enforces execution mode controls:

- **`DRY_RUN` Mode (Default)**:
  - Enforced when environment variable `NEXUS_SHIELD_ACTION_MODE=dry_run` or unset.
  - All validation checks, policy evaluations, and approval challenge flows execute normally.
  - The actual OS invocation (`MpCmdRun.exe` or `LockWorkStation`) is intercepted and logged as `SIMULATED_EXECUTION`.
  - The audit database records the action as `DRY_RUN_COMPLETED`.
- **`ACTIVE` Mode**:
  - Requires explicit runtime configuration `NEXUS_SHIELD_ACTION_MODE=active`.
  - Executes live Windows security commands.

---

## 6. Identified Architectural & Technical Gaps

### GAP-ACT-01: MpCmdRun.exe Execution Timeout Enforcement
- **Symptom**: If Microsoft Defender Antivirus engine hangs, encounters a locked archive, or is servicing another full scan, `MpCmdRun.exe` can block indefinitely if not assigned a strict timeout.
- **Risk**: Worker thread exhaustion in `ActionExecutor`.
- **Remediation Plan**: Enforce strict `subprocess.run(..., timeout=120.0)` for quick scans and remediation, capturing `subprocess.TimeoutExpired` and logging `EXECUTION_TIMEOUT`.

### GAP-ACT-02: Absence of Undo / Rollback Workflow for Device Policies
- **Symptom**: When `MARK_DEVICE_UNTRUSTED` is executed, there is no direct `/api/shield/actions/<id>/rollback` endpoint.
- **Risk**: An owner accidentally untrusting a primary USB keyboard or mouse must manually navigate to trusted device settings and reconstruct the device entry.
- **Remediation Plan**: Implement `rollback_action(action_id)` for reversible action types (`MARK_DEVICE_UNTRUSTED`, `SUPPRESS_FALSE_POSITIVE`).

### GAP-ACT-03: Action Rate Limiting on Consecutive Failures
- **Symptom**: While cooldowns exist between identical actions, there is no progressive backoff if an action repeatedly fails due to permissions or OS errors.
- **Risk**: Repeated automated retries could trigger OS logging loops.
- **Remediation Plan**: Introduce an exponential backoff penalty (1x, 2x, 4x cooldown) for actions returning `EXECUTION_FAILED`.

---

## 7. Action Policy Capability Audit Matrix

| Capability Requirement | Implementation State | Verification Method | Notes |
|---|---|---|---|
| Closed Action Enum (`DefensiveActionType`) | **VERIFIED** | Enum schema inspection | Prevents arbitrary actions |
| Absence of Arbitrary Shell Execution | **VERIFIED** | Codebase-wide AST search | Zero shell execution in Shield |
| Absence of Generic Process Kill | **VERIFIED** | Codebase-wide AST search | Process kill prohibited |
| Human-in-the-Loop Challenge Tokens | **VERIFIED** | Token generation & expiry test | Cryptographically random, 300s TTL |
| Defender Threat Pre-Verification (TOCTOU) | **VERIFIED** | Simulated state change | Aborts if already resolved |
| In-Process Workstation Lock (`user32`) | **VERIFIED** | ctypes export verification | Direct DLL invocation |
| Dry-Run Mode Safety Guard | **VERIFIED** | Runtime test in dry_run | Successfully logs simulated runs |
| Immutable SQLite Audit Trail | **VERIFIED** | DB append verification | WAL journal preserved |
| Subprocess Timeout Enforcement | **PARTIALLY IMPLEMENTED** | Source inspection | Needs explicit timeout wrapper |
| One-Click Rollback Workflow | **NOT IMPLEMENTED** | API route inspection | Rollback route missing |

---

## 8. Audit Conclusion & Recommended Phase 2 Enhancements

The Defensive Action and Policy subsystem is **exemplary in its restraint and security posture**. It proves that defensive remediation can be achieved without exposing the host to remote administration risks:
1. Enforce strict subprocess timeouts (120s) on all `MpCmdRun.exe` invocations.
2. Implement automated rollback workflows for reversible device and suppression policies.
3. Maintain `DRY_RUN` as the permanent default in all non-production environments.
