# NEXUS — PHASE 9 GATE 2
# DISPOSABLE RUNTIME ENVIRONMENT PROVISIONING REPORT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Verdict:** `PASS — DISPOSABLE RUNTIME ENVIRONMENT PROVISIONED`

---

## 1. Initial and Final Git Branch, HEAD, and Status
- **Initial / Final Branch & HEAD:** `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Git Status:** Unchanged except for the creation of this report (`?? NEXUS_PHASE9_GATE2_DISPOSABLE_RUNTIME_ENVIRONMENT_PROVISIONING_REPORT.md`).

## 2. Disposable Test-Root Path
- **Path:** `C:\Users\balaj\AppData\Local\NEXUS\phase9_gate2_runtime_test` (`%LOCALAPPDATA%\NEXUS\phase9_gate2_runtime_test`)
- **Validation:** Verified outside `PROJECT_ROOT\data` and `PROJECT_ROOT\logs`, validated via `core.config.test_isolation.resolve_test_root()` (`235.28 GB` free on `C:`).

## 3. PostgreSQL Cluster Identity, Port, Database, Role, and Binding
- **Binaries Used:** `C:\Program Files\PostgreSQL\18\bin\{initdb,pg_ctl,psql}.exe`
- **Cluster Data Directory:** `C:\Users\balaj\AppData\Local\NEXUS\phase9_gate2_runtime_test\postgres\data`
- **System Identifier:** `7716056295409174344`
- **Bind Address & Port:** `127.0.0.1:55432` (loopback-only; `listen_addresses = '127.0.0.1'`)
- **Database & Role:** `nexus_gate2_test` owned by `nexus_gate2_test_user` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`, `scram-sha-256` auth in `pg_hba.conf`)

## 4. Authentication Verification Result
- Connected via `psycopg` as `nexus_gate2_test_user` to `nexus_gate2_test` on `127.0.0.1:55432` (`IDENTITY_OK db=nexus_gate2_test user=nexus_gate2_test_user addr=127.0.0.1/32 port=55432 sysid=7716056295409174344`).
- Wrong password rejected with `psycopg.OperationalError` (`AUTH_REJECT_OK=True`). Credentials redacted.

## 5. TLS CA and Server Certificate Details
- **Root CA (`<TEST_ROOT>\tls\ca.crt`):** `CN=NEXUS Gate 2 Test Root CA`, `BasicConstraints: CA=true (pathlen=0)`, `KeyUsage: digitalSignature, keyCertSign, crlSign`, RSA-2048 SHA-256.
  - **SHA-256 Fingerprint:** `c24f2daee88579f9dad01c6240f918d318e52bdd1e51335fdbfa072e20552e9a`
  - **Validity:** `2026-12-05T05:23:04+00:00` to `2027-01-05T05:23:04+00:00`
- **Server Leaf (`<TEST_ROOT>\tls\server.crt`):** `CN=127.0.0.1`, `BasicConstraints: CA=false`, `KeyUsage: digitalSignature, keyEncipherment`, `ExtendedKeyUsage: serverAuth`, SANs: `DNS:localhost`, `IP:127.0.0.1`, `IP:::1`.
  - **SHA-256 Fingerprint:** `285ac99a16577bf476f423d26d7f709f708191142b4414b36db567fadbf834dc`
  - **Validity:** `2026-12-05T05:23:04+00:00` to `2027-01-05T05:23:04+00:00`
- **Local Verification:** Leaf signature verified against CA public key, and `core.config.tls_config.validate_server_tls_config('127.0.0.1')` + `build_client_ssl_context(ca_cert_path=...)` succeeded (`TLS_CHAIN_AND_CONFIG_OK=True`).

## 6. Environment-Variable Names and Configuration Locations
- **Configuration Record:** `C:\Users\balaj\AppData\Local\NEXUS\phase9_gate2_runtime_test\config\runtime_env.json` (and `pg_env.json`; secret values redacted here).
- **Database Vars:** `NEXUS_TEST_DATABASE_URL` (`postgresql://nexus_gate2_test_user:<REDACTED>@127.0.0.1:55432/nexus_gate2_test`), `NEXUS_TEST_DB_NAME` (`nexus_gate2_test`).
- **TLS Vars:** `NEXUS_TLS_ENABLED=1`, `NEXUS_TLS_CERT=<TEST_ROOT>\tls\server.crt`, `NEXUS_TLS_KEY=<TEST_ROOT>\tls\server.key`, `NEXUS_TLS_CA_CERT=<TEST_ROOT>\tls\ca.crt`, `NEXUS_TLS_ADVERTISED_HOST=127.0.0.1`.
- **Isolation Vars:** `NEXUS_TEST_MODE=1`, `NEXUS_TEST_DATA_DIR=<TEST_ROOT>`, plus all explicit child overrides (`NEXUS_AUTH_DIR`, `NEXUS_MEMORY_FILE`, `NEXUS_SHIELD_DIR`, `NEXUS_CONVERSATIONS_FILE`, `NEXUS_VAULT_DIR`, `NEXUS_CALENDAR_FILE`, `NEXUS_LOCATION_FILE`, `NEXUS_SCHEDULE_DB`, `NEXUS_SCHEDULER_LOCK_FILE`, `NEXUS_TASKS_FILE`, `NEXUS_PID_FILE`, `NEXUS_DIAGNOSTICS_DIR`, `NEXUS_LOG_DIR`, `NEXUS_TELEMETRY_LOG_FILE`, `NEXUS_GENERATED_IMAGES_DIR`, `NEXUS_TRUSTED_DEVICES_FILE`).

## 7. File Permissions and Isolation Checks
- `icacls` inheritance removed and access restricted exclusively to current Windows user (`balaj:(OI)(CI)F` on `<TEST_ROOT>` and `<TEST_ROOT>\tls`; `balaj:F` on `pg_env.json` and `runtime_env.json`).
- Zero secrets or generated artifacts placed in the repository.

## 8. PostgreSQL Startup / Shutdown Verification
- Verified `pg_ctl start`, active loopback listener (`127.0.0.1:55432`), `pg_ctl stop`, `pg_ctl start`, and clean `pg_ctl stop` (`PG_RESTART_AND_STOP_OK=True`).

## 9. Missing Prerequisites or Failed Checks
- None (all provisioning and local verification checks succeeded).

## 10. Existing PostgreSQL Untouched Confirmation
- Confirmed existing PostgreSQL on `0.0.0.0:5432` (PID `7672`) remained running and untouched.

## 11. API and Bridge Non-Startup Confirmation
- Port `3000` remains free; neither the NEXUS API nor Bridge (`server/pc_bridge.py`, `server/scheduler.py`) was started.

## 12. Non-Mutation Confirmation
- No `.env`, canonical datastore, production log, source, test, dependency, or Git mutation occurred.
