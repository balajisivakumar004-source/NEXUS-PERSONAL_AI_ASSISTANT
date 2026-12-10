# SPEC-V11-DB-01 — NEXUS v1.1 SQLite Upgrade Safety, Snapshot Identity & Recovery Specification

## A. Owner Decision & Gate Status

- **Specification ID:** `SPEC-V11-DB-01`
- **Owner Decision:** `APPROVED WITH CONDITIONS`
- **Design Gate Status:** `DB-01 DESIGN GATE CLOSED`
- **Owner Approval Date:** `2026-12-08`
- **Baseline Source Reference:** Branch `rc1-readiness-assessment`, `HEAD 0dc353e82ba7e707d16649f779f5d33286e5a48f` (NEXUS Windows Desktop-Local v1.0 remains frozen)
- **Implementation Status:** **Not authorized.** Implementation requires separate explicit owner authorization.

---

## B. Scope and Database Inventory

### B.1 Five SQLite Stores Managed via `PRAGMA user_version`
A new stdlib-only migration helper (`core/config/sqlite_migrator.py`) will govern schema versioning via `PRAGMA user_version` across the following five SQLite databases (`0` = unversioned v1.0 legacy; `1` = v1.1 baseline; `2+` = future migrations):

1. **`data/auth/sessions.db`** (`core/auth/session_manager.py`, `SessionManager`)
   - **Journal Mode:** Default (`DELETE`)
   - **Tables:** `sessions` (`session_hash TEXT PRIMARY KEY`, `username TEXT NOT NULL`, `role TEXT NOT NULL`, `csrf_token TEXT NOT NULL`, `created_at REAL NOT NULL`, `last_activity REAL NOT NULL`, `expires_at REAL NOT NULL`, `revoked INTEGER NOT NULL DEFAULT 0`)
   - **Indexes / FKs / Triggers / Legacy ALTERs:** None.

2. **`data/shield_events.db`** (`core/system_protection/event_store.py`, `ShieldEventStore`)
   - **Journal Mode:** Default (`DELETE`)
   - **Tables:** `shield_events` (`id TEXT PRIMARY KEY`, `event_type TEXT NOT NULL`, `timestamp_utc TEXT NOT NULL`, `source TEXT NOT NULL`, `severity TEXT NOT NULL`, `title TEXT NOT NULL`, `description TEXT NOT NULL`, `subject TEXT`, `metadata_json TEXT NOT NULL`, `evidence_json TEXT NOT NULL`, `fingerprint TEXT UNIQUE NOT NULL`, `created_at TEXT NOT NULL`)
   - **Indexes:** `idx_shield_evt_ts(timestamp_utc DESC)`, `idx_shield_evt_type(event_type)`, `idx_shield_evt_sev(severity)`, `idx_shield_evt_fp(fingerprint)`
   - **FKs / Triggers / Legacy ALTERs:** None.

3. **`data/shield/shield_actions.db`** (`core/system_protection/action_store.py`, `ShieldActionStore`)
   - **Journal Mode:** `WAL` (`PRAGMA foreign_keys = ON;`, `PRAGMA synchronous = NORMAL;`)
   - **Tables (5):**
     - `policies` (`id TEXT PRIMARY KEY`, `name`, `enabled INTEGER DEFAULT 0`, `trigger_type`, `minimum_level`, `minimum_confidence`, `required_signals`, `allowed_action`, `approval_mode`, `cooldown_seconds INTEGER DEFAULT 300`, `max_actions_per_hour INTEGER DEFAULT 6`, `created_at_utc`, `updated_at_utc`, `metadata DEFAULT '{}'`)
     - `action_requests` (`id TEXT PRIMARY KEY`, `assessment_id`, `policy_id`, `action_type`, `target_type`, `target_id`, `requested_at_utc`, `status`, `requires_approval INTEGER DEFAULT 1`, `approved_at_utc`, `executed_at_utc`, `expires_at_utc`, `action_key TEXT UNIQUE`, `target_hash`, `target_path`, `result DEFAULT '{}'`, `evidence DEFAULT '{}'`, `error`, plus legacy `ALTER` columns `challenge_id TEXT`, `action_mode TEXT DEFAULT 'dry_run'`, `evidence_hash TEXT`)
     - `action_audit_log` (`id TEXT PRIMARY KEY`, `action_id`, `timestamp_utc`, `actor`, `action_type`, `target_fingerprint`, `policy_id`, `approval_mode`, `status`, `provider`, `duration_ms REAL DEFAULT 0.0`, `result DEFAULT '{}'`, `error`, plus legacy `ALTER` columns `previous_hash TEXT NOT NULL DEFAULT 'GENESIS'`, `entry_hash TEXT NOT NULL DEFAULT ''`)
     - `approval_challenges` (`challenge_id TEXT PRIMARY KEY`, `action_id`, `token_hash`, `action_type`, `target_id`, `policy_id`, `evidence_hash`, `session_id`, `owner_username`, `created_at_utc`, `expires_at_utc`, `consumed_at_utc`, `attempts INTEGER DEFAULT 0`, `revoked INTEGER DEFAULT 0`, `FOREIGN KEY(action_id) REFERENCES action_requests(id)`)
     - `trusted_items` (`id TEXT PRIMARY KEY`, `item_type`, `identifier`, `scope`, `label`, `created_at_utc`, `expires_at_utc`, `metadata DEFAULT '{}'`)
   - **Indexes (9):** `idx_action_status`, `idx_action_assessment`, `idx_action_key`, `idx_audit_action_id`, `idx_audit_timestamp`, `idx_trusted_ident(identifier, item_type)`, `idx_chal_action`, `idx_chal_token_hash`, `idx_chal_session`.

4. **`data/shield_threats.db`** (`core/system_protection/threat_store.py`, `ThreatStore`)
   - **Journal Mode:** `WAL` (`PRAGMA foreign_keys = ON;`, `PRAGMA synchronous = NORMAL;`)
   - **Tables (5):**
     - `threat_assessments` (15 columns, `id TEXT PRIMARY KEY`, incl. legacy `ALTER` column `evidence_semantic TEXT NOT NULL DEFAULT 'SUSPICIOUS_INDICATOR'`)
     - `security_signals` (10 columns, `id TEXT PRIMARY KEY`)
     - `assessment_signals` (`assessment_id`, `signal_id`, composite `PRIMARY KEY (assessment_id, signal_id)`, `FOREIGN KEY(assessment_id) REFERENCES threat_assessments(id) ON DELETE CASCADE`, `FOREIGN KEY(signal_id) REFERENCES security_signals(id) ON DELETE CASCADE`)
     - `security_alerts` (12 columns, `id TEXT PRIMARY KEY`, `alert_key TEXT UNIQUE NOT NULL`, incl. legacy `ALTER` column `category TEXT NOT NULL DEFAULT 'SECURITY_THREAT_ALERT'`)
     - `threat_checkpoints` (`key TEXT PRIMARY KEY`, `value TEXT NOT NULL`, `updated_at_utc TEXT NOT NULL`)
   - **Indexes (10):** `idx_threat_subject`, `idx_threat_level`, `idx_threat_status`, `idx_threat_updated`, `idx_threat_score`, `idx_sig_subject`, `idx_sig_ts`, `idx_alerts_key`, `idx_alerts_created`, `idx_alerts_ack`.

5. **`data/nexus_shield.db`** (`core/system_protection/trusted_devices.py`, `TrustedDeviceManager`)
   - **Journal Mode:** Default (`DELETE`)
   - **Tables (2):**
     - `shield_trusted_devices` (`device_id TEXT PRIMARY KEY`, `name TEXT NOT NULL`, `vendor_id TEXT`, `product_id TEXT`, `trust_level TEXT NOT NULL`, `enrolled_at TEXT NOT NULL`, `enrolled_by TEXT NOT NULL`, `label TEXT`, `notes TEXT`, `updated_at TEXT NOT NULL`)
     - `shield_device_trust_audit` (`id TEXT PRIMARY KEY`, `device_id TEXT NOT NULL`, `actor TEXT NOT NULL`, `action TEXT NOT NULL`, `previous_level TEXT`, `new_level TEXT`, `timestamp_utc TEXT NOT NULL`, `reason TEXT`)
   - **Indexes / FKs / Triggers / Legacy ALTERs:** None.

*(Source inspection confirms `0` `AUTOINCREMENT`, `0` `WITHOUT ROWID`, and `0` `INTEGER PRIMARY KEY` definitions across all five stores in v1.0.)*

### B.2 Separate Schedule Database Boundary (`data/schedule.db`)
- **`core/schedule/db.py` (`ScheduleDatabase`):** Retains its existing custom `schema_version(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)` table (`SCHEMA_VERSION = 1`), `5` application tables (`schedule_items`, `recurrence_rules`, `fired_occurrences`, `audit_log`, `sync_metadata`), `6` indexes, `3` FKs (`ON DELETE CASCADE`), and `PRAGMA foreign_keys = ON`.
- **Required Guard:** Add a fail-closed check in `ScheduleDatabase._run_migrations()` so that `max_v > SCHEMA_VERSION` aborts startup without modifying `schedule.db`.

### B.3 Out of Scope
- `server/database.py` (PostgreSQL/`psycopg`) and JSON datastores (`conversations.json`, `nexus_memory.json`).

---

## C. Versioning, Structural Recognition, and Consent Policy

1. **Empty Databases (`0` tables in `sqlite_schema`):** Follow the documented fresh-initialization path inside `BEGIN IMMEDIATE` and stamp `PRAGMA user_version = 1` (or `schema_version = 1` for `schedule.db`) only after all DDL succeeds.
2. **Automatic `v0 -> v1` Recognition & Stamping (Decision A):**
   - `PRAGMA user_version = 0` alone is **never** treated as proof of a valid legacy v1.0 database.
   - Structural validation inspects `sqlite_schema`, `PRAGMA table_info(tbl)`, `PRAGMA index_list(tbl)` + `PRAGMA index_info(idx)`, and `PRAGMA foreign_key_list(tbl)` to verify all expected tables, columns, SQLite type affinities, `NOT NULL` constraints, default expressions, single/composite primary keys, `UNIQUE` constraints, foreign keys (`ON DELETE`/`ON UPDATE`), and indexes.
   - Harmless differences permitted: `sqlite_autoindex_<table>_<n>` internal names, `sqlite_stat1`/`sqlite_stat4`, SQL whitespace/casing, and absent documented legacy `ALTER` columns prior to `v0 -> v1` completion.
   - Only documented, non-destructive additive compatibility changes (`ALTER TABLE ADD COLUMN` / `CREATE INDEX IF NOT EXISTS`) and `PRAGMA user_version = 1` stamping execute transactionally.
   - Unknown, incomplete, malformed, or partially compatible schemas **fail closed** (`MigrationError`).
3. **`v1 -> v2+` Consent Policy:**
   - **Interactive startup:** Prompt `[y/N]` before snapshot or DDL; anything other than `y`/`yes` aborts startup cleanly without touching the database.
   - **Headless / non-interactive startup** (`Run_Server_Silent.vbs`, closed/redirected `stdin`, or `NEXUS_TEST_MODE=1` unless opted in): Requires explicit `NEXUS_AUTO_MIGRATE_DB=1`. If unset, log an error and **refuse startup** (no implicit approval).
4. **Unsupported Future Versions:** If `current_version > target_version`, **fail closed** immediately regardless of `NEXUS_AUTO_MIGRATE_DB`.

---

## D. Pre-Migration Snapshot and Integrity Protocol (Decision B)

- **API & CLI (`scripts/secure_data_backup.py`):** Implement `create_pre_migration_snapshot(db_paths, snapshot_dir)` and optional `--pre-migration-snapshot` CLI support.
- **WAL-Consistent Online Backup:** Open source read-only (`sqlite3.connect(f"file:{abs_path}?mode=ro", uri=True)`) and copy via `sqlite3.Connection.backup(dst_conn, pages=100)` so committed `.db` + `-wal` frames are captured atomically.
- **Verification Gate (Mandatory Pre-DDL):**
  1. Write snapshot to `backups/pre_migration_<YYYYMMDD_HHMMSS>/` (in `NEXUS_TEST_MODE=1`, strictly confined inside `NEXUS_TEST_DATA_DIR`, never accessing production `data/`).
  2. Confirm snapshot file exists and size `> 0`.
  3. Record SHA-256 in `backup_manifest.json` and recompute/verify SHA-256 from disk.
  4. Open snapshot read-only (`?mode=ro`) and assert `PRAGMA integrity_check;` returns `[('ok',)]`.
- **Retention & Restoration Boundary:** Retain snapshots indefinitely (no auto-delete). Never auto-restore an older snapshot over newer/committed data; restoration requires explicit operator authorization and must first preserve the existing/damaged file.

---

## E. Snapshot Identity Proof (Combined 13-Step Protocol)

1. Serialize competing migrators with the store's in-process `threading.Lock`/`RLock` and a bounded cross-process OS file lock `<db_path>.migrate.lock` (`msvcrt.locking` / `fcntl.flock`, `timeout=10.0s`).
2. Create and verify an online pre-migration snapshot (`create_pre_migration_snapshot`, SHA-256 + `PRAGMA integrity_check == 'ok'`).
3. Compute `snapshot_digest = compute_logical_db_digest(snap_ro_conn)` from the verified read-only snapshot.
4. Open the live database **preserving its existing journal mode** (do not change `PRAGMA journal_mode`).
5. Configure applicable connection-local PRAGMAs (`timeout=10.0`, `PRAGMA foreign_keys = ON;`, `PRAGMA synchronous = NORMAL;` where applicable) **before** starting the migration transaction.
6. Acquire `BEGIN IMMEDIATE TRANSACTION;`.
7. Recheck `PRAGMA user_version == expected_version`.
8. Compute `live_digest = compute_logical_db_digest(live_conn)` **inside `BEGIN IMMEDIATE`**.
9. Compare `live_digest == snapshot_digest`.
10. On mismatch (or interrupted/failed digest computation), immediately `ROLLBACK`, close, and retry with a **fresh** snapshot within bounded retries (`max_retries = 2`).
11. If equivalence cannot be established within bounded retries (e.g., continuous external non-cooperating writer), **fail closed** (`MigrationError`) without migrating or restoring.
12. Execute DDL step `v -> v+1` and `PRAGMA user_version = v+1;` within the **same** `BEGIN IMMEDIATE` transaction.
13. `COMMIT;` and release `<db_path>.migrate.lock` and the in-process lock.

---

## F. Mandatory Implementation Conditions

### Condition A — Unambiguous Digest Serialization
`compute_logical_db_digest(conn)` must stream into `hashlib.sha256()` (`O(1)` memory) using **unambiguous, length-prefixed encoding** (no concatenation ambiguity) for:
- **Header:** 4-byte signed `PRAGMA user_version`.
- **Schema:** Length-prefixed `sqlite_schema` rows (`SELECT type, name, tbl_name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name`).
- **`sqlite_sequence`:** Whenever `sqlite_sequence` exists in `sqlite_schema`, hash `SELECT name, seq FROM sqlite_sequence ORDER BY name` with length-prefixed `name` and typed 64-bit `seq`.
- **Table & Row Encoding (ordered by table `name`):**
  - Length-prefixed table name (`uint32_le(len)` + UTF-8 bytes) + `uint32_le(column_count)`.
  - **Rowid tables** (all v1.0 tables, including tables without an explicit PK and future `INTEGER PRIMARY KEY` tables): query `SELECT rowid, * FROM "[tbl]" ORDER BY rowid` (using `_rowid_` or `oid` if a column named `rowid` exists), prefixing each row with an explicit row-start marker, 64-bit `rowid` (`b'I' + int64_le`), and length-prefixed/typed column values.
  - **Future `WITHOUT ROWID` tables:** Detected via `sqlite_schema.sql` / `PRAGMA table_info`; queried with `ORDER BY <pk_cols_by_pk_ordinal>`.
  - **Typed SQLite Values (preserving storage-class distinctions):**
    - `NULL` (`None`) -> `b'N'`
    - `INTEGER` (`int`) -> `b'I' + int64_le`
    - `REAL` (`float`) -> `b'F' + ieee754_f64_le`
    - `TEXT` (`str`) -> `b'T' + uint32_le(len(utf8)) + utf8_bytes`
    - `BLOB` (`bytes`) -> `b'B' + uint32_le(len(raw)) + raw_bytes`
- **SQLite Internal Metadata Treatment:** `sqlite_stat1`/`sqlite_stat4` are excluded from the logical digest so `ANALYZE` statistics do not invalidate snapshot equivalence; `sqlite_schema` excludes `sqlite_%` internal objects except explicit `sqlite_sequence` row state.

### Condition B — Preserve Existing Journal Mode & `BEGIN IMMEDIATE` Semantics
- Migration setup **must not** alter `PRAGMA journal_mode` on an existing database.
- Applicable connection-local PRAGMAs (`foreign_keys`, `synchronous`, `busy_timeout`) must be configured **before** `BEGIN IMMEDIATE`.
- Live verification (`user_version` + `live_digest`), DDL, and `PRAGMA user_version` advancement must all execute within the **same** `BEGIN IMMEDIATE` transaction.
- **Locking Accuracy:** `BEGIN IMMEDIATE` obtains a **`RESERVED`** write lock in rollback-journal mode (`DELETE`) or the single **WAL write lock** in `WAL` mode—**not** an `EXCLUSIVE` lock. Because only one connection can hold `RESERVED` (or the WAL write lock) at a time, concurrent readers may continue reading, **but** no competing writer can acquire a write lock or commit changes between `live_digest` verification and migration `COMMIT`.

---

## G. Recovery and Failure Handling

| Failure / State | Transaction Rollback | Snapshot Restoration | Startup Action | Original DB & Evidence Handling |
|---|---|---|---|---|
| **Exception before `COMMIT`** | `conn.rollback()` | **No** | Abort | Original DB unchanged via SQLite rollback |
| **Process crash before `COMMIT`** | SQLite journal/`-wal` auto-recovery | **No** | Crashed; next start re-evaluates actual `sqlite_schema` + `user_version` | Original DB unchanged |
| **Post-commit unrelated startup failure** | N/A (`COMMIT` succeeded) | **No** (never overwrite newer DB) | Abort | Preserve committed DB intact |
| **Digest mismatch / interrupted digest** | `conn.rollback()` | **No** | Retry (max `2`) with fresh snapshot, else abort fail-closed | Preserve snapshot; never migrate unproven state |
| **Live DB `PRAGMA integrity_check` fails** | No | **Only with explicit operator authorization** | Abort | Preserve damaged DB as `<db>.pre_restore_<ts>.bak` first |
| **Snapshot verification fails** | N/A | **Refuse** migration & restoration | Abort | Live DB untouched |
| **Restoration fails** | No | Failed | Abort (fail closed) | Preserve `.pre_restore_<ts>.bak` + snapshot |

Never silently reset, overwrite, or restore a database.

---

## H. Preserved v1.0 Limitations & Governance Boundaries

All `12` accepted NEXUS v1.0 limitations remain unchanged and must not be reclassified as resolved:
1. `WIN-03` clean-profile `[N]` CA-decline behavior unverified.
2. First-time interactive `certutil` CA installation unverified.
3. Shield OS/C-level pre-bootstrap thread-creation ambiguity and forcible owner termination fail-closed limitations.
4. `OD-P10-1` local CA bootstrap consent and same-host trust limitations.
5. `OD-P10-2` / `SEC-02` security response headers deferred.
6. `OD-3` external CORS origins deferred (no wildcard CORS).
7. `OD-5` Cheroot/production WSGI deferred.
8. `AND-01` Android companion and live-device verification deferred.
9. `DB-01` clean-install SQLite initialization limitation accepted in v1.0 (this spec governs future v1.1 design only).
10. `BRG-01` filesystem, POSIX `flock`, and Windows symlink constraints.
11. `API-01` shared middleware auth/CSRF evidence limitation.
12. Diagnostics exclusions (`ai_qa_agent.py`, `baseline_manager.py`, `/api/diagnostics/*` unavailable).

`FREE_ONLY_MODE=true`, Android provider restrictions (no direct Gemini/Tavily fallback from Android), and all v1.0 freeze boundaries remain preserved.

---

## I. Explicit Authorization Boundary

`This specification records an approved design only. Source implementation, tests, datastore operations, branches, Git mutations, builds, packaging, publication, and distribution each require separate explicit owner authorization.`
