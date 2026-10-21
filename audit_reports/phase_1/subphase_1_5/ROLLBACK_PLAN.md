# NEXUS ENTERPRISE SECURITY HARDENING — SUB-PHASE 1.5
## REPORT 11: ROLLBACK & DISASTER RECOVERY PLAN

---

### 1. Scope & Purpose

This document provides explicit, step-by-step technical procedures to revert the changes introduced in Sub-Phase 1.5 in the event of an unforeseen production anomaly.

---

### 2. Baseline References

- **Pre-Sub-Phase 1.5 Baseline Branch:** `hardening/phase1-subphase1.4`
- **Pre-Sub-Phase 1.5 Commit Hash:** `6f88149301db5435012ea2c1f0b09f485dbb430a`
- **Sub-Phase 1.5 Implementation Branch:** `hardening/phase1-subphase1.5`

---

### 3. File Modification Ledger

The files modified during Sub-Phase 1.5 are strictly limited to:

1. `laptop_controller/laptop_controller.py` — Disarmed action execution, screen capture, audio manipulation; preserved telemetry.
2. `core/execution/task_manager.py` — Disarmed legacy task manager execution dispatch.
3. `task_router/device_router.py` — Disconnected PC control / app launch; routed to defensive advisory.
4. `core/intent/intent_recognizer.py` — Added heuristic detection for PC control keywords.
5. `core/intent/intent_router.py` — Classified `pc_control` as deterministic.
6. `server/server.py` — Updated `/api/pc/*` routes, `before_request` decommissioned contract, and scheduler bridge decoupling.
7. `server/pc_bridge.py` — Disarmed `force_kill_ultron`, `/start`, and `/stop`.
8. `scripts/install_startup.bat` — Disarmed automatic creation of `UltronPCBridge.vbs`.
9. `ultron_hud.html` — Updated legacy helper functions with HUD toasts; removed application polling.

---

### 4. Step-by-Step Rollback Instructions

#### Step 1: Terminate Background Server Process
```powershell
# Identify and terminate any active server process bound to port 3000
netstat -ano | findstr :3000
# Terminate the PID identified (e.g., PID 6596)
taskkill /F /PID <PID>
```

#### Step 2: Full Git Branch Rollback (Complete Reversion)
To revert the entire repository to the Sub-Phase 1.4 baseline:
```bash
git checkout hardening/phase1-subphase1.4
git branch -D hardening/phase1-subphase1.5
```

#### Step 3: Granular File-by-File Rollback
To selectively revert individual files to their Sub-Phase 1.4 state while remaining on the branch:
```bash
git checkout 6f88149 -- laptop_controller/laptop_controller.py
git checkout 6f88149 -- core/execution/task_manager.py
git checkout 6f88149 -- task_router/device_router.py
git checkout 6f88149 -- core/intent/intent_recognizer.py
git checkout 6f88149 -- core/intent/intent_router.py
git checkout 6f88149 -- server/server.py
git checkout 6f88149 -- server/pc_bridge.py
git checkout 6f88149 -- scripts/install_startup.bat
git checkout 6f88149 -- ultron_hud.html
```

#### Step 4: Restart Server & Verify Baseline
```powershell
python -u server/server.py
python scratch/test_subphase_1_4_auth_security.py
```
Confirm all 13 Sub-Phase 1.4 tests pass to restore baseline confidence.
