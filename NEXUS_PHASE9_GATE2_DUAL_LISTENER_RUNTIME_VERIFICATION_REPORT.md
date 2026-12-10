# NEXUS — PHASE 9 GATE 2
# API + BRIDGE DUAL-LISTENER ISOLATED RUNTIME VERIFICATION REPORT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Verdict:** `PASS WITH LIMITATIONS — DUAL-LISTENER ISOLATED RUNTIME VERIFICATION`

---

## 1. Repository Baseline and Worktree Status
- **Branch / HEAD:** `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`.
- **Non-Mutation:** Zero source, test, dependency, configuration, or Git mutations occurred during this verification.

## 2. Disposable PostgreSQL Identity and Verification
- **Cluster:** `C:\Users\balaj\AppData\Local\NEXUS\phase9_gate2_runtime_test\postgres\data` (`PID 20440`, `127.0.0.1:55432`).
- **Pre-Startup SysID:** `7716056295409174344`.
- **Direct `psycopg` Identity:** `('nexus_gate2_test', 'nexus_gate2_test_user', '127.0.0.1/32', 55432, 7716056295409174344)`.
- **API `get_db_connection()` Identity:** `('nexus_gate2_test', 'nexus_gate2_test_user', 7716056295409174344)`.
- **Production PostgreSQL:** `0.0.0.0:5432` (`PID 7672`) remained running and untouched throughout.

## 3. API and Bridge Process Identities and Listeners
- **API:** `python -m server.server` (`PID 10996`), bound exclusively to `https://127.0.0.1:3000`.
- **Bridge:** `python -m server.pc_bridge` (`PID 10376`), bound exclusively to `https://127.0.0.1:3001`.
- **Logs:** `<TEST_ROOT>\api_process_stdout_dual.log`, `<TEST_ROOT>\bridge_process_stdout_dual.log`.

## 4. TLS Verification Results (Both Listeners + Proxy)
- **Certs:** CA `c24f2daee88579f9dad01c6240f918d318e52bdd1e51335fdbfa072e20552e9a`, Server `285ac99a16577bf476f423d26d7f709f708191142b4414b36db567fadbf834dc`, valid, key-matched.
- **API (`3000`) & Bridge (`3001`):**
  - `127.0.0.1` IP SAN & `localhost` DNS SAN: **PASS** (`TLSv1.3` on both `3000` and `3001`)
  - Untrusted system-root CA rejection: **PASS** (`SSLCertVerificationError` on both)
  - SAN mismatch (`wrong.nexus.local`) rejection: **PASS** (`SSLCertVerificationError` on both)
  - `< TLS 1.2` downgrade rejection (`TLSv1_1`): **PASS** (rejected on both)
  - Cleartext HTTP rejection (`http://127.0.0.1:{3000,3001}/status`): **PASS** (rejected on both)
- **Bridge-to-API Proxy:** Uses `_bridge_https_urlopen()` (`validate_https_url` + `build_https_opener()` with `NoRedirectHTTPRedirectHandler` and `NEXUS_TLS_CA_CERT`).

## 5. API and Bridge Authentication Results
- **Bridge (`3001`):**
  - `GET /bridge-status` -> `200` (**PASS**)
  - `GET /status` & `GET /api/scheduler/list` unauthenticated -> `401`; `POST /scheduler/create` unauthenticated -> `403` (**PASS**)
  - `GET /pairing-code` (test-mode bypass) -> `200`, 6-digit code generated (**PASS**; raw code absent from `pc_bridge.log`)
  - `POST /pair` bad code -> `400`; valid code -> `200` returning paired token (**PASS**)
  - `GET /status` with paired Bearer -> `200`; `POST /start` & `POST /stop` -> `410 Gone` (**PASS**)
  - Invalid `Content-Length: not_an_int` -> `400 Bad Request` (**PASS**)
- **API (`3000`) & Revocation:**
  - `POST /api/brain/config` with valid Bearer -> `403` (**PASS**)
  - `POST /api/sync/revoke-token` via Bridge proxy -> `200`; subsequent `GET /status` (`3001`) and `GET /api/sync/ping` (`3000`) -> `401` (**PASS**)

## 6. Bridge-to-API Proxy Test Evidence
- `GET https://127.0.0.1:3001/api/sync/ping` -> `200` (**PASS**)
- `POST https://127.0.0.1:3001/api/sync/message` -> `200` (**PASS**)
- `GET https://127.0.0.1:3001/api/sync/history?sessionId=dual_rt_sess` -> `200` with synced message (**PASS**)
- `GET https://127.0.0.1:3001/api/sync/history?sessionId=dual_rt_sess` with invalid Bearer -> `401` (**PASS**)
- Bridge stdout logged `[PROXY LOG] Forwarding to: https://127.0.0.1:3000/... headers: {'Authorization': '[REDACTED]', ...}` (zero token exposure).

## 7. Filesystem Isolation Evidence
- Final `<TEST_ROOT>` non-PG inventory (`49` items) confirmed all runtime artifacts inside `C:\Users\balaj\AppData\Local\NEXUS\phase9_gate2_runtime_test`:
  - `nexus_bridge.pid`, `nexus_bridge.pid.lock`, `logs/pc_bridge.log`, `reminders.json`, `trusted_phones.json`
  - `nexus_server.pid`, `nexus_server.pid.lock`, `auth/{auth_audit.log,bootstrap_token,sessions.db}`, `conversations.json(.lock)`, `shield/*.db`, `logs/{ultron_brain,task_execution}.log`, `diagnostics/*.json`, `vault_root/*`, `schedule.db`, `location.json`, `tasks.json`, `calendar.json`, `nexus_memory.json.lock`
- Zero canonical `PROJECT_ROOT/data/` or `PROJECT_ROOT/logs/` writes, zero `.env` reads, zero `TEMP/ultron_notify_*.ps1` files (`NO_TEMP_PS1=True`).

## 8. Provider-Egress Verification
- API startup validation printed `[UNCONFIGURED]` for `Gemini`, `Groq`, `NVIDIA NIM`, and `Tavily Search`.
- `POST /api/chat` returned `500` on `commit_staged_turn` (because the synthetic test user was not seeded in the PostgreSQL `users` table) after resolving an instant local reply; zero `.env` secrets or external provider calls occurred.

## 9. Background Thread, Scheduler, PID-Lock, and Shutdown Results
- **Bridge PID Lock:** `<TEST_ROOT>\nexus_bridge.pid` recorded `schema_version=1, pid=10376`. Second subprocess calling `acquire_bridge_pid_file()` failed closed (`RuntimeError: Bridge PID lock already held`).
- **Concurrent Reminders:** 4 concurrent `POST /api/scheduler/create` calls (`"in {5+i} minutes to dual test {i}"`) all returned `200` (`success=True`) and persisted 4 reminders in `<TEST_ROOT>\reminders.json`.
- **Shutdown:** Stopped Bridge (`PID 10376`) -> API (`PID 10996`) -> Disposable PostgreSQL (`PID 20440`, `pg_ctl stop -m fast`). Note: `CTRL_BREAK_EVENT` on Windows terminated Python processes with exit code `3221225786` (`STATUS_CONTROL_C_EXIT`) without invoking Python `finally:` cleanup, leaving `nexus_bridge.pid(.lock)` and `nexus_server.pid(.lock)` inside `<TEST_ROOT>`.

## 10. Exact Passed / Failed / Not-Run Summary
- **PASS:** Preflight (10/10), Disposable PG identity, API & Bridge startup/TLS (`TLSv1.3`, SANs, CA/SAN/downgrade/HTTP rejections), Bridge `/bridge-status`/`/status`/`/pairing-code`/`/pair`/`/start`/`/stop`/`400 Content-Length`, Bridge-to-API proxy (`/api/sync/*` + `401` + revoke), API `403` `/api/brain/config`, concurrent reminders (`in X minutes`), Bridge PID contention block, zero raw codes/tokens in `pc_bridge.log`, zero OS `TEMP` `.ps1`, ordered shutdown.
- **FAIL / OBSERVED DEFECTS (Pre-existing runtime behavior):**
  1. `parse_reminder_command("at 11:50 PM to dual test 0", now_ist)` in `server/scheduler.py:295` raised `TypeError: can't compare offset-naive and offset-aware datetimes` (4 concurrent threads got `RemoteDisconnected`); `"in X minutes"` path succeeded `4/4`.
  2. `POST /api/chat` returned `500` on `commit_staged_turn` due to unseeded user row in `nexus_gate2_test` DB (zero external egress).
  3. `CTRL_BREAK_EVENT` exited Python processes (`0xC000013A`) before `finally:` PID unlink.
- **SKIPPED / NOT RUN:** POSIX `fcntl.flock`, Android Keystore/BoringSSL/connectivity (`TLS-01`–`TLS-15`, `STO-01`–`STO-07`).

## 11. Remaining Platform and Android Limitations
- POSIX `fcntl.flock` verification pending a supported POSIX environment.
- Live Android-to-PC TCP/HTTPS, BoringSSL, and Keystore verification pending separate authorization.

## 12. Final Process and Port State After Cleanup
- `PID 10376` (Bridge), `PID 10996` (API), and `PID 20440` (disposable PG) exited.
- Ports `3000`, `3001`, and `55432` are free (`127.0.0.1:3001` in `TIME_WAIT` only, no `LISTENING` socket).
- Production PostgreSQL `0.0.0.0:5432` (`PID 7672`) remains running and untouched.
