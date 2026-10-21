# NEXUS ENTERPRISE SECURITY HARDENING — SUB-PHASE 1.5
## REPORT 02: LEGACY PC CONTROL & ATTACK SURFACE INVENTORY

---

### 1. Overview & Context

In legacy iterations of NEXUS, various experimental modules were introduced to provide Jarvis-style workstation control and device automation. While originally intended for convenience, these capabilities represented critical architectural vulnerabilities:
- Arbitrary operating-system binary launching (`os.startfile`, `subprocess.Popen`)
- Arbitrary command execution
- Screen capture surveillance via Windows GDI (`user32.BitBlt`)
- Workstation power manipulation (`PowrProf.SetSuspendState`, `LockWorkStation`)
- Workstation audio and keystroke manipulation (`user32.keybd_event`, `pycaw`)
- Unauthenticated remote process termination (`taskkill`, `fuser`)
- Unauthenticated secondary network listener (`pc_bridge.py` on TCP port 3001)

The approved defensive security architecture replaces all generic PC Control features with **NEXUS Shield Defensive Protection**.

---

### 2. Comprehensive Inventory of Decommissioned Components

| Component / File | Specific Methods / Endpoints | Legacy Vulnerability | Sub-Phase 1.5 Decommissioning State |
| :--- | :--- | :--- | :--- |
| **`laptop_controller/laptop_controller.py`** | `execute_action(action_name)` | Executed workstation lock, sleep, volume manipulation, and screen capture. | **DECOMMISSIONED** — Immediately returns `status: "decommissioned"`, `code: 410`. No OS calls executed. |
| **`laptop_controller/laptop_controller.py`** | `open_app(app_name)` | Launched allowlisted binaries (Notepad, Calculator, CMD, PowerShell, Terminal, VS Code). | **DECOMMISSIONED** — Immediately returns `status: "decommissioned"`, `code: 410`. Zero processes launched. |
| **`laptop_controller/laptop_controller.py`** | `capture_screenshot()` | Captured full desktop GDI screen into base64 JPEG without user permission. | **DECOMMISSIONED** — Returns `status: "decommissioned"`, `code: 410`. Zero screen data captured or exposed. |
| **`laptop_controller/laptop_controller.py`** | `_control_audio(action)` & `_trigger_audio_osd(action)` | Synthesized virtual keystrokes (`keybd_event`) and manipulated master volume. | **DISARMED** — Keystroke generation no-ops; audio manipulation returns decommissioned error. |
| **`laptop_controller/laptop_controller.py`** | `get_allowlisted_apps()` | Enumerated allowlisted application targets for remote execution. | **DECOMMISSIONED** — Returns empty list `[]`. |
| **`server/server.py`** | `POST /api/pc/action` | HTTP entry point for remote OS actions. | **CONTAINED & DECOMMISSIONED** — Returns HTTP 403/410 with `status: "decommissioned"`, `contained: True`. |
| **`server/server.py`** | `POST /api/pc/open-app` | HTTP entry point for remote application launching. | **CONTAINED & DECOMMISSIONED** — Returns HTTP 403/410 with `status: "decommissioned"`, `contained: True`. |
| **`server/server.py`** | `GET /api/pc/apps` | HTTP entry point for application catalog enumeration. | **MIGRATED** — Returns HTTP 200 with `status: "decommissioned"`, `count: 0`, `apps: []`. |
| **`server/server.py`** | `forward_to_scheduler_bridge()` | Dispatched scheduler sync requests to TCP port 3001 with 2s timeout. | **RETIRED & SHORT-CIRCUITED** — Directly dispatches to canonical local `ScheduleService` with zero network roundtrips. |
| **`server/pc_bridge.py`** | `force_kill_ultron()` | Terminated local processes via `taskkill /F /PID`. | **DISARMED** — Returns `False` without invoking any process termination commands. |
| **`server/pc_bridge.py`** | `POST /start` & `POST /stop` | Spawns node subprocesses and terminates port 3000 processes. | **DECOMMISSIONED** — Returns HTTP 410 Decommissioned. Zero processes spawned or killed. |
| **`server/pc_bridge.py`** | TCP Port 3001 Listener | Standalone secondary HTTP server. | **RETIRED** — Unbound from startup scripts; port 3001 verified closed. |
| **`scripts/install_startup.bat`** | `UltronPCBridge.vbs` creation | Hardcoded startup script placing bridge listener in Windows Startup. | **DISARMED** — Displays decommissioned notice and exits without creating startup VBS shortcut. |
| **`task_router/device_router.py`** | `execute_action()` PC routes | Dispatched AI intent to `laptop_controller.open_app` and `execute_action`. | **DISCONNECTED & ADVISORY** — Returns defensive advisory explaining PC Control is retired and directing user to Shield. |
| **`core/intent/intent_recognizer.py`** | Keyword heuristics | Missing classification for PC controls, leaking to general AI models. | **HARDENED** — Explicitly classifies volume, screenshot, lock, sleep as `pc_control` intents. |
| **`core/intent/intent_router.py`** | `is_deterministic()` | Handled legacy automation. | **HARDENED** — Marks `pc_control` as deterministic, ensuring immediate intercept without AI provider exposure. |
| **`core/execution/task_manager.py`** | `execute()` | Dispatched legacy task execution to `laptop_controller`. | **DISARMED** — Returns decommissioned/deferred advisories. |
| **`ultron_hud.html`** | `triggerPCAction()`, `launchPCApp()`, `triggerPCSleep()` | Frontend script functions that previously sent POST requests to PC routes. | **DISARMED** — Displays non-disruptive HUD toast advisories without calling backend mutating endpoints. |

---

### 3. Preserved Defensive Telemetry Subsystems

The following components were explicitly audited and verified as legitimate, non-mutating defensive telemetry required by the HUD gauges and NEXUS Shield:

1. **`laptop_controller.get_telemetry()`**: Genuine hardware metrics (CPU %, RAM used/total, Disk C: allocated, System Uptime, Battery status, Network I/O, OS info, Hostname).
2. **`laptop_controller.get_processes(limit)`**: Top active memory-consuming host processes for Shield security audits, stripping command-line arguments to prevent credential leakage.
3. **`GET /api/pc/telemetry`**: Authenticated read-only endpoint powering HUD system status gauges.
4. **`GET /api/pc/status`**: Authenticated read-only endpoint returning host connectivity status.
5. **`GET /api/pc/processes`**: Authenticated read-only endpoint for defensive process inspection.
