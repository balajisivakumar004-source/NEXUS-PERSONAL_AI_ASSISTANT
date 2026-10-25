# NEXUS Shield Sub-Phase 2.4 Audit Report: Persistence Signal Correlation
## Startup Items, Scheduled Tasks & Windows Services Persistence Integration

**Report Date**: 2026-10-25  
**Author**: Windows Persistence Detection Engineer, Endpoint Correlation Architect  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

Adversaries establish persistence across system reboots using multiple distinct Windows mechanisms. In Sub-Phase 2.4, NEXUS Shield expands persistence signal extraction and cross-domain correlation across:
1. **Windows Startup Configurations**: Registry Run keys (`HKCU`/`HKLM`) and Startup folders (`STARTUP_ADDED`, `STARTUP_CHANGED`).
2. **Scheduled Tasks**: Task Scheduler jobs (`TASK_ADDED`, `TASK_CHANGED`).
3. **Windows Services**: Service Control Manager registry registrations (`SERVICE_ADDED`, `SERVICE_CHANGED`).

---

### 2. Signal Types & Weights

| Signal Type | Weight | Severity | Trigger Description |
|---|---|---|---|
| `NEW_STARTUP_ENTRY` | 20 | LOW | New persistence entry registered in registry or folder startup. |
| `STARTUP_TARGET_CHANGED` | 15 | LOW | Existing startup command target path modified. |
| `NEW_SCHEDULED_TASK` | 15 | LOW | New scheduled task registered in Task Scheduler. |
| `SCHEDULED_TASK_MODIFIED` | 15 | LOW | Existing scheduled task action path or triggers modified. |
| `NEW_SERVICE_REGISTERED` | 15 | LOW | New service registered in HKLM\SYSTEM\CurrentControlSet\Services. |
| `SERVICE_TARGET_MODIFIED` | 20 | HIGH | Binary image path modified for an existing Windows service. |

If any persistence action path or binary path points to temporary storage (`\Temp\` or `\AppData\Local\Temp\`), a secondary `TEMP_PATH_EXECUTION` signal is co-emitted.

---

### 3. Cross-Domain Entity Correlation Rules

In `CorrelationEngine`, signals are linked across domains based on normalized executable paths and temporal proximity:
- **Process Launch + Startup Entry**: Process launched from temp + unsigned + registered startup within 10 minutes (`WINDOW_PROCESS_STARTUP`) correlates into a single cluster and triggers a **+20 point correlation bonus**.
- **Process Launch + Scheduled Task**: Process launched from temp + unsigned + registered scheduled task within 10 minutes triggers a **+20 point correlation bonus**.
- **Process Launch + Windows Service**: Process launched from temp + unsigned + registered service within 10 minutes triggers a **+20 point correlation bonus**.

---

### 4. Verification Evidence

- `test_23_correlation_process_and_startup_persistence`: PASS (verified +20 bonus for startup persistence).
- `test_24_correlation_process_and_task_persistence`: PASS (verified +20 bonus for task persistence).
- `test_25_correlation_process_and_service_persistence`: PASS (verified +20 bonus for service persistence).
- `scripts/verify_subphase_2_4_live.py` (Check 10 & 11): PASS (live multi-domain correlation confirmed).
