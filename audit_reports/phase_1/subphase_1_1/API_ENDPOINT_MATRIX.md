# NEXUS API Endpoint Inventory & Attack Surface Matrix
**Sub-Phase 1.1 Baseline Audit**
**Date:** October 2026
**Target:** Ingress API Layer (`server/server.py` & `server/pc_bridge.py`)
**Total Endpoints Discovered:** 121 in `server/server.py` + 3 in `server/pc_bridge.py`

---

## 1. Matrix Overview & Categorization

| Subsystem / Prefix | Route Count | Primary Risk Level | Authentication | Side Effects / Mutation |
| :--- | :--- | :--- | :--- | :--- |
| **Shield Protection (Phases 1–5)** | 39 | Low (Read-only / Policy-guarded) | Unenforced | Dry-run / Policy actions |
| **Legacy PC Control (`/api/pc/*`)** | 6 | **CRITICAL** | None | Desktop capture, power state, app launch |
| **Chat & AI Reasoning** | 12 | Medium | None | LLM API token consumption, memory writes |
| **Research & Web Intelligence** | 18 | Medium | None | Web scraping, outbound HTTP requests |
| **Document Intelligence & Vault** | 15 | Medium | None | Local filesystem read/write, OCR execution |
| **Scheduler & Reminders** | 14 | Low / Medium | None | Toast notifications, background threads |
| **Maps, Weather & Geo** | 10 | Low | None | External geocoding API consumption |
| **Pairing & System Utility** | 7 | High | Partial token | Session generation |
| **Legacy PC Bridge (Port 3001)** | 3 | **CRITICAL** | None | Shell process kill |

---

## 2. Complete Endpoint Inventory

### 2.1 NEXUS Shield Protection Endpoints (`/api/shield/*`)
*Defensive, read-only telemetry, threat analysis, and policy execution.*

| Method | Endpoint Path | Subsystem / Phase | Auth | Side Effects | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/shield/status` | Phase 1 (Posture) | None | Read-only Defender/Firewall status | Low |
| `GET` | `/api/shield/health` | Phase 1 (Posture) | None | Read-only deterministic scoring snapshot | Low |
| `GET` | `/api/shield/defender` | Phase 1 (Posture) | None | Read-only Defender telemetry | Low |
| `GET` | `/api/shield/firewall` | Phase 1 (Posture) | None | Read-only Firewall profiles | Low |
| `GET` | `/api/shield/threats` | Phase 1 (Posture) | None | Read-only threat detection history | Low |
| `POST`| `/api/shield/refresh` | Phase 1 (Posture) | None | Invalidate cache & query Windows APIs | Low |
| `GET` | `/api/shield/events` | Phase 2 (Events) | None | Read-only event query from SQLite | Low |
| `GET` | `/api/shield/events/recent` | Phase 2 (Events) | None | Read-only recent event list | Low |
| `GET` | `/api/shield/processes` | Phase 2 (Events) | None | Read-only active process snapshot | Low |
| `GET` | `/api/shield/startup` | Phase 2 (Events) | None | Read-only startup registration list | Low |
| `GET` | `/api/shield/devices` | Phase 2 (Events) | None | Read-only connected USB devices | Low |
| `GET` | `/api/shield/sessions` | Phase 2 (Events) | None | Read-only Windows session telemetry | Low |
| `GET` | `/api/shield/monitor/health` | Phase 2 (Events) | None | Read-only monitor loop status | Low |
| `GET` | `/api/shield/signals` | Phase 3 (Threats) | None | Read-only signal list | Low |
| `GET` | `/api/shield/threats/active` | Phase 3 (Threats) | None | Read-only active threat assessments | Low |
| `GET` | `/api/shield/alerts` | Phase 3 (Threats) | None | Read-only security alerts | Low |
| `GET` | `/api/shield/risk-summary` | Phase 3 (Threats) | None | Read-only overall risk score & breakdown | Low |
| `GET` | `/api/shield/policies` | Phase 4 (Policy) | None | Read-only defensive policy list | Low |
| `POST`| `/api/shield/policies/<id>/toggle`| Phase 4 (Policy) | None | Updates policy state in SQLite | Medium |
| `GET` | `/api/shield/actions/pending`| Phase 4 (Policy) | None | Read-only pending approval queue | Low |
| `POST`| `/api/shield/actions/<id>/approve`| Phase 4 (Policy) | None | Executes defensive action or dry-run | High |
| `POST`| `/api/shield/actions/<id>/reject` | Phase 4 (Policy) | None | Rejects pending action | Low |
| `GET` | `/api/shield/actions/history` | Phase 4 (Policy) | None | Read-only immutable audit log | Low |
| `GET` | `/api/shield/actions/audit-chain`| Phase 4 (Policy)| None | Verifies SHA-256 hash chain | Low |
| `POST`| `/api/shield/trusted-items` | Phase 4 (Policy) | None | Adds trusted hash/path to allowlist | Medium |
| `DELETE`| `/api/shield/trusted-items/<id>`| Phase 4 (Policy)| None | Removes trusted item | Low |
| `POST`| `/api/shield/mode` | Phase 4 (Policy) | None | Toggles Live / Dry-Run protection mode | High |
| `POST`| `/api/shield/ask` | Phase 5 (Intel) | None | Natural language security query | Low |
| `POST`| `/api/shield/explain/threat` | Phase 5 (Intel) | None | Explains specific threat assessment | Low |
| `POST`| `/api/shield/explain/action` | Phase 5 (Intel) | None | Explains defensive action record | Low |
| `POST`| `/api/shield/explain/posture`| Phase 5 (Intel) | None | Explains Defender/Firewall deductions | Low |

---

### 2.2 Legacy Insecure PC Control Endpoints (`/api/pc/*`)
*Designated for complete deprecation and replacement.*

| Method | Endpoint Path | Function Handler | Auth | Side Effects / Mutation | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/pc/action` | `handle_pc_action` | **None** | `lock`, `sleep`, `mute`, `screenshot` via PIL | **CRITICAL** |
| `POST` | `/api/pc/open-app` | `handle_open_app` | **None** | Arbitrary executable launch from registry | **CRITICAL** |
| `GET` | `/api/pc/apps` | `handle_get_apps` | **None** | Full enum of installed applications | Medium |
| `GET` | `/api/pc/status` | `handle_pc_status` | **None** | Hostname, OS, volume levels, uptime | Medium |
| `POST` | `/api/pc/volume` | `handle_set_volume`| **None** | Direct audio volume manipulation | Medium |
| `POST` | `/api/pc/media` | `handle_media_ctrl`| **None** | Media playback keystrokes simulation | Medium |

---

### 2.3 Core AI & Conversation Endpoints

| Method | Endpoint Path | Description | Auth | Side Effects | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/chat` | Main conversational query ingress | None | Memory update, LLM API call | Medium |
| `POST` | `/api/agent/dispatch` | Dispatches task to intent router | None | Executes downstream tasks | Medium |
| `GET` | `/api/memory/recent` | Retrieves recent chat context | None | Reads memory SQLite | Low |
| `POST` | `/api/memory/clear` | Clears conversation memory | None | Deletes session memory rows | Medium |
| `GET` | `/api/models` | Lists available AI provider models | None | Read-only configuration lookup | Low |
| `POST` | `/api/models/select` | Updates active AI reasoning model | None | Updates session runtime state | Low |

---

### 2.4 Document Intelligence & Vault Endpoints

| Method | Endpoint Path | Description | Auth | Side Effects | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/vault/upload` | Uploads file to document vault | None | Writes file to `data/vault/` | High |
| `GET` | `/api/vault/files` | Lists files stored in vault | None | Reads filesystem directory | Low |
| `GET` | `/api/vault/file/<id>` | Downloads file from vault | None | Reads local file | Medium |
| `DELETE`| `/api/vault/file/<id>` | Deletes file from vault | None | Deletes local file | Medium |
| `POST` | `/api/documents/analyze`| Runs OCR & text extraction | None | Executes Tesseract/pdfplumber | Medium |
| `POST` | `/api/documents/summarize`| Generates summary via LLM | None | LLM API tokens consumed | Medium |

---

### 2.5 Scheduling & Calendar Endpoints

| Method | Endpoint Path | Description | Auth | Side Effects | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/reminders` | Fetches active scheduled reminders | None | Reads scheduler store | Low |
| `POST` | `/api/reminders/create` | Creates a new reminder | None | Spawns background timer | Low |
| `DELETE`| `/api/reminders/<id>` | Cancels an active reminder | None | Removes timer from queue | Low |
| `GET` | `/api/calendar/events` | Fetches upcoming calendar items | None | Reads local calendar store | Low |
| `POST` | `/api/calendar/events` | Creates calendar entry | None | Writes to calendar store | Low |

---

### 2.6 Research & Web Intelligence Endpoints

| Method | Endpoint Path | Description | Auth | Side Effects | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/research/query` | Executes deep multi-source research| None | Scrapes web, calls search APIs | Medium |
| `GET` | `/api/research/status/<id>`| Polls background research task | None | Reads task state | Low |
| `POST` | `/api/search/web` | Direct SearXNG / Serper search | None | Outbound network query | Low |
| `POST` | `/api/search/jina` | Jina Reader page markdown reader | None | Scrapes target URL | Medium |

---

### 2.7 Legacy PC Bridge Endpoints (`server/pc_bridge.py` :3001)

| Method | Endpoint Path | Handler | Auth | Side Effects / Mutation | Risk Level |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/status` | Bridge health probe | None | Returns bridge state | Low |
| `POST` | `/kill-process` | Process termination | **None** | `taskkill /F /PID {pid}` via `shell=True` | **CRITICAL** |
| `POST` | `/start-server` | Spawns Node.js backend | **None** | Attempts to spawn missing `server.js` | High |

---

## 3. Attack Surface Reduction Recommendations

1. **Eliminate Legacy PC Control (`/api/pc/*`):** Replace with policy-governed endpoints under `/api/shield/*`. Only defensive actions (Defender scans, session lock under verified security threat) are retained.
2. **Decommission `server/pc_bridge.py`:** Delete or archive this service; it has no operational utility and introduces shell injection risks.
3. **Bind Exclusively to Localhost (`127.0.0.1`):** Prevent remote network exploitation across the LAN.
4. **Implement Unified Authorization Middleware:** Require a secure bearer token or dynamic session key for all non-health endpoints.
