# NEXUS ENTERPRISE SECURITY HARDENING — SUB-PHASE 1.5
## REPORT 03: STRATEGIC DECOMMISSIONING & ATTACK SURFACE REDUCTION PLAN

---

### 1. Architectural Philosophy

The enterprise security architecture of NEXUS is built on the fundamental principle that **an AI assistant must never function as a general-purpose remote execution bridge**. Permitting an AI system or network client to execute arbitrary operating-system commands, manipulate desktop state, capture screens, or terminate processes creates an unacceptable attack vector for:
- Remote code execution (RCE) via prompt injection
- Privilege escalation via uncontrolled binary spawning
- Surveillance and data exfiltration via desktop screen capture
- Denial of Service (DoS) via unauthorized process termination or workstation suspension

Sub-Phase 1.5 executes the formal transition from generic PC Control to **strictly defensive PC Security and Protection**.

```
[LEGACY MODEL (High Attack Surface)]
User / AI Prompt -> Intent Recognizer -> Laptop Controller -> OS Execution (CMD, Powershell, GDI Screen, Taskkill)
                                     -> Port 3001 Bridge   -> Process Killing / Subprocess Spawning

[HARDENED DEFENSIVE MODEL (Zero Attack Surface)]
User / AI Prompt -> Intent Recognizer (pc_control) -> Device Router -> Defensive Security Advisory ("Use Shield")
API Client       -> Flask Route Guard (HTTP 403/410) -> Fails Closed
Telemetry Client -> Authenticated Read-Only Route   -> Genuine Hardware Telemetry (CPU, RAM, Disk)
Security Admin   -> NEXUS Shield (Phases 1-5)       -> Defensive Policy Enforcement & Supervised Remediation
```

---

### 2. Phased Decommissioning Strategy

The decommissioning execution was divided into four distinct phases to guarantee zero regression:

#### Phase A: Underlying Engine Disarmament (`laptop_controller`)
- Disarm all action handlers in `laptop_controller.py` so that any caller (direct Python import, task router, or API route) immediately receives an explicit decommissioned response.
- Remove application registry launch lambdas (`os.startfile`, `subprocess.Popen`, `webbrowser.open`).
- Strip desktop GDI capture buffers (`BitBlt`, `user32.ReleaseDC`).
- Disable synthetic keystroke dispatch (`user32.keybd_event`).
- Preserve 100% of read-only telemetry sampling (`get_telemetry()`, `get_processes()`).

#### Phase B: Network Route Containment (`server.py`)
- Configure `before_request` hook to intercept all requests targeting `/api/pc/action` and `/api/pc/open-app` with HTTP 403/410 Fail-Closed responses.
- Migrate `GET /api/pc/apps` to return an empty allowlist with explicit `status: "decommissioned"`.
- Preserve authenticated read-only access to `/api/pc/telemetry`, `/api/pc/status`, and `/api/pc/processes`.
- Remove secondary network dependencies (short-circuit `forward_to_scheduler_bridge` directly to local `ScheduleService`).

#### Phase C: AI Tool Routing & Intent Decoupling (`core/intent` & `task_router`)
- Add explicit heuristic detection in `intent_recognizer.py` for PC control commands ("turn up volume", "take a screenshot", "lock pc", "sleep pc").
- Configure `intent_router.py` to classify `pc_control` as deterministic.
- Update `device_router.py` to intercept all PC control actions and return an informative defensive advisory directing the user to NEXUS Shield.
- Ensure phone companion intents remain deferred with clear user feedback.

#### Phase D: Secondary Bridge Service Retirement (`pc_bridge.py` & `.bat` scripts)
- Disarm process termination (`force_kill_ultron`) in `pc_bridge.py`.
- Disarm `/start` and `/stop` endpoints in `BridgeHTTPHandler`.
- Neutralize `scripts/install_startup.bat` so it does not install `UltronPCBridge.vbs`.
- Verify port 3001 is closed and not spawned on application launch.

#### Phase E: Frontend HUD Alignment (`ultron_hud.html`)
- Align legacy helper functions in `ultron_hud.html` to display informative toast notifications.
- Prevent automated polling of application catalogs.
- Ensure dashboard telemetry gauges, hardware charts, and Plasma Orb animations remain pristine.
