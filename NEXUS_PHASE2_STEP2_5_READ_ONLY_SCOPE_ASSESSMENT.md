# NEXUS — ORIGINAL ROADMAP PHASE 2: STEP 2.5
# FLASK BLUEPRINT MIGRATION — REMAINING ROUTES
## READ-ONLY SCOPE & IMPACT ASSESSMENT
### STRICT BASELINE COMPARISON | ZERO REPOSITORY MUTATIONS

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**Authoritative Baseline HEAD:** `3dc170d0f522e4af6116ad860e25968254f1eaf5`  
**Assessment Timestamp:** 2026-11-22T18:42:00+05:30  
**Assessment Mode:** Strictly Read-Only (Zero Code Modifications, Zero Database Writes, Zero Test Executions)  

---

## 1. AUTHORIZATION BOUNDARY & MANDATE

This assessment establishes the exact scope, architectural dependencies, security invariants, and execution plan for **Original Roadmap Phase 2, Step 2.5: Incremental Flask Blueprint Migration — Stage 2 (Remaining Routes)**.

In strict compliance with the audit authorization:
- Zero repository files were created, edited, renamed, or deleted.
- Zero Blueprint modules were implemented.
- `server/server.py` was inspected in memory without write operations.
- Zero production datastores were accessed in write mode.
- Zero application tests were executed.
- Git working tree and staging area remain completely undisturbed.

---

## 2. AUTHORITATIVE ROADMAP SCOPE

The original architecture roadmap document, `NEXUS_PHASE2_ARCHITECTURE_BASELINE_AUDIT.md`, defines Step 2.5 as follows:

```mermaid
flowchart TD
    Step1["Step 2.1: Extract Shared Research Primitives (Citations & Domains)"] --> Step2["Step 2.2: Consolidate Search Provider Clients (Serper, Exa, Jina)"]
    Step2 --> Step3["Step 2.3: Decouple Circular Import Chains (Location, UltronCore)"]
    Step3 --> Step4["Step 2.4: Introduce Flask Blueprints in server/ (Shield & Auth first)"]
    Step4 --> Step5["Step 2.5: Extract Chat & System Routes from server.py"]
    Step5 --> Step6["Step 2.6: Refactor Monolithic Handlers (process_chat controller)"]
```

### 2.1 Original Step 2.5 Definition
- **Roadmap Title:** `Step 2.5: Extract Chat & System Routes from server.py` / `Step 2.5 — Incremental Flask Blueprint Migration (Stage 2)`
- **Explicit Scope:**
  > *"Extract location, multimodal, research, and system endpoints into dedicated Blueprints. Leave server.py as a lightweight app factory (`create_app()`) under 300 lines."*
- **Explicit Exclusion & Subsequent Step Boundary:**
  - **Step 2.6 Scope:** *"Decompose `process_chat()` (726 lines) into dedicated service controllers (`ChatOrchestratorService`)."*
  - The business logic refactoring of the monolithic chat handler is explicitly deferred to **Step 2.6**. Step 2.5 is restricted to structural Flask Blueprint extraction and route dispatch preservation.
- **Dependencies & Prerequisites:**
  - Step 2.1 (Shared Research Primitives): Complete & accepted.
  - Step 2.2 (Search Provider Client Consolidation): Complete & accepted.
  - Step 2.3 (Circular Import Decoupling): Complete & accepted (dependency injection for `location_service`, `MapsPlacesService`, and `UltronCore`).
  - Step 2.4 (Flask Blueprints Stage 1 — Shield & Auth): Complete, recovered, and accepted.

---

## 3. CURRENT WORKSPACE BASELINE

### 3.1 Git Working Tree
- **Current Branch:** `rc1-readiness-assessment`
- **Current Commit HEAD:** `3dc170d0f522e4af6116ad860e25968254f1eaf5`
- **Staged Changes:** `0` (clean index).
- **Tracked Unstaged Files:** 20 files (fully reconciled across Steps 2.1–2.4 and Phase 1 hardening).
- **Untracked Files:** Step 2.4 Blueprint files (`server/blueprints/*`), test fixtures (`pre_step2_4_route_map.json`), test suites, and audit reports.

### 3.2 Server Metrics
- **Current Line Count of `server/server.py`:** **7,776 lines** (down from ~9,000 lines prior to Step 2.4).
- **Total Application Routes:** **177 routes**
- **Routes Extracted in Step 2.4:**
  - Auth Blueprint (`/api/auth`): 5 routes
  - Shield Blueprint (`/api/shield`): 46 route rules across 45 handlers
- **Remaining Routes in `server/server.py`:** **126 route rules across 109 handler functions**.

---

## 4. COMPLETE REMAINING ROUTE INVENTORY (126 ROUTES)

Analysis of the Flask application URL map and AST of `server/server.py` identifies 126 remaining routes, grouped by functional domain:

### 4.1 Group 1: Core System & Static Hosting (7 routes) — *Retain in `server.py`*
| URL Rule | Methods | Handler Function | Source Lines | Auth / Public | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/` | GET | `index` | L861–L863 | Public | Renders `ultron_hud.html` |
| `/login` | GET | `login_page` | L865–L867 | Public | Renders login page |
| `/<path:filename>` | GET | `serve_static` | L869–L917 | Public | Static file server with path validation |
| `/NEXUS_project/<path:filename>` | GET | `<lambda>` | L918–L918 | Public | Static path fallback |
| `/health` | GET | `get_health_root` | L2265–L2279 | Public | Root health check |
| `/api/health` | GET | `get_health` | L919–L950 | Public | JSON health check |
| `/api/status` | GET | `get_status` | L2405–L2519 | Public | High-level status snapshot |

### 4.2 Group 2: Location, Weather & Places (8 routes) — *Roadmap Candidate*
| URL Rule | Methods | Handler Function | Source Lines | Auth / Public | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/api/location/current` | GET | `get_current_location` | L1747–L1783 | Protected | Uses `location_service` |
| `/api/location/update` | POST | `update_location` | L1785–L1843 | Protected (CSRF) | Coordinates update |
| `/api/location/manual` | POST | `manual_location` | L1845–L1877 | Protected (CSRF) | Manual city/state override |
| `/api/location/clear` | POST | `clear_location` | L1879–L1905 | Protected (CSRF) | Reset location state |
| `/api/weather` | GET | `get_weather` | L1907–L1977 | Protected | Weather status |
| `/api/weather/current` | GET | `get_weather` | L1909–L1977 | Protected | Alias rule for `get_weather` |
| `/api/places/nearby` | GET, POST | `get_maps_places` | L3159–L3427 | Protected | Google / Serper Places search |
| `/api/maps/places` | GET, POST | `get_maps_places` | L3159–L3427 | Protected | Alias rule |
| `/api/nearby` | GET, POST | `get_maps_places` | L3159–L3427 | Protected | Short alias rule |

### 4.3 Group 3: Research & Intelligence (3 routes) — *Roadmap Candidate*
| URL Rule | Methods | Handler Function | Source Lines | Auth / Public | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/api/research` | POST | `api_run_research` | L2179–L2251 | Protected (CSRF) | Executes deep/quick research |
| `/api/research/run` | POST | `api_run_research` | L2179–L2251 | Protected (CSRF) | Alias route |
| `/api/tavily/updates` | GET, POST | `tavily_updates` | L2541–L2643 | Protected | Realtime search news grounding |

### 4.4 Group 4: Multimodal, Vision & Media (6 routes) — *Roadmap Candidate*
| URL Rule | Methods | Handler Function | Source Lines | Auth / Public | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/api/document/understand` | GET, POST | `process_document_understanding` | L3449–L3517 | Protected | Document vision / OCR processing |
| `/api/ocr` | GET, POST | `process_ocr` | L3531–L3615 | Protected | Standalone OCR engine |
| `/api/image/generate` | POST | `api_generate_image` | L4171–L4223 | Protected (CSRF) | Imagen / SD image generation |
| `/api/generate-image` | POST | `api_generate_image` | L4171–L4223 | Protected (CSRF) | Legacy alias |
| `/api/image/history` | GET | `api_image_history` | L4231–L4259 | Protected | Image gallery history |
| `/api/image/view/<path:filename>` | GET | `api_image_view` | L4267–L4281 | Protected | Serves generated images safely |

### 4.5 Group 5: System Diagnostics & Health (18 routes) — *Roadmap Candidate*
| URL Rule | Methods | Handler Function | Source Lines | Auth / Public | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/api/health/providers` | GET | `get_provider_health` | L2293–L2297 | Protected | Search/LLM provider health |
| `/api/diagnostics/routing` | GET | `get_routing_diagnostics` | L2311–L2315 | Protected | Router model health |
| `/api/diagnostics/system-check` | GET | `run_system_check_endpoint` | L2329–L2333 | Protected | System check |
| `/api/diagnostics/quick-check` | GET | `run_quick_check_endpoint` | L2347–L2351 | Protected | Quick status |
| `/api/diagnostics/health/full` | GET | `run_full_health_endpoint` | L2365–L2369 | Protected | Deep subsystem check |
| `/api/diagnostics/performance` | GET | `run_performance_report_endpoint`| L2383–L2387 | Protected | Latency & resource stats |
| `/api/diagnostics/realworld-qa` | GET | `run_realworld_qa_endpoint` | L7428–L7436 | Protected | QA baseline validation |
| `/api/diagnostics/full-check` | GET | `run_full_check_endpoint` | L7438–L7446 | Protected | Full system verification |
| `/api/diagnostics/baseline/create` | POST, GET | `create_baseline_endpoint` | L7448–L7460 | Protected (CSRF) | Snapshot baseline generator |
| `/api/diagnostics/baseline` | GET | `get_baseline_endpoint` | L7462–L7476 | Protected | Baseline retrieval |
| `/api/diagnostics/regression/compare`| GET | `compare_regression_endpoint` | L7478–L7486 | Protected | Regression analysis |
| `/api/diagnostics/regression/quick` | GET | `quick_regression_endpoint` | L7488–L7496 | Protected | Fast regression run |
| `/api/diagnostics/regression/full` | GET | `full_regression_endpoint` | L7498–L7506 | Protected | Comprehensive test pass |
| `/api/diagnostics/regression` | GET | `regression_endpoint` | L7508–L7516 | Protected | Regression history |
| `/api/diagnostics/release-gate` | GET | `release_gate_endpoint` | L7518–L7526 | Protected | RC-1 release gate check |
| `/api/diagnostics/continuous-monitor`| GET | `continuous_monitor_endpoint` | L7528–L7536 | Protected | Background monitor stats |
| `/api/diagnostics/incidents` | GET | `get_incidents_endpoint` | L7548–L7556 | Protected | Incident log query |
| `/api/diagnostics/history` | GET | `get_history_endpoint` | L7558–L7566 | Protected | System check history |
| `/api/diagnostics/explain-failure`| GET | `explain_failure_endpoint` | L7568–L7588 | Protected | Failure analysis |

### 4.6 Group 6: Tasks, Reminders & Calendar (13 routes)
- **Tasks (5 routes):** `/api/tasks` (GET, POST), `/api/tasks/<task_id>` (PUT, DELETE), `/api/tasks/<task_id>/toggle` (L1419–L1545).
- **Calendar & Reminders (8 routes):** `/api/calendar`, `/api/calendar/events` (GET, POST), `/api/calendar/events/<event_id>` (PUT, DELETE), `/api/calendar/reminders/pending`, `/api/calendar/reminders/ack`, `/api/calendar/reminders/check` (L1549–L1745).

### 4.7 Group 7: Unified Scheduler (17 routes)
- **Scheduler API (6 routes):** `/api/scheduler/list`, `/api/scheduler/create`, `/api/scheduler/cancel`, `/api/scheduler/edit`, `/api/scheduler/notified`, `/api/scheduler/sync` (L6822–L6880).
- **Schedule Items & Agenda (11 routes):** `/api/schedule/items` (GET, POST), `/api/schedule/health`, `/api/schedule/items/<item_id>` (GET, PUT, DELETE), `/api/schedule/agenda`, `/api/schedule/parse`, `/api/schedule/snooze`, `/api/schedule/notifications/pending`, `/api/schedule/notifications/ack` (L6890–L7300).

### 4.8 Group 8: Vault & Document Intelligence (15 routes)
- **Documents (4 routes):** `/api/documents/upload`, `/api/documents/query`, `/api/documents/summarize`, `/api/documents/clear` (L3631–L3793).
- **Vault Files (11 routes):** `/api/vault/files`, `/api/files`, `/api/vault/stats`, `/api/vault/upload`, `/api/upload`, `/api/vault/files/<file_id>`, `/api/vault/files/<file_id>/content`, `/api/vault/view/<file_id>`, `/api/vault/download/<file_id>`, `/api/vault/files/<file_id>` (PUT/DELETE), `/api/vault/files/<file_id>/summarize` (L3811–L4153).

### 4.9 Group 9: Phone & PC Device Integration (11 routes)
- **Phone (5 routes):** `/api/phone/status`, `/api/phone/apps`, `/api/phone/action`, `/api/phone/open-app`, `/api/phone/refresh` (L1021–L1240).
- **PC Control (6 routes):** `/api/pc/status`, `/api/pc/telemetry`, `/api/pc/apps`, `/api/pc/processes`, `/api/pc/action`, `/api/pc/open-app` (L1245–L1415).

### 4.10 Group 10: News & Feeds (4 routes)
- `/api/news`, `/api/news/latest`, `/api/news/refresh`, `/api/news/categories` (L1979–L2125).

### 4.11 Group 11: Brain & Model Configuration (2 routes)
- `/api/brain/config` (GET & POST) (L2665–L3121).

### 4.12 Group 12: Sync & Multi-Client Protocol (11 routes)
- `/api/sync/ping`, `/api/sync/verify-token`, `/api/sync/history`, `/api/chat/history`, `/api/sync/conversations`, `/api/sync/conversation` (DELETE), `/api/sync/message`, `/api/sync/new-session`, `/api/chat/new`, `/api/chat/clear`, `/api/chat/new-session` (L5594–L6634).

### 4.13 Group 13: Core Conversational Chat (3 routes) — *Subject to Step 2.6 Boundary*
- `/api/chat/cancel` (L4518–L4547)
- `/api/database/chat-history` (L5296–L5572)
- `/api/chat` + `/api/ultron` $\rightarrow$ `process_chat` (L4582–L5274, 693 lines)

---

## 5. DEPENDENCY AND ARCHITECTURAL IMPACT

### 5.1 Singleton & Global Dependencies
The remaining route handlers depend on services established or refactored in earlier steps:
1. **UltronCore Engine Instance:** Access to the global engine must use `get_ultron_core_engine()` and `set_ultron_core_engine()`, established in Step 2.3.
2. **Location Services:** `location_service` and `MapsPlacesService` singletons.
3. **Research Engine:** `research_engine` and `provider_manager`.
4. **Data Stores:** Direct JSON persistence files (`data/conversations.json`, `data/nexus_memory.json`, `data/tasks.json`, `data/calendar_events.json`).

### 5.2 Circular Import Risks
To prevent circular import regressions:
- Blueprints in `server/blueprints/` must **never import `server.server` or `app`**.
- Cross-blueprint references must be avoided; shared utilities should be resolved from `core/` or `services/`.
- Dual-import fallback patterns (`try: from server.blueprints... except: from blueprints...`) must be maintained.

### 5.3 Endpoint Namespacing & URL Resolution
- Audit confirms **zero occurrences of `url_for()`** in backend and frontend source files.
- All client communications (frontend HUD, Playwright tests, sync manager) rely on explicit URL paths (`/api/chat`, `/api/location/current`), guaranteeing that namespacing endpoints under blueprints introduces zero client breakage.

---

## 6. ROUTE CONTRACT & SECURITY PRESERVATION REQUIREMENTS

A future Step 2.5 implementation must strictly maintain:
1. **URL Rules & Multi-Methods:** Exact rule strings, HTTP methods, dynamic converters, and aliases (e.g. `/api/nearby` $\rightarrow$ `/api/places/nearby`).
2. **Application Middleware:** `enforce_security_and_auth` must remain registered at application level (`@app.before_request`), continuing to enforce:
   - DNS rebinding validation
   - Payload length limits
   - Session authentication
   - CSRF validation for state-modifying requests (`POST`, `PUT`, `PATCH`, `DELETE`)
   - Role-based authorization
3. **Public Route Invariance:** Only the 8 explicit public routes may bypass authentication.
4. **Compatibility Exports:** Any extracted handler functions must remain importable from `server.server` to preserve external script compatibility.

---

## 7. TEST AND DATASTORE SAFETY ASSESSMENT

### 7.1 Test-Isolation Risks Identified
Forensic findings from Step 2.4 proved that test files running `app.test_client()` without mocking singletons (`session_manager`, `shield_monitor_service`) can inadvertently write to production SQLite databases (`data/auth/sessions.db`, `data/nexus_shield.db`).
- **Safety Directive:** Any test suite constructed or executed for Step 2.5 must run inside an isolated temporary directory harness (`NEXUS_TEST_MODE=true`, `NEXUS_SHIELD_DIR=<tempdir>`).
- **No Production Access:** Tests must never touch production databases or credentials.

### 7.2 Production Datastore Invariance Verification
Read-only hash verification confirms all 5 production datastores are 100% invariant:

| Datastore File | Expected Post-Recovery Hash | Live Verified Hash | Status |
| :--- | :--- | :--- | :--- |
| `data/auth/sessions.db` | `e2cb360a2737ee05f9cda7efff69c2187e83ba787e402814f52be9d8aa1e95b0` | `e2cb360a2737ee05f9cda7efff69c2187e83ba787e402814f52be9d8aa1e95b0` | **MATCH** |
| `data/nexus_shield.db` | `ecd3b3e90be05e5a2dcd8383a6c9de1b933d9e965b79e0ee3018cccb63358c7e` | `ecd3b3e90be05e5a2dcd8383a6c9de1b933d9e965b79e0ee3018cccb63358c7e` | **MATCH** |
| `data/auth/user_credentials.json` | `9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047` | `9ce5881e33ff39437eceb20e64c6e81197e6bf94ec644585e470b74b758dc047` | **MATCH** |
| `data/nexus_memory.json` | `d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a` | `d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a` | **MATCH** |
| `data/conversations.json` | `13637e3d748765371aa4915546b4ed87601970d1b51031a1b87e39d114a7c3c0` | `13637e3d748765371aa4915546b4ed87601970d1b51031a1b87e39d114a7c3c0` | **MATCH** |

---

## 8. PROPOSED STEP 2.5 EXTRACTION PLAN & OWNER OPTIONS

Based on the 126 remaining routes and roadmap constraints, two execution options are presented for owner decision:

### Option A: Phased Roadmap-Aligned Extraction (Stage 2A) — **Recommended**
Focus Step 2.5 strictly on the four domains explicitly named in the roadmap audit:
1. `server/blueprints/location.py`: 8 routes (`/api/location/*`, `/api/places/*`, `/api/weather/*`, `/api/nearby`). Complexity: **Medium**.
2. `server/blueprints/research.py`: 3 routes (`/api/research/*`, `/api/tavily/updates`). Complexity: **Low**.
3. `server/blueprints/multimodal.py`: 6 routes (`/api/document/understand`, `/api/ocr`, `/api/image/*`). Complexity: **Medium**.
4. `server/blueprints/system.py`: 21 routes (`/api/health/*`, `/api/status`, `/api/diagnostics/*`). Complexity: **Medium**.
- **Total Routes Extracted in Stage 2A:** **38 routes** (~2,500 lines migrated from `server.py`).
- **Advantages:** Controlled scope, low risk of regression, directly validates the four roadmap domains without destabilizing chat/sync.
- Subsequent sub-stages (2.5B for Tasks/Vault/Devices/Sync) can complete the remaining migrations before Step 2.6.

### Option B: Comprehensive Remaining Route Migration
Extract all 126 remaining routes in a single pass across 9 modular blueprints:
1. `location.py` (8 routes)
2. `research.py` (3 routes)
3. `multimodal.py` (6 routes)
4. `system.py` (21 routes)
5. `tasks_calendar.py` (13 routes)
6. `scheduler.py` (17 routes)
7. `vault.py` (15 routes)
8. `devices.py` (11 routes: 5 phone + 6 PC)
9. `sync.py` (11 routes)
- Leave in `server.py`: Static routes (`/`, `/login`, `/<path:filename>`), `process_chat()` (awaiting Step 2.6), and middleware.
- **Advantages:** Completely fulfills the roadmap goal of reducing `server.py` to an app factory in one step.
- **Risks:** High complexity, massive change footprint across 126 endpoints, extensive backward-compatible export overhead.

### 8.1 Key Owner Decisions Required
1. **Extraction Scope:** Authorize **Option A** (phased 38-route extraction of roadmap domains) vs. **Option B** (all 126 remaining routes in one pass).
2. **Chat Endpoint Placement:** Confirm that `/api/chat` and `/api/ultron` (`process_chat`, 693 lines) remain in `server.py` until Step 2.6, where business logic decomposition is authorized.
3. **Blueprint URL Prefix Strategy:** For multi-root blueprints (e.g. Location which serves `/api/location`, `/api/places`, `/api/weather`, `/api/nearby`), standardizing on `url_prefix="/api"` with specific sub-paths on decorators (`/location/...`, `/places/...`, `/nearby`).

---

## 9. EXACT FILES LIKELY AFFECTED BY STEP 2.5

### For Option A (Recommended):
- **New Files:**
  - `server/blueprints/location.py`
  - `server/blueprints/research.py`
  - `server/blueprints/multimodal.py`
  - `server/blueprints/system.py`
  - `tests/fixtures/pre_step2_5_route_map.json`
  - `tests/test_flask_blueprint_stage2.py`
- **Modified Files:**
  - `server/blueprints/__init__.py` (exporting new blueprints)
  - `server/server.py` (registering blueprints, removing extracted routes, adding compatibility exports)

---

## 10. FINAL VERDICT

`STEP 2.5 CONDITIONALLY READY — OWNER DECISIONS REQUIRED`
