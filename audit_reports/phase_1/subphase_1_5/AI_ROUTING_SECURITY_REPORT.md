# NEXUS ENTERPRISE SECURITY HARDENING — SUB-PHASE 1.5
## REPORT 06: AI INTENT RECOGNITION & TOOL ROUTING SECURITY

---

### 1. The Threat of Undirected AI Tool Execution

A significant security vulnerability in agentic AI architectures is **Indirect Prompt Injection** and **Uncontrolled Tool Invocation**. When an AI model is equipped with general-purpose operating-system tools (such as launching arbitrary applications or running shell commands), a malicious prompt or untrusted document can instruct the model to execute dangerous binaries, exfiltrate data, or compromise the host machine.

In Sub-Phase 1.5, generic PC Control was decoupled from the AI Brain at the intent recognition and routing layer.

---

### 2. Implementation Architecture

The hardened intent recognition and routing workflow operates deterministically:

```
User Message -> IntentRecognizer (Local Keyword Heuristic)
                     |
                     +---> Matched PC Control Keywords? (volume, screenshot, lock, sleep, open app)
                     |         |
                     |         v
                     |    Intent: "pc_control" / "automation"
                     |    Target: "volume_up" / "screenshot" / "open_app"
                     |         |
                     +---> IntentRouter: Marked "deterministic = True"
                               |
                               v
                     DeviceRouter.execute_action()
                               |
                               v
                     Return Defensive Security Advisory:
                     "Generic PC control actions have been permanently decommissioned for security hardening.
                      For defensive system health, process inspection, and host security, please use NEXUS Shield."
```

#### Key Changes by Module:

1. **`core/intent/intent_recognizer.py`**:
   - Added regex and heuristic detection for workstation controls:
     - Volume manipulation ("turn up volume", "increase volume", "mute volume")
     - Screen capture ("take screenshot", "capture screen", "capture desktop")
     - Workstation lock ("lock pc", "lock computer", "lock workstation")
     - Workstation sleep ("sleep pc", "sleep computer", "put pc to sleep")
   - Maps these queries explicitly to `intent: "pc_control"` with `device: "laptop"`.

2. **`core/intent/intent_router.py`**:
   - Added `"pc_control"` to the deterministic intent allowlist.
   - Prevents generic PC control queries from falling through to external LLM providers (Gemini, Groq, NVIDIA, DeepSeek), avoiding model confusion or hallucinated execution confirmations.

3. **`task_router/device_router.py`**:
   - Disconnected all execution calls to `laptop_controller.open_app` and `laptop_controller.execute_action`.
   - Returns structured response with `status: "decommissioned"` and informative guidance advising user to leverage **NEXUS Shield**.
   - Disconnected all calls to `adb_manager`, returning `status: "deferred"` for mobile commands.

---

### 3. Verification Test Evidence

Automated intent routing test (`test_14_ai_tool_routing_decommissioned_advisory` and `test_15_ai_intent_recognizer_and_router_pc_controls`) verified that:

| User Query | Recognized Intent | Deterministic? | Routed Output Status | Execution Safety |
| :--- | :--- | :--- | :--- | :--- |
| `"open notepad"` | `automation` / `open_app` | **YES** | `decommissioned` | Zero process launched |
| `"launch calculator"` | `automation` / `open_app` | **YES** | `decommissioned` | Zero process launched |
| `"turn up volume"` | `pc_control` / `volume_up` | **YES** | `decommissioned` | Zero volume mutation |
| `"take a screenshot"` | `pc_control` / `screenshot` | **YES** | `decommissioned` | Zero screen data captured |
| `"lock pc"` | `pc_control` / `lock` | **YES** | `decommissioned` | Zero workstation lock |
| `"sleep pc"` | `pc_control` / `sleep` | **YES** | `decommissioned` | Zero workstation sleep |
| `"call John on phone"` | `phone_call` / `place_call` | **YES** | `deferred` | Zero ADB commands dispatched |
