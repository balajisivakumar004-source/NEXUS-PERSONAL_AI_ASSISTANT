# NEXUS SHIELD PHASE 2 — MASTER IMPLEMENTATION PLAN
**Subsystem**: Engineering Roadmap for Sub-phases 2.2 through 2.6  
**Document**: `audit_reports/phase_2/subphase_2_1/PHASE_2_IMPLEMENTATION_PLAN.md`  
**Date**: October 25, 2026  
**Auditor**: Independent Windows Endpoint Security Audit Team  
**Status**: APPROVED & ACTIONABLE  

---

## 1. Executive Strategy & Phased Architecture

Based on the empirical findings of the Sub-phase 2.1 audit, NEXUS Shield already possesses a mature, highly capable architecture comprising 26 core modules, 38 API endpoints, and a 12-subtab HUD management console.

The objective of Phase 2 is **not to reinvent existing modules**, but to:
1. **Eliminate Performance Bottlenecks**: Replace heavy PowerShell subprocess polling with native Win32/COM/WMI APIs to reduce idle CPU consumption from 12% to <1.5%.
2. **Close Endpoint Visibility Gaps**: Ingest Windows Scheduled Tasks, Services persistence, high-risk firewall rules, and transient processes.
3. **Establish Rigorous Automated Test Coverage**: Elevate the 9 `IMPLEMENTED_NOT_VERIFIED` capability domains to `IMPLEMENTED_AND_VERIFIED` by creating comprehensive unit and integration suites in `tests/`.
4. **Harden Defensive Action & UI Streaming**: Enforce strict execution timeouts, provide one-click policy rollbacks, and virtualize HUD timeline streaming.

Each sub-phase is designed as an isolated, independently testable gate with strict STOP boundaries.

---

## 2. Phased Engineering Breakdown

```
[Sub-phase 2.1: Audit & Gap Analysis] ──► (COMPLETED)
                 │
                 ▼
[Sub-phase 2.2: Posture Telemetry & Firewall Rule Auditing]
  - In-process WMI/COM for Defender & Firewall
  - Inbound high-risk firewall rule auditor
  - Dedicated posture test suite in tests/
                 │
                 ▼
[Sub-phase 2.3: Native Host Monitors & Persistence Coverage]
  - Native Win32 wevtapi / win32evtlog login monitoring (CPU fix)
  - Scheduled Tasks (ITaskService) & Services persistence
  - WM_DEVICECHANGE / SetupAPI USB presence & volume mapping
  - Dedicated monitor test suite in tests/
                 │
                 ▼
[Sub-phase 2.4: Threat Engine & MITRE ATT&CK Hardening]
  - Formal MITRE ATT&CK taxonomy & typed mapping
  - Configurable temporal correlation windows
  - Asynchronous, non-blocking desktop toast queue
  - Dedicated threat & scoring test suite in tests/
                 │
                 ▼
[Sub-phase 2.5: Action Safety, Policy Rollback & UI Virtualization]
  - MpCmdRun.exe timeout wrappers & error handlers
  - Action rollback endpoints (MARK_DEVICE_UNTRUSTED)
  - HUD Timeline DOM virtualization & visibility throttling
  - Dedicated action & approval test suite in tests/
                 │
                 ▼
[Sub-phase 2.6: End-to-End Acceptance & Browser Verification]
  - Full automated regression suite (>50 new tests)
  - Playwright browser verification of 12-subtab HUD cockpit
  - Rebuilding distribution zip (NEXUS_Project.zip < 10 MB)
  - Final Phase 2 Certification Report
```

---

## 3. Detailed Sub-Phase Specifications

### Sub-Phase 2.2 — Posture Telemetry & Firewall Rule Auditing
- **Target Files**:
  - `core/system_protection/defender_monitor.py` (Add WMI `MSFT_MpComputerStatus` provider with PowerShell fallback).
  - `core/system_protection/firewall_monitor.py` (Add `HNetCfg.FwPolicy2` COM provider and `netsh` fallback).
  - `core/system_protection/firewall_rule_auditor.py` (New module: Audits dangerous inbound allow rules on Public/Any profiles).
  - `server/server.py` (Register `/api/shield/firewall/rules` endpoint).
  - `tests/test_shield_posture_comprehensive.py` (New test suite).
- **Acceptance Criteria**:
  - Defender and Firewall queries execute in <25ms in-process without spawning `powershell.exe`.
  - Inbound allow rules on ports 4444, 3389, 22 on Public profiles are flagged as security warnings.
  - 100% test pass on mock and live platforms.
- **Stop Boundary**: STOP immediately after Sub-phase 2.2 verification; do not proceed to 2.3 without sign-off.

---

### Sub-Phase 2.3 — Native Host Monitors & Persistence Coverage
- **Target Files**:
  - `core/system_protection/login_monitor.py` (Refactor to use native `wevtapi.dll` / `win32evtlog`; eliminate periodic PowerShell invocations).
  - `core/system_protection/startup_monitor.py` (Add `ScheduledTaskAuditor` via `ITaskService` and `WindowsServicesAuditor`).
  - `core/system_protection/usb_monitor.py` (Add `WM_DEVICECHANGE` listener and volume drive letter resolver).
  - `core/system_protection/process_monitor.py` (Add composite `(pid, create_time)` entity tracking).
  - `tests/test_shield_monitors_comprehensive.py` (New test suite).
- **Acceptance Criteria**:
  - Idle CPU drops from 12% to <1.5%.
  - Unauthorized new Scheduled Task or Service triggers `PERSISTENCE_DRIFT` event.
  - USB insertion immediately resolves to drive letter (e.g. `E:\`).
- **Stop Boundary**: STOP immediately after Sub-phase 2.3 verification.

---

### Sub-Phase 2.4 — Threat Engine & MITRE ATT&CK Hardening
- **Target Files**:
  - `core/system_protection/threat_models.py` (Add typed `MitreTechnique` models and enum classifications).
  - `core/system_protection/signal_engine.py` (Map all 8 heuristics to official MITRE ATT&CK techniques).
  - `core/system_protection/correlation_engine.py` (Implement configurable correlation windows: 300s burst, 1800s persistence).
  - `core/system_protection/alert_engine.py` (Implement non-blocking thread queue for Windows Toast notifications).
  - `tests/test_shield_threat_engine_comprehensive.py` (New test suite).
- **Acceptance Criteria**:
  - Every detected threat incident exposes structured `mitre_techniques` (e.g. `T1059.001`, `T1547.001`).
  - Toast delivery cannot block caller threads under any OS condition.
- **Stop Boundary**: STOP immediately after Sub-phase 2.4 verification.

---

### Sub-Phase 2.5 — Action Safety, Policy Rollback & UI Virtualization
- **Target Files**:
  - `core/system_protection/action_executor.py` (Enforce 120s timeout on `MpCmdRun.exe` and rollback handlers).
  - `core/system_protection/approval_service.py` (Immediate token purge on rejection).
  - `server/server.py` (Register `POST /api/shield/actions/<id>/rollback`).
  - `static/ultron_hud.html` (Add DOM virtualization for Timeline; bind centralized visibility throttling).
  - `tests/test_shield_actions_and_approvals.py` (New test suite).
- **Acceptance Criteria**:
  - `MpCmdRun.exe` hangs abort gracefully after 120s with `EXECUTION_TIMEOUT`.
  - Reversing a device untrust policy restores trusted status with audit logging.
  - Timeline renders smoothly with 10,000+ events without browser lag.
- **Stop Boundary**: STOP immediately after Sub-phase 2.5 verification.

---

### Sub-Phase 2.6 — End-to-End Acceptance & Browser Verification
- **Target Files**:
  - `tests/test_shield_e2e_integration.py` (Full end-to-end integration suite).
  - `tests/test_shield_browser_acceptance.py` (Playwright automated browser tests covering all 12 HUD subtabs).
  - `scripts/create_distribution_zip.py` (Rebuild distribution archive).
  - `audit_reports/phase_2/PHASE_2_FINAL_ACCEPTANCE_REPORT.md` (Final certification deliverable).
- **Acceptance Criteria**:
  - All unit, integration, and browser test suites pass with 100% success.
  - Total passing non-browser tests reach >285.
  - `NEXUS_Project.zip` verified < 10 MB.
  - Zero generic PC control, zero active voice chat, zero active Android ADB.
- **Stop Boundary**: Final completion of Phase 2. Hand off to Phase 3 (AI Brain Improvements).

---

## 4. Safety Invariants & Architectural Non-Negotiables

Throughout all Phase 2 sub-phases, the following boundaries remain absolute:
1. **Generic PC Control Strictly Prohibited**: No arbitrary shell execution, no mouse/keyboard emulation, no arbitrary process termination.
2. **Voice Chat & Android ADB Postponed**: Neither subsystem may be initialized, imported, or enabled during Phase 2.
3. **Telemetry Truth**: The UI and backend must never conflate missing telemetry with `DISABLED` or `COLLECTION_ERROR` with safety.
4. **Isolated Test Execution**: Automated tests must run against temporary fixtures and isolated SQLite databases, never altering `data/shield_events.db`, `data/auth/`, or host registry settings.
