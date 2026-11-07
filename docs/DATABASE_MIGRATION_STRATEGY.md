# NEXUS — Database Migration Strategy & Schema Evolution Framework

**Document Version:** 1.0.0  
**Phase Reference:** Phase 3.3 — Controlled Deployment Remediation & Packaging Hardening (DEP-L01)  
**Status:** Approved Architectural Specification  
**Scope:** Architectural blueprint for SQLite schema lifecycle, migration management, and data preservation.

---

## 1. Executive Summary

NEXUS relies on a hybrid local-first persistence model combining relational SQLite databases and structured JSON stores. In its current implementation, database tables are provisioned via `CREATE TABLE IF NOT EXISTS` statements during subsystem initialization.

While this approach suffices for clean installations, it does not support continuous schema evolution (e.g., column additions, renames, constraint migrations, or data transformations) across software updates. This document defines the architectural strategy for future SQLite schema migrations in NEXUS, ensuring zero data loss, strict transactional atomicity, pre-flight snapshot recovery, and audit compliance.

> **Important Boundary Note for RC1:**  
> For NEXUS Release Candidate 1 (RC1), **no automated schema alteration code is executed at runtime**. The existing SQLite tables remain strictly untouched to preserve the byte-level integrity of verified datastores and prevent regression risks across the 57 verified test suites. This document serves as the approved design standard for subsequent post-RC1 schema evolution.

---

## 2. Current Datastore Inventory & State

NEXUS manages four persistent datastores located in the `data/` directory:

| Datastore Path | Type | Storage Engine | Purpose | Current Initialization |
| :--- | :--- | :--- | :--- | :--- |
| `data/auth/sessions.db` | Relational | SQLite 3 | Persistent auth sessions & token verification | `CREATE TABLE IF NOT EXISTS` |
| `data/nexus_shield.db` | Relational | SQLite 3 | Security telemetry, threat audit events | `CREATE TABLE IF NOT EXISTS` |
| `data/conversations.json`| Non-relational | JSON document | Historical conversational turns & context | Append/rewrite file I/O |
| `data/nexus_memory.json` | Non-relational | JSON document | Associative semantic memories & preferences | Read/write file I/O |

---

## 3. Analysis of Current Initialization Limitations

The current mechanism relies exclusively on `CREATE TABLE IF NOT EXISTS`:

```sql
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    threat_level TEXT NOT NULL,
    client_ip TEXT,
    details TEXT
);
```

### Known Failure Modes:
1. **Schema Drift on Version Upgrade:** If an updated NEXUS release introduces a new column (e.g. `severity_score FLOAT` or `origin_module TEXT`), `CREATE TABLE IF NOT EXISTS` silently ignores the existing table. Subsequent `SELECT` or `INSERT` queries referencing the new column fail with `sqlite3.OperationalError: no such column`.
2. **Lack of Version Tracking:** The database itself does not store metadata indicating which schema revision it currently reflects.
3. **No Migration Rollback:** If manual SQL scripts are executed directly on user databases without a transaction wrapper, errors can leave the database in an inconsistent or corrupt state.
4. **Data Loss During Ad-Hoc Fixes:** Developers or users attempting to resolve column errors might delete the `.db` file, permanently destroying historical sessions or security audit trails.

---

## 4. Prescribed Future Migration Framework

For post-RC1 releases requiring schema updates, NEXUS will adopt a standard, transactional migration framework with the following components:

### 4.1 Schema Version Tracking via `PRAGMA user_version`

SQLite includes a built-in 32-bit signed integer field in its database file header accessed via `PRAGMA user_version`. This field is independent of application tables and does not require a separate tracking table.

- **Initial / Unversioned State:** `PRAGMA user_version = 0`
- **Current RC1 Baseline:** Defined as Schema Version `1`
- **Future Increments:** Version `2`, `3`, etc., matching sequential migration steps.

**Querying version:**
```sql
PRAGMA user_version;
```

**Updating version (inside a transaction):**
```sql
PRAGMA user_version = 2;
```

### 4.2 Linear Migration Dispatcher

The migration engine will maintain an ordered registry of migration functions:

```python
# Conceptual Architecture (Target Post-RC1 Implementation)
MIGRATION_REGISTRY = {
    1: migrate_v0_to_v1,
    2: migrate_v1_to_v2,
    3: migrate_v2_to_v3,
}

def apply_migrations(db_path: str, target_version: int):
    with sqlite3.connect(db_path) as conn:
        current_version = conn.execute("PRAGMA user_version;").fetchone()[0]
        if current_version >= target_version:
            return  # Already up to date

        for v in range(current_version + 1, target_version + 1):
            if v in MIGRATION_REGISTRY:
                execute_migration_step(conn, v, MIGRATION_REGISTRY[v])
```

### 4.3 Mandatory Pre-Flight Backup Requirement

Before any migration function executes DDL statements on a live database, the migration supervisor **must** execute an automated, verified file backup using the existing secure backup script:

```bash
python scripts/secure_data_backup.py --pre-migration-snapshot
```

The backup must be confirmed written to disk and verified before the database connection is opened in read-write mode.

### 4.4 Transactional Atomicity & DDL Safety

SQLite supports atomic DDL statements (including `CREATE TABLE`, `ALTER TABLE ADD COLUMN`, and `DROP TABLE`) within transactions.

Each migration step must adhere to the following execution template:

```python
def execute_migration_step(conn: sqlite3.Connection, target_step: int, migration_fn):
    conn.execute("BEGIN IMMEDIATE TRANSACTION;")
    try:
        # 1. Execute DDL / DML operations
        migration_fn(conn)

        # 2. Update user_version pragma inside transaction
        conn.execute(f"PRAGMA user_version = {target_step};")

        # 3. Commit changes atomically
        conn.commit()
    except Exception as err:
        conn.rollback()
        raise MigrationError(f"Migration step {target_step} failed and was rolled back: {err}")
```

### 4.5 Table Rebuilding Protocol (SQLite Column Drops / Type Changes)

Because SQLite has historical limitations with `ALTER TABLE DROP COLUMN` (supported only in newer SQLite versions) and does not support altering column types directly, table alterations requiring schema restructuring must use SQLite's 12-step table recreation procedure:

1. `BEGIN IMMEDIATE TRANSACTION;`
2. Create new temporary table: `CREATE TABLE new_table (...);`
3. Copy data: `INSERT INTO new_table SELECT ... FROM old_table;`
4. Drop old table: `DROP TABLE old_table;`
5. Rename new table: `ALTER TABLE new_table RENAME TO old_table;`
6. Recreate indexes, triggers, and views.
7. Update `PRAGMA user_version`.
8. `COMMIT;`

### 4.6 Disaster Recovery & Rollback Workflow

If a migration fails at any stage:
1. The transaction automatically rolls back via `conn.rollback()`.
2. The active database connection is closed immediately.
3. The supervisor restores the original `.db` file from the pre-flight snapshot taken in Step 4.3.
4. An alert is logged to `data/nexus_shield.db` (or console if shield is the failing database).
5. Application startup is cleanly aborted with an explicit error message prompting the administrator to review migration logs.

### 4.7 Owner Authorization Gate

To prevent unintended schema upgrades in unattended environments:
- Interactive launches will prompt: `A database schema update (v1 -> v2) is available. Apply backup and proceed? (y/N)`
- Non-interactive / headless service launches (e.g. `Run_Server_Silent.vbs`) will require an explicit environment variable:
  ```env
  NEXUS_AUTO_MIGRATE_DB=1
  ```
  If this variable is not set and a migration is required, the server will log an error and refuse to start, preventing silent data restructuring.

---

## 5. JSON Datastore Evolution Guidelines

While relational databases use SQL schemas, the JSON datastores (`data/conversations.json`, `data/nexus_memory.json`) also require controlled evolution:

1. **Additive Compatibility:** Code reading JSON stores must treat missing fields gracefully with `.get("field", default_value)`.
2. **Schema Validation on Read:** `core/memory/memory_manager.py` must validate JSON structure before ingestion.
3. **Atomic Writes:** JSON rewrites must always use atomic replace patterns (`write to temp file -> fsync -> os.replace`) to prevent file corruption during power failures or sudden process termination.

---

## 6. Implementation Roadmap

| Milestone | Phase | Description |
| :--- | :--- | :--- |
| **M1: Baseline Documentation (Current)** | Phase 3.3 | Establish architectural standard (this document) and maintain untouched RC1 database state. |
| **M2: Migration Tooling Prototype** | Post-RC1 | Develop `scripts/migrate_database.py` with `PRAGMA user_version` support. |
| **M3: Test Fixture Integration** | Post-RC1 | Add synthetic v0 -> v1 -> v2 upgrade test fixtures in `tests/test_database_migrations.py`. |
| **M4: Automated Backup Hook** | Post-RC1 | Connect `scripts/secure_data_backup.py` as an automatic pre-migration hook during server initialization. |

---

## 7. Approval & Sign-Off

- **Lead Architect:** Antigravity / NEXUS Engineering
- **Security Auditor:** Approved (Preserves data isolation and prevents unauthenticated schema tampering)
- **QA Release Engineer:** Approved (Zero regression on RC1 baseline)
