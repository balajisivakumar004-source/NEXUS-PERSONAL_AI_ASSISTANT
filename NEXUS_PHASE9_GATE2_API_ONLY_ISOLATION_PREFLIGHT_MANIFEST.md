# NEXUS — PHASE 9 GATE 2
# API-ONLY ISOLATION PREFLIGHT MANIFEST

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Manifest Verdict:** `API STARTUP ISOLATION PROVEN — READY FOR SEPARATE RUNTIME AUTHORIZATION`
*(Eligible for separate owner authorization for API-only runtime verification only. Does NOT authorize startup, Bridge execution, or Gate 2 closure.)*

---

## 1. Purpose and Bridge Exclusion
This manifest records the static read-only startup/import-chain isolation audit of `server/server.py` and the NEXUS API components using synthetic paths (`<TEST_ROOT>` = disposable `NEXUS_TEST_DATA_DIR`).

**Bridge Exclusion:** `server/pc_bridge.py` and `server/scheduler.py` are **strictly excluded** from startup and were not imported or executed. Their hardcoded `data/` and `TEMP` storage/logging paths remain unresolved blockers until separately remediated and verified.

---

## 2. Mandatory Environment Contract (Synthetic)
All eight variables below must be established **before** any Python process imports or initializes API modules:
- `NEXUS_TEST_MODE=1`
- `NEXUS_TEST_DATA_DIR=<TEST_ROOT>` (absolute, no `..`, no UNC, no symlink/junction/reparse point, outside `PROJECT_ROOT/data` and `PROJECT_ROOT/logs`)
- `NEXUS_AUTH_DIR=<TEST_ROOT>/auth`
- `NEXUS_MEMORY_FILE=<TEST_ROOT>/nexus_memory.json`
- `NEXUS_SHIELD_DIR=<TEST_ROOT>/shield`
- `NEXUS_CONVERSATIONS_FILE=<TEST_ROOT>/conversations.json`
- `NEXUS_TEST_DATABASE_URL` or `NEXUS_TEST_DB_NAME` (disposable PostgreSQL database; never `nexus_db` or `DATABASE_NAME`)
- `NEXUS_ALLOW_LIVE_PROVIDERS` **unset** or `!= "1"`

*(Note: Setting `NEXUS_TEST_DATA_DIR` alone does not redirect consumers whose explicit override env var is set outside `<TEST_ROOT>`; `resolve_test_contained_path()` fails closed if any explicit override escapes `<TEST_ROOT>`.)*

---

## 3. API Startup / Import-Chain Isolation Matrix

| Consumer / Component | Source File & Function/Class | Env Var / Override | Resolved Synthetic Test Path | Source-Proven Containment? | Reparse Checks? | Import-Time & Startup Side Effects | Safe in Test Mode? | Unresolved Fallback / Uncertainty |
|---|---|---|---|---|---|---|---|---|
| **Server `.env` Loader** | `server/server.py:524-567` (`_load_dotenv_if_allowed`) | `NEXUS_TEST_MODE`, `ENV_PATH` (`../.env`) | Skipped before `os.path.exists` / `open` when `== "1"` | **Yes** (guarded) | N/A | Checks `NEXUS_TEST_MODE == "1"` before any `.env` filesystem call | **Yes** | None (normal mode preserved when `!= "1"`) |
| **Server BG Device Thread** | `server/server.py:770-774` (updated line range) | `NEXUS_TEST_MODE` | Skipped when `== "1"` | N/A | N/A | Guarded (`if NEXUS_TEST_MODE != "1"`) | **Yes** | None |
| **PID & Server Lock** | `core/utils/startup_validator.py` (`acquire_pid_file`, `execute_preflight_checks`) | `NEXUS_PID_FILE` / `explicit_path` | `<TEST_ROOT>/nexus_server.pid`, `.lock`, `.tmp.<pid>` | **Yes** | **Yes** | Runs at `server.py:1607`; retains OS lock for server lifetime | **Yes** | POSIX `flock` & `os.symlink` untested on this host |
| **Session & Credential Stores & Auth Audit** | `core/auth/{session_manager,credential_store,auth_audit}.py` | `NEXUS_AUTH_DIR` | `<TEST_ROOT>/auth/{sessions.db,user_credentials.json,bootstrap_token,auth_audit.log}` | **Yes** | **Yes** | Singletons constructed on `core.auth` import (`server.py:252`) | **Yes** | None |
| **Companion Tokens** | `core/auth/companion_token.py` (`get_trusted_devices_file`) | `NEXUS_TRUSTED_DEVICES_FILE` / `explicit_path` | `<TEST_ROOT>/trusted_phones.json` (+ `.lock`, `.tmp`) | **Yes** | **Yes** | Request-time / `sync_bp` | **Yes** | None |
| **Memory Storage** | `core/memory/memory_manager.py` (`MemoryManager`) | `NEXUS_MEMORY_FILE` | `<TEST_ROOT>/nexus_memory.json` (+ `.lock`, `.tmp`) | **Yes** | **Yes** | Constructed when imported by chat/memory callers | **Yes** | None |
| **Shield & Threat Stores** | `core/system_protection/{action_store,event_store,threat_store,trusted_devices}.py` | `NEXUS_SHIELD_DIR` / `NEXUS_SHIELD_*_DB` | `<TEST_ROOT>/shield/{shield_actions,shield_events,shield_threats,nexus_shield}.db` | **Yes** | **Yes** | `shield_monitor_service.start()` (`server.py:1555`) & `threat_monitoring_service.start()` (`L1569`) | **Yes** | Background monitor threads start at `server.py:1555, 1569`; runtime thread behavior unverified |
| **Conversations & Sync** | `server/sync_manager.py` (`get_conversations_file`) | `NEXUS_CONVERSATIONS_FILE` | `<TEST_ROOT>/conversations.json` (+ `.lock`, `.tmp`) | **Yes** | **Yes** | Imported at `server.py:149`; writes at request time | **Yes** | None |
| **Vault Storage** | `core/vault_service.py` (`VaultService`) | `NEXUS_VAULT_DIR` | `<TEST_ROOT>/vault_root/{vault,vault.db}` | **Yes** | **Yes** (init & point-of-use) | Lazy request-time import via `vault_bp` | **Yes** | None |
| **Diagnostics & Baselines** | `core/diagnostics/{ai_qa_agent,baseline_manager}.py` | `NEXUS_DIAGNOSTICS_DIR` | `<TEST_ROOT>/diagnostics/{health_history,diagnostic_baseline,incidents_history}.json` | **Yes** | **Yes** | Lazy request-time import via `diagnostics_bp` | **Yes** | None |
| **Core & Telemetry Loggers** | `core/logger/logger.py:21-68, 167` (`Logger`), `logger/telemetry_logger.py:9-51, 78` (`TelemetryLogger`) | `NEXUS_LOG_DIR`, `NEXUS_TELEMETRY_LOG_FILE` | `<TEST_ROOT>/logs/{ultron_brain.log,nexus_structured.jsonl,task_execution.log}` | **Yes** (lazy + immutable) | **Yes** | Zero import-time `os.makedirs`; freezes `_frozen = True` on first init/write; fails closed (`RuntimeError`) on post-init env mutation | **Yes** | Runtime verification checks (Section 4 of Live Spec) pending separate authorization |
| **Scheduler DB & Lock** | `core/schedule/{db.py,scheduler.py}` | `NEXUS_SCHEDULE_DB`, `NEXUS_SCHEDULER_LOCK_FILE` | `<TEST_ROOT>/schedule.db`, `<TEST_ROOT>/scheduler.lock` | **Yes** | **Yes** | Importing `core.schedule` starts `SchedulerEngine` (`__init__.py:23`) | **Yes** | Background tick thread starts on `core.schedule` package import |
| **Task, Calendar, Location, Image Services** | `core/{task_service,calendar_service,location_service,image_service}.py` | `NEXUS_TASKS_FILE`, `NEXUS_CALENDAR_FILE`, `NEXUS_LOCATION_FILE`, `NEXUS_GENERATED_IMAGES_DIR` | `<TEST_ROOT>/{tasks.json,calendar.json,location.json,generated_images}` | **Yes** | **Yes** | Lazy request-time import via blueprints | **Yes** | None |
| **PostgreSQL** | `server/database.py` (`get_db_connection`) | `NEXUS_TEST_DATABASE_URL` / `NEXUS_TEST_DB_NAME` | Disposable external PostgreSQL DB | **Yes** (DB target check) | N/A | Request-time DB queries; rejects `NEXUS_ALLOW_PROD_DB=1` & prod DB names | **Yes** | External DB must be provisioned before runtime |
| **Brain Config `.env` Writer** | `server/blueprints/system.py:163-174` (`update_brain_config`) | `NEXUS_TEST_MODE` | Rejected `HTTP 403` before `ENV_PATH` / `os.environ` | **Yes** | N/A | Request-time `POST /api/brain/config` | **Yes** (blocked) | Endpoint remains **prohibited** during live runtime tests |
| **Providers & BrainManager** | `core/providers/{base,manager,*_provider}.py`, `ai/brain_manager.py` | `NEXUS_ALLOW_LIVE_PROVIDERS` (must be unset/`!=1`) | Outbound HTTP & `.env` reads blocked (`RuntimeError`) | **Yes** | N/A | `provider_manager` / `brain_manager` fail closed if `NEXUS_ALLOW_LIVE_PROVIDERS=1` | **Yes** | None |

---

## 4. Post-Remediation History, Qualifications & Verdict Justification
**Verdict:** **`API STARTUP ISOLATION PROVEN — READY FOR SEPARATE RUNTIME AUTHORIZATION`**

- **Resolved Blockers (vs. Initial Preflight):**
  1. `server/server.py:544-567` (`_load_dotenv_if_allowed`) now blocks `.env` access before `os.path.exists`/`open` when `NEXUS_TEST_MODE=1`.
  2. `core/logger/logger.py` and `logger/telemetry_logger.py` now enforce an immutable `_frozen = True` isolation boundary under `threading.Lock()` and fail closed (`RuntimeError`) on post-init mutation of `NEXUS_TEST_MODE`, `NEXUS_TEST_DATA_DIR`, `NEXUS_LOG_DIR`, or `NEXUS_TELEMETRY_LOG_FILE`.
- **Logger Test-Singleton Qualification:** In `tests/test_phase9_gate2_isolation.py`, `TestConsumerContainment` freezes the module-level `core_logger`/`telemetry_logger` singletons to its disposable `tmp_root` for that test process (`TestLoggerLazyInit` uses fresh instances). This does not mask production paths and does not block isolated API-only runtime verification (which runs in its own fresh process).
- **Preserved Limitations, Exclusions & Owner Decisions:**
  - **Bridge Exclusion:** `server/pc_bridge.py` and `server/scheduler.py` remain strictly excluded, unisolated, and prohibited from startup.
  - **Platform Coverage:** `test_symlink_rejected` (`WinError 1314`) and `test_posix_flock_contention` (`os.name == "nt"`) remain platform-skipped on unprivileged Windows.
  - **Audit-Traceability Qualification:** Pre-remediation worktree diffs for `duckduckgo_provider.py` and `searxng_provider.py` cannot be reconstructed without a captured pre-remediation baseline.
  - **Inherited Gate 1 Limitations & Gate 2 Decisions:** `test_11` (`WinError 10013`), `ALLOWED_ORIGINS` (`OD-3`), Cheroot/Tier 5 (`OD-5`), Decision A (approved), Decision B (**PENDING**), and Decision C (**PENDING**) remain preserved.
