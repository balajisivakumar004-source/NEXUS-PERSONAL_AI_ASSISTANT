# NEXUS System Architecture & Component Topology
**Sub-Phase 1.1 Baseline Audit**
**Date:** October 2026
**Target System:** NEXUS AI Assistant & Protection Core
**Classification:** Internal Technical Audit — READ-ONLY BASELINE

---

## 1. Executive Architecture Summary

NEXUS is a hybrid personal AI assistant and endpoint protection platform running on Windows 11. It combines local Python Flask-based microservices, multi-provider AI reasoning, local contextual memory, file and research intelligence, and an enterprise-grade defensive security monitoring subsystem (NEXUS Shield Phases 1–5).

Historically, the project included generic PC remote control capabilities (process termination, sleep/lock commands, volume adjustments, desktop screenshots, and arbitrary application launching). Under the enterprise hardening charter, this offensive/generic control capability is designated for complete deprecation and isolation in favor of strictly defensive, policy-governed endpoint protection.

---

## 2. Component Topology & Topology Diagram

```mermaid
graph TD
    subgraph Clients["Client Layer"]
        WebHUD["Web HUD UI (ultron_hud.html / static JS)"]
        FlutterApp["Ultron Companion (Flutter / Dart Mobile)"]
    end

    subgraph ServerLayer["Server & Ingress Layer (Port 3000 / 3001)"]
        FlaskServer["Flask Server (server/server.py :3000)"]
        PCBridge["Legacy PC Bridge (server/pc_bridge.py :3001) [DEAD/BROKEN]"]
    end

    subgraph CoreLayer["NEXUS Core & Decision Engine"]
        UltronCore["Ultron Core Orchestrator (core/ultron_core.py)"]
        BrainMgr["AI Brain Manager (ai/brain_manager.py)"]
        TaskRouter["Task & Intent Router (task_router/device_router.py)"]
        MemSys["Contextual Memory (ai/memory_manager.py)"]
    end

    subgraph ServiceEngines["Intelligence & Processing Services"]
        Research["Research Engine (core/research_engine.py)"]
        DocIntel["Document Intelligence (core/document_intelligence.py)"]
        Scheduler["Scheduler & Reminder Engine (services/scheduler.py)"]
        WeatherPlaces["Geo / Weather Services (services/weather.py)"]
    end

    subgraph ShieldSubsystem["NEXUS Shield Defensive Protection (Phases 1-5)"]
        Phase1["Phase 1: Security Posture (Defender & Firewall Monitor)"]
        Phase2["Phase 2: Event Monitor (Process, Startup, USB, Login)"]
        Phase3["Phase 3: Threat Scoring & Signal Correlation"]
        Phase4["Phase 4: Policy Engine & Hash-Chained Audit Ledger"]
        Phase5["Phase 5: Jarvis-Style Conversational Security Intelligence"]
    end

    subgraph LegacyLegacy["Legacy Control [FLAGGED FOR DEPRECATION]"]
        LaptopCtrl["Laptop Controller (laptop_controller.py)"]
    end

    WebHUD -->|HTTP / JSON (Port 3000)| FlaskServer
    FlutterApp -->|HTTP / LAN (Port 3000)| FlaskServer
    FlutterApp -.->|Port 3001 (Broken Node Bridge)| PCBridge

    FlaskServer --> UltronCore
    FlaskServer --> ShieldSubsystem
    FlaskServer --> ServiceEngines
    FlaskServer -.->|Legacy Insecure Routes| LaptopCtrl

    UltronCore --> BrainMgr
    UltronCore --> TaskRouter
    UltronCore --> MemSys
    TaskRouter --> ShieldSubsystem
    TaskRouter --> ServiceEngines

    Phase2 -->|Events| Phase3
    Phase3 -->|Assessments / Alerts| Phase4
    Phase4 -->|Audit Ledger & Actions| Phase5
    Phase1 -->|Posture Evidence| Phase5
    Phase3 -->|Threat Evidence| Phase5
    Phase4 -->|Policy Evidence| Phase5
```

---

## 3. Directory Structure & Module Breakdown

| Directory / File | Type | Architectural Responsibility | Current Status |
| :--- | :--- | :--- | :--- |
| `server/server.py` | Flask App | Primary backend API server (121 routes, port 3000, 0.0.0.0 bind) | Active / Production |
| `server/pc_bridge.py` | Python Bridge | Legacy secondary bridge (port 3001) attempting to run missing `server/server.js` | Broken / Dead Code |
| `core/ultron_core.py` | Python Core | Central coordination engine routing text inputs, memory, and services | Active |
| `core/system_protection/` | Python Package | NEXUS Shield Phases 1–5 defensive security core | Hardened / Verified |
| `core/system_protection/intelligence/` | Python Package | Shield Phase 5 grounded conversational security intelligence | Hardened / Verified |
| `ai/brain_manager.py` | Python Service | Multi-provider LLM connector (Gemini, Groq, NVIDIA, DeepSeek, Cerebras) | Active / High Security Risk |
| `ai/memory_manager.py` | Python Service | SQLite / Vector memory manager with conversation session storage | Active |
| `task_router/device_router.py` | Python Service | Deterministic keyword and NLP intent router | Active |
| `core/research_engine.py` | Python Service | Deep web research synthesizer using SearXNG, Jina, Exa, Serper | Active |
| `core/document_intelligence.py` | Python Service | Local OCR, PDF, XLSX, and DOCX document analyzer | Active |
| `laptop_controller.py` | Python Module | Legacy OS manipulation (volume, lock, sleep, screenshot, app launch) | Insecure / To Deprecate |
| `ultron_hud.html` | Frontend UI | Single-page HTML/JS/CSS cybernetic HUD interface | Active |
| `ultron_companion/` | Flutter App | Cross-platform mobile/desktop client for remote pairing | Postponed / Insecure Secrets |

---

## 4. Execution Paths & Component Interconnections

### 4.1 Ingress & Routing
- **Entry Point:** `server/server.py` started via `python -u server/server.py`.
- **Network Interface:** Default configuration binds to `0.0.0.0:3000` with `CORS(app)` allowing wildcard origins (`*`).
- **Authentication Gateway:** None. Neither header tokens, session cookies, nor IP allowlists are enforced at the Flask middleware layer.

### 4.2 Security Processing Workflow (NEXUS Shield)
1. **Telemetry Ingestion:** `ShieldMonitorService` (`monitor_service.py`) supervises isolated background polling loops for `process_monitor`, `startup_monitor`, `usb_monitor`, and `login_monitor`.
2. **Event Ledger:** Raw telemetry is sanitized (paths redacted) and committed to SQLite (`shield_events.db`).
3. **Signal & Threat Engine:** `threat_monitoring_service.py` evaluates event streams into typed `SecuritySignal` instances, correlates multi-vector activity across temporal windows, and computes deterministic threat scores (0–100).
4. **Defensive Policy Engine:** `policy_engine.py` validates threat evaluations against immutable rules. Actions default to human approval requirement. Executions are logged to a SHA-256 hash-chained ledger (`shield_action_store.py`).
5. **Conversational Intelligence:** User queries regarding system health or security incidents route through `shield_intelligence_service.py`, which gathers factual evidence, validates grounding, and responds without external hallucination.

### 4.3 AI & LLM Dispatch Path
- Queries enter `server.py` at `/api/chat` or `/api/agent/dispatch`.
- `ultron_core.py` extracts intent. If matching security keywords, it dispatches to Shield Intelligence.
- Non-security or open-ended reasoning flows to `ai/brain_manager.py`.
- `brain_manager.py` invokes provider clients (Google Gemini, Groq, NVIDIA NIM, OpenRouter).
- **Security Boundary Violation:** `generate_gemini_response` passes raw API keys in HTTP GET query string parameters.

---

## 5. Background Workers & Concurrency Model

1. **Monitor Supervisor Thread:** Polling threads inside `ShieldMonitorService` run at 5–15 second intervals.
2. **Threat Assessment Worker:** Background worker in `ThreatMonitoringService` sweeps recent events every 10 seconds.
3. **Scheduler Worker:** `services/scheduler.py` runs a background thread checking calendar reminders and triggers notifications via `win10toast` / PowerShell.
4. **Flask WSGI Threading:** Flask development server executes with default multithreading (`threaded=True`).

---

## 6. Data Storage & Persistence Topology

| Storage Component | Technology | Path / Location | Encryption / Integrity |
| :--- | :--- | :--- | :--- |
| Shield Event Store | SQLite3 | `data/shield_events.db` | Plaintext; user-path redaction applied |
| Shield Threat Store | SQLite3 | `data/shield_threats.db` | Plaintext |
| Shield Action Store | SQLite3 | `data/shield_actions.db` | Cryptographic SHA-256 hash chain verification |
| Conversation Memory | SQLite3 | `data/nexus_memory.db` | Plaintext |
| Document Vault | Local Filesystem | `data/vault/` | Unencrypted local filesystem |
| Ephemeral Caches | In-Memory Dicts | Thread-safe locks | Ephemeral |

---

## 7. Architectural Deficiencies & Boundary Violations

1. **Zero Demarcation Between Trusted and Untrusted Callers:** Any local or LAN client can invoke administrative and desktop control actions.
2. **Coexistence of Dangerous Legacy Control with Defensive Shield:** While Shield enforces read-only auditing and human approval, `laptop_controller.py` provides unauthenticated, un-audited command execution and surveillance.
3. **Broken Dependency on Missing Node.js Server:** `server/pc_bridge.py` references `server/server.js`, generating continuous restart loops or unhandled subprocess errors if spawned.
4. **Dual Pairing Logic:** Disjointed pairing tokens between Flutter companion app and Flask backend, creating brittle authorization assumptions.
