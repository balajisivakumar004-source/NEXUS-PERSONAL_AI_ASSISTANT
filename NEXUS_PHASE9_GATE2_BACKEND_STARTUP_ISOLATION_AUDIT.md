# NEXUS — PHASE 9 GATE 2
# READ-ONLY BACKEND STARTUP ISOLATION AUDIT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Audit Scope:** Strictly read-only static source audit of `server/server.py` and its startup-reachable modules  
**Bridge Status:** `BRIDGE STARTUP PROHIBITED — HARDCODED PATH ISOLATION UNRESOLVED`  
**Backend Startup Decision:** `BACKEND STARTUP ISOLATION NOT PROVEN — DO NOT START`

---

## A. Baseline

- **Initial & Final Branch:** `rc1-readiness-assessment`
- **Initial & Final HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Worktree Preservation:** Read-only audit; zero canonical datastores or `.env` files were opened, read, hashed, stat-ed, or written. Only this audit report (`NEXUS_PHASE9_GATE2_BACKEND_STARTUP_ISOLATION_AUDIT.md`) was created.

---

## B. Startup Call Graph (`server/server.py`)

1. **Entry Point & Module Imports (`server/server.py:1-1500`):**
   - Configures stdout/stderr UTF-8 (`L15-27`).
   - Imports blueprints: `auth_bp` (`L485`), `sync_bp` (`L661`, `L1319`), `devices_bp` (`L837`), `tasks_bp` (`L873`), `calendar_bp` (`L899`), `location_bp` / `news_bp` / `research_bp` (`L929-944`), `diagnostics_bp` (`L1013`), `system_bp` (`L1195`), `media_bp` (`L1213`), `vault_bp` (`L1237`), `chat_bp` (`L1281`), `scheduler_bp` (`L1347`), `shield_bp` (`L1401`).
   - Instantiates module-level singletons during blueprint/core imports:
     - `auth_audit` (`core/auth/auth_audit.py:20-41`)
     - `SessionManager` (`core/auth/session_manager.py:30-54`)
     - `CredentialStore` (`core/auth/credential_store.py:26-49`)
     - `MemoryManager` (`core/memory/memory_manager.py:119-136`)
     - `VaultService` (`vault_service.py:61-80`, via `vault_bp`)
   - Background thread at `L823-826` is skipped when `NEXUS_TEST_MODE == "1"`.
2. **Startup Execution (`if __name__ == '__main__':`, `server/server.py:1602-1734`):**
   - `shield_monitor_service.start()` (`L1606-1608`) and `threat_monitoring_service.start()` (`L1620-1622`) -> initialize `action_store.py`, `event_store.py`, `threat_store.py`, `trusted_devices.py` and start background monitoring supervisors.
   - `print_free_policy_startup_summary()` (`L1634-1636`).
   - `print_sanitized_config_summary()` + `execute_preflight_checks(NEXUS_HOST, PORT)` (`L1657-1660`) -> **calls `acquire_pid_file()` (`core/utils/startup_validator.py:242`), which creates `data/` and writes `data/nexus_server.pid`**.
   - Local dev bypass check (`L1664-1683`) -> logs to `auth_audit.log_event(...)`.
   - TLS context setup (`L1685-1696`) via `core/config/tls_config.py`.
   - Listener startup (`L1711-1734`): Cheroot in `production` mode (not installed under `OD-5`), or Flask HTTPS listener on loopback `127.0.0.1`.

---

## C. Datastore Path Matrix

| Consumer | Configuration | Resolved-path logic | Fallback | Startup side effect | Isolation status |
|---|---|---|---|---|---|
| **Companion Tokens** (`core/auth/companion_token.py:51-105`) | `NEXUS_TEST_MODE=1`, `NEXUS_TEST_DATA_DIR` (or `NEXUS_AUTH_DIR`), `NEXUS_TRUSTED_DEVICES_FILE` | Resolves inside `NEXUS_TEST_DATA_DIR` / `NEXUS_AUTH_DIR`; rejects `..`, symlinks, and canonical `data/` | Fails closed (`RuntimeError`) if unset in test mode | On-demand read/write | **ISOLATED** (under `NEXUS_TEST_MODE=1` + test root) |
| **Session Store** (`core/auth/session_manager.py:40-54`) | `NEXUS_TEST_MODE=1`, `NEXUS_AUTH_DIR` | `Path(NEXUS_AUTH_DIR) / "sessions.db"` (**ignores `NEXUS_TEST_DATA_DIR`**) | Fails closed (`RuntimeError`) if `NEXUS_AUTH_DIR` unset | **Import/init:** `mkdir` + SQLite schema init | **ISOLATED** (requires `NEXUS_AUTH_DIR`) |
| **Credential Store** (`core/auth/credential_store.py:26-49`) | `NEXUS_TEST_MODE=1`, `NEXUS_AUTH_DIR` | `Path(NEXUS_AUTH_DIR) / "user_credentials.json"` & `bootstrap_token` | Fails closed (`RuntimeError`) if `NEXUS_AUTH_DIR` unset | **Import/init:** `mkdir` + writes `bootstrap_token` if unconfigured | **ISOLATED** (requires `NEXUS_AUTH_DIR`) |
| **Memory Manager** (`core/memory/memory_manager.py:121-132`) | `NEXUS_TEST_MODE=1`, `NEXUS_MEMORY_FILE` | `os.path.abspath(NEXUS_MEMORY_FILE)` (**ignores `NEXUS_TEST_DATA_DIR`**) | Fails closed (`RuntimeError`) if `NEXUS_MEMORY_FILE` unset | Initializes lock/state | **ISOLATED** (requires `NEXUS_MEMORY_FILE`) |
| **Shield Action Store** (`core/system_protection/action_store.py:50-65`) | `NEXUS_TEST_MODE=1`, `NEXUS_SHIELD_DIR` | `Path(NEXUS_SHIELD_DIR) / "shield_actions.db"` (**ignores `NEXUS_TEST_DATA_DIR`**) | Fails closed (`RuntimeError`) if `NEXUS_SHIELD_DIR` unset | **Startup:** `makedirs` + SQLite init + seeds default policies | **ISOLATED** (requires `NEXUS_SHIELD_DIR`) |
| **Shield Event Store** (`core/system_protection/event_store.py:40-60`) | `NEXUS_TEST_MODE=1`, `NEXUS_SHIELD_DIR` | `Path(NEXUS_SHIELD_DIR) / "shield_events.db"` | Fails closed (`RuntimeError`) if `NEXUS_SHIELD_DIR` unset | **Startup:** `mkdir` + SQLite init | **ISOLATED** (requires `NEXUS_SHIELD_DIR`) |
| **Shield Threat Store** (`core/system_protection/threat_store.py:42-56`) | `NEXUS_TEST_MODE=1`, `NEXUS_SHIELD_DIR` | `Path(NEXUS_SHIELD_DIR) / "shield_threats.db"` | Fails closed (`RuntimeError`) if `NEXUS_SHIELD_DIR` unset | **Startup:** `mkdir` + SQLite schema init | **ISOLATED** (requires `NEXUS_SHIELD_DIR`) |
| **Shield Trusted Devices** (`core/system_protection/trusted_devices.py:66-78`) | `NEXUS_TEST_MODE=1`, `NEXUS_SHIELD_DIR` | `Path(NEXUS_SHIELD_DIR) / "nexus_shield.db"` | Fails closed (`RuntimeError`) if `NEXUS_SHIELD_DIR` unset | **Startup:** SQLite init | **ISOLATED** (requires `NEXUS_SHIELD_DIR`) |
| **Conversations JSON** (`server/sync_manager.py:13-22`) | `NEXUS_TEST_MODE=1`, `NEXUS_CONVERSATIONS_FILE` | `os.environ.get('NEXUS_CONVERSATIONS_FILE')` (**ignores `NEXUS_TEST_DATA_DIR`**) | Fails closed (`RuntimeError`) if unset | On-demand read/write | **ISOLATED** (requires `NEXUS_CONVERSATIONS_FILE`) |
| **PostgreSQL (`db_chat.py`, `db_session.py`)** | `NEXUS_TEST_MODE=1`, `NEXUS_TEST_DATABASE_URL` or `NEXUS_TEST_DB_NAME` | Validates test DB name/DSN; rejects `NEXUS_ALLOW_PROD_DB=1` (`server/database.py:77-115`) | Fails closed (`RuntimeError`) if unset | On-demand DB queries | **CONDITIONAL** (requires live isolated test PostgreSQL DB) |
| **Vault Service** (`vault_service.py:61-72`) | `NEXUS_TEST_MODE=1`, **`NEXUS_VAULT_DIR`** | `os.path.abspath(NEXUS_VAULT_DIR) / "vault.db"` (**not in 7-var contract**) | Fails closed (`RuntimeError`) if `NEXUS_VAULT_DIR` unset | **Import/init:** SQLite init | **UNRESOLVED IN 7-VAR CONTRACT** (requires 8th env var `NEXUS_VAULT_DIR`) |

---

## D. Persistent Side-Effect Matrix

| Side Effect | Source Location & Trigger | Timing | Destination | Redirectable? | Canonical `data/` Risk |
|---|---|---|---|---|---|
| **Server PID File** | `core/utils/startup_validator.py:18, 164-190, 242` (`execute_preflight_checks` at `server.py:1660`) | **Startup** | `PROJECT_ROOT / "data" / "nexus_server.pid"` | **NO** (hardcoded `PID_FILE`; ignores `NEXUS_TEST_MODE` / `NEXUS_TEST_DATA_DIR`) | **YES — WRITES TO CANONICAL `data/nexus_server.pid`** |
| **Auth Audit Log** | `core/auth/auth_audit.py:20-41` (`server.py:1668, 1677`, `decorators.py`) | **Import & Startup** | `Path(NEXUS_AUTH_DIR) / "auth_audit.log"` | Yes (`NEXUS_AUTH_DIR`) | No (when `NEXUS_AUTH_DIR` set) |
| **Shield Background Supervisors** | `server/server.py:1606-1622` (`shield_monitor_service.start()`, `threat_monitoring_service.start()`) | **Startup** | `NEXUS_SHIELD_DIR` (`shield_*.db`, `nexus_shield.db`) | Yes (`NEXUS_SHIELD_DIR`) | No (when `NEXUS_SHIELD_DIR` set) |
| **Diagnostic History / Baselines** | `ai_qa_agent.py:28`, `baseline_manager.py:13-14` | Request-time (`diagnostics_bp`) | Hardcoded `../../data/health_history.json`, `diagnostic_baseline.json`, `incidents_history.json` | **NO** | **YES** (if diagnostic routes invoked) |
| **Bridge Trusted Devices & Log** | `server/pc_bridge.py:27-28, 43, 50` | **Import & Runtime** | Hardcoded `../data/trusted_phones.json` & `../data/pc_bridge.log` | **NO** | **YES — PROHIBITED** |

---

## E. Unresolved Risks

1. **CRITICAL — Hardcoded Startup PID Write (`core/utils/startup_validator.py:18, 164-190, 242`):** `server/server.py:1660` calls `execute_preflight_checks(NEXUS_HOST, PORT)` -> `acquire_pid_file()`, which unconditionally calls `os.makedirs` and writes `data/nexus_server.pid` inside the repository's canonical `data/` directory.
2. **HIGH — Missing 8th Env Var (`NEXUS_VAULT_DIR`) in 7-Variable Contract (`vault_service.py:61-72`):** `server.py:1237` imports `vault_bp`, which fails closed if `NEXUS_VAULT_DIR` is not set under `NEXUS_TEST_MODE=1`.
3. **HIGH — Hardcoded Diagnostic Baselines (`ai_qa_agent.py:28`, `baseline_manager.py:13-14`):** Hardcoded paths in `data/` if `diagnostics_bp` is invoked.
4. **HIGH — Non-Loopback Listener (`server/server.py:1711-1725`):** Non-loopback LAN bind requires `cheroot` (not installed under `OD-5`), restricting isolated startup to `127.0.0.1` (requiring `adb reverse` for Android).
5. **CRITICAL (Excluded) — `server/pc_bridge.py:27-28, 43, 50`:** Hardcodes `data/trusted_phones.json` and `data/pc_bridge.log`.

---

## F. Backend Startup Decision

`BACKEND STARTUP ISOLATION NOT PROVEN — DO NOT START`

**Reason:** Although `companion_token.py`, `session_manager.py`, `credential_store.py`, `auth_audit.py`, `memory_manager.py`, `action_store.py`, `event_store.py`, `threat_store.py`, `trusted_devices.py`, `sync_manager.py`, and `database.py` honor explicit test-isolation env vars and fail closed under `NEXUS_TEST_MODE=1`, `server/server.py:1660` invokes `execute_preflight_checks()` -> `acquire_pid_file()` (`core/utils/startup_validator.py:18, 164-190, 242`), which unconditionally writes to canonical `data/nexus_server.pid`, and `vault_service.py:61-72` requires `NEXUS_VAULT_DIR` outside the 7-variable contract. Therefore, startup-reachable persistent writes are **not** completely contained inside a disposable test directory.

---

## G. Bridge Status

`BRIDGE STARTUP PROHIBITED — HARDCODED PATH ISOLATION UNRESOLVED`
