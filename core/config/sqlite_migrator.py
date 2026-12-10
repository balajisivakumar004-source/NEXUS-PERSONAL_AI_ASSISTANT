"""
NEXUS v1.1 SQLite Upgrade Safety, Structural Recognition & Snapshot Identity Proof.
Implements SPEC-V11-DB-01 using Python standard library only.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import os
import re
import sqlite3
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple


class MigrationError(RuntimeError):
    """Fail-closed error raised when SQLite schema, version, lock, or digest verification fails."""


@dataclasses.dataclass(frozen=True)
class ColumnSpec:
    name: str
    col_type: str
    notnull: bool = False
    pk: int = 0
    default: Optional[str] = None
    legacy_alter_sql: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class ForeignKeySpec:
    table: str
    from_col: str
    to_col: str
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"


@dataclasses.dataclass(frozen=True)
class IndexSpec:
    name: str
    columns: Tuple[str, ...]
    unique: bool = False
    create_sql: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class TableSpec:
    name: str
    columns: Tuple[ColumnSpec, ...]
    foreign_keys: Tuple[ForeignKeySpec, ...] = ()
    unique_column_sets: Tuple[Tuple[str, ...], ...] = ()
    indexes: Tuple[IndexSpec, ...] = ()


@dataclasses.dataclass(frozen=True)
class StoreMigrationSpec:
    store_name: str
    target_version: int
    tables: Tuple[TableSpec, ...]
    fresh_ddl: Tuple[str, ...]
    synchronous_normal: bool = False
    foreign_keys_on: bool = True
    upgrade_steps: Dict[int, Sequence[str]] = dataclasses.field(default_factory=dict)


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _pack_u32(val: int) -> bytes:
    return struct.pack("<I", val)


def _pack_i64(val: int) -> bytes:
    return struct.pack("<q", val)


def _pack_text(h: "hashlib._Hash", text: Optional[str]) -> None:
    if text is None:
        h.update(b"\x00")
        return
    raw = text.encode("utf-8")
    h.update(b"\x01")
    h.update(_pack_u32(len(raw)))
    h.update(raw)


def _pack_value(h: "hashlib._Hash", val: object) -> None:
    if val is None:
        h.update(b"N")
    elif isinstance(val, int) and not isinstance(val, bool):
        h.update(b"I")
        h.update(_pack_i64(val))
    elif isinstance(val, float):
        h.update(b"F")
        h.update(struct.pack("<d", val))
    elif isinstance(val, str):
        raw = val.encode("utf-8")
        h.update(b"T")
        h.update(_pack_u32(len(raw)))
        h.update(raw)
    elif isinstance(val, (bytes, bytearray, memoryview)):
        raw = bytes(val)
        h.update(b"B")
        h.update(_pack_u32(len(raw)))
        h.update(raw)
    else:
        raise MigrationError(f"Unsupported SQLite value type for digest: {type(val).__name__}")


def compute_logical_db_digest(conn: sqlite3.Connection) -> str:
    """
    Compute deterministic, length-prefixed SHA-256 logical content digest (SPEC-V11-DB-01 Condition A).
    Streams rows in O(1) memory and preserves SQLite storage-class distinctions.
    """
    h = hashlib.sha256()
    h.update(b"NEXUS_DB_DIGEST_V1")

    user_version = int(conn.execute("PRAGMA user_version;").fetchone()[0])
    h.update(struct.pack("<i", user_version))

    schema_rows = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name;"
    ).fetchall()
    h.update(_pack_u32(len(schema_rows)))
    for row in schema_rows:
        _pack_text(h, row[0])
        _pack_text(h, row[1])
        _pack_text(h, row[2])
        _pack_text(h, row[3])

    has_seq = conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='sqlite_sequence';"
    ).fetchone()
    if has_seq:
        h.update(b"\x01")
        seq_rows = conn.execute("SELECT name, seq FROM sqlite_sequence ORDER BY name;").fetchall()
        h.update(_pack_u32(len(seq_rows)))
        for seq_name, seq_val in seq_rows:
            _pack_text(h, str(seq_name))
            _pack_value(h, int(seq_val))
    else:
        h.update(b"\x00")

    tables = conn.execute(
        "SELECT name, sql FROM sqlite_schema "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
    ).fetchall()
    h.update(_pack_u32(len(tables)))

    for tbl_name, tbl_sql in tables:
        q_tbl = _quote_ident(tbl_name)
        tinfo = conn.execute(f"PRAGMA table_info({q_tbl});").fetchall()
        col_names = [r[1] for r in tinfo]
        _pack_text(h, tbl_name)
        h.update(_pack_u32(len(col_names)))

        is_without_rowid = bool(tbl_sql and re.search(r"\bWITHOUT\s+ROWID\b", tbl_sql, re.IGNORECASE))
        if is_without_rowid:
            pk_cols = sorted((r[5], r[1]) for r in tinfo if r[5] > 0)
            if not pk_cols:
                raise MigrationError(f"WITHOUT ROWID table {tbl_name} has no primary key")
            order_expr = ", ".join(_quote_ident(c) for _, c in pk_cols)
            cur = conn.execute(f"SELECT * FROM {q_tbl} ORDER BY {order_expr};")
            while True:
                batch = cur.fetchmany(256)
                if not batch:
                    break
                for row in batch:
                    h.update(b"R")
                    for val in row:
                        _pack_value(h, val)
        else:
            lower_cols = {c.lower() for c in col_names}
            rid_col = "rowid"
            if "rowid" in lower_cols:
                rid_col = "_rowid_" if "_rowid_" not in lower_cols else "oid"
            cur = conn.execute(f"SELECT {rid_col}, * FROM {q_tbl} ORDER BY {rid_col};")
            while True:
                batch = cur.fetchmany(256)
                if not batch:
                    break
                for row in batch:
                    h.update(b"R")
                    _pack_value(h, int(row[0]))
                    for val in row[1:]:
                        _pack_value(h, val)

    return h.hexdigest().upper()


def _normalize_default(val: Optional[str]) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s
    return s.strip('"').upper() if s.upper() in ("NULL", "CURRENT_TIMESTAMP") else s


def verify_legacy_schema_v0(conn: sqlite3.Connection, spec: StoreMigrationSpec) -> List[str]:
    """
    Verify strict structural compatibility of an unversioned (user_version=0) legacy database.
    Returns ordered list of additive DDL statements (missing legacy ALTER columns / indexes)
    required to bring v0 up to v1. Raises MigrationError on any unknown/incomplete/malformed schema.
    """
    existing_tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
    }
    expected_tables = {t.name for t in spec.tables}
    missing_tables = expected_tables - existing_tables
    extra_tables = existing_tables - expected_tables
    if missing_tables or extra_tables:
        raise MigrationError(
            f"[{spec.store_name}] Schema table mismatch: missing={sorted(missing_tables)}, extra={sorted(extra_tables)}"
        )

    additive_ddl: List[str] = []

    for tbl in spec.tables:
        q_tbl = _quote_ident(tbl.name)
        tinfo = conn.execute(f"PRAGMA table_info({q_tbl});").fetchall()
        actual_cols = {r[1]: r for r in tinfo}
        expected_col_names = {c.name for c in tbl.columns}
        extra_cols = set(actual_cols.keys()) - expected_col_names
        if extra_cols:
            raise MigrationError(
                f"[{spec.store_name}] Unexpected columns in {tbl.name}: {sorted(extra_cols)}"
            )

        for col in tbl.columns:
            if col.name not in actual_cols:
                if col.legacy_alter_sql:
                    additive_ddl.append(col.legacy_alter_sql)
                    continue
                raise MigrationError(
                    f"[{spec.store_name}] Missing required column {tbl.name}.{col.name}"
                )
            _, _, ctype, notnull, dflt, pk = actual_cols[col.name]
            if (ctype or "").strip().upper() != col.col_type.strip().upper():
                raise MigrationError(
                    f"[{spec.store_name}] Column type mismatch on {tbl.name}.{col.name}: {ctype!r} != {col.col_type!r}"
                )
            if bool(notnull) != bool(col.notnull):
                raise MigrationError(
                    f"[{spec.store_name}] NOT NULL mismatch on {tbl.name}.{col.name}: {bool(notnull)} != {col.notnull}"
                )
            if int(pk) != int(col.pk):
                raise MigrationError(
                    f"[{spec.store_name}] Primary key mismatch on {tbl.name}.{col.name}: {pk} != {col.pk}"
                )
            if _normalize_default(dflt) != _normalize_default(col.default):
                raise MigrationError(
                    f"[{spec.store_name}] Default mismatch on {tbl.name}.{col.name}: {dflt!r} != {col.default!r}"
                )

        # Foreign keys
        fk_rows = conn.execute(f"PRAGMA foreign_key_list({q_tbl});").fetchall()
        actual_fks = {
            (r[2], r[3], r[4], (r[6] or "NO ACTION").upper(), (r[5] or "NO ACTION").upper())
            for r in fk_rows
        }
        expected_fks = {
            (fk.table, fk.from_col, fk.to_col, fk.on_delete.upper(), fk.on_update.upper())
            for fk in tbl.foreign_keys
        }
        if actual_fks != expected_fks:
            raise MigrationError(
                f"[{spec.store_name}] Foreign key mismatch on {tbl.name}: actual={sorted(actual_fks)}, expected={sorted(expected_fks)}"
            )

        # Indexes & UNIQUE constraints
        idx_list = conn.execute(f"PRAGMA index_list({q_tbl});").fetchall()
        actual_named_indexes: Dict[str, Tuple[Tuple[str, ...], bool]] = {}
        actual_unique_sets = set()
        for idx_row in idx_list:
            idx_name = idx_row[1]
            is_unique = bool(idx_row[2])
            cols = tuple(
                r[2]
                for r in sorted(conn.execute(f"PRAGMA index_info({_quote_ident(idx_name)});").fetchall(), key=lambda x: x[0])
            )
            if is_unique:
                actual_unique_sets.add(cols)
            if not idx_name.startswith("sqlite_autoindex_"):
                actual_named_indexes[idx_name] = (cols, is_unique)

        for ucols in tbl.unique_column_sets:
            if ucols not in actual_unique_sets:
                raise MigrationError(
                    f"[{spec.store_name}] Missing UNIQUE constraint on {tbl.name}{ucols}"
                )

        for idx_spec in tbl.indexes:
            if idx_spec.name not in actual_named_indexes:
                if idx_spec.create_sql:
                    additive_ddl.append(idx_spec.create_sql)
                    continue
                raise MigrationError(
                    f"[{spec.store_name}] Missing index {idx_spec.name} on {tbl.name}"
                )
            act_cols, act_uniq = actual_named_indexes[idx_spec.name]
            if act_cols != idx_spec.columns or act_uniq != idx_spec.unique:
                raise MigrationError(
                    f"[{spec.store_name}] Index mismatch {idx_spec.name}: {(act_cols, act_uniq)} != {(idx_spec.columns, idx_spec.unique)}"
                )

    return additive_ddl


@contextlib.contextmanager
def _acquire_migrate_lock(db_path: Path, timeout: float = 10.0):
    """Cross-process migration file lock (<db_path>.migrate.lock)."""
    lock_path = Path(f"{db_path}.migrate.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + timeout
    acquired = False
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise MigrationError(
                        f"Timed out waiting for cross-process migration lock: {lock_path}"
                    )
                time.sleep(0.05)
        yield
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _authorize_v1_plus_migration(
    db_path: Path,
    current_v: int,
    target_v: int,
    prompt_fn: Optional[Callable[[str], str]] = None,
) -> None:
    """Enforce interactive [y/N] or headless NEXUS_AUTO_MIGRATE_DB=1 consent for v1 -> v2+."""
    auto_flag = os.environ.get("NEXUS_AUTO_MIGRATE_DB", "").strip() == "1"
    in_test = os.environ.get("NEXUS_TEST_MODE", "").strip() == "1"
    is_interactive = (not in_test) and (sys.stdin is not None) and (not sys.stdin.closed) and sys.stdin.isatty()

    if not is_interactive:
        if not auto_flag:
            raise MigrationError(
                f"Headless migration of {db_path.name} (v{current_v} -> v{target_v}) refused: "
                "set NEXUS_AUTO_MIGRATE_DB=1 to authorize non-interactive schema upgrades."
            )
        return

    ask = prompt_fn or input
    ans = (ask(f"Migrate SQLite database {db_path} from v{current_v} to v{target_v}? [y/N]: ") or "").strip().lower()
    if ans not in ("y", "yes"):
        raise MigrationError(
            f"Operator declined SQLite migration for {db_path.name} (v{current_v} -> v{target_v})."
        )


def _configure_connection_pragmas(conn: sqlite3.Connection, spec: StoreMigrationSpec) -> None:
    """Configure connection-local PRAGMAs without altering existing journal_mode (Condition B)."""
    conn.execute("PRAGMA busy_timeout = 10000;")
    if spec.foreign_keys_on:
        conn.execute("PRAGMA foreign_keys = ON;")
    if spec.synchronous_normal:
        conn.execute("PRAGMA synchronous = NORMAL;")


def migrate_sqlite_store(
    db_path: str | Path,
    spec: StoreMigrationSpec,
    *,
    in_process_lock: Optional[threading.Lock | threading.RLock] = None,
    snapshot_dir: Optional[str | Path] = None,
    prompt_fn: Optional[Callable[[str], str]] = None,
    max_retries: int = 2,
) -> int:
    """
    Execute SPEC-V11-DB-01 initialization or migration for a user_version-managed SQLite store.
    Returns the resulting PRAGMA user_version.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_ctx = in_process_lock if in_process_lock is not None else contextlib.nullcontext()

    with lock_ctx, _acquire_migrate_lock(path, timeout=10.0):
        # Quick pre-check
        probe = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
        try:
            _configure_connection_pragmas(probe, spec)
            probe.execute("BEGIN IMMEDIATE;")
            try:
                cur_v = int(probe.execute("PRAGMA user_version;").fetchone()[0])
                tbl_cnt = int(
                    probe.execute(
                        "SELECT COUNT(*) FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%';"
                    ).fetchone()[0]
                )
                if cur_v > spec.target_version:
                    raise MigrationError(
                        f"[{spec.store_name}] Unsupported future database version v{cur_v} > v{spec.target_version}"
                    )
                if tbl_cnt == 0:
                    if cur_v != 0:
                        raise MigrationError(
                            f"[{spec.store_name}] Empty database has unexpected user_version={cur_v}"
                        )
                    for stmt in spec.fresh_ddl:
                        probe.execute(stmt)
                    probe.execute(f"PRAGMA user_version = {int(spec.target_version)};")
                    probe.execute("COMMIT;")
                    return spec.target_version

                # Non-empty existing DB
                if cur_v == spec.target_version:
                    probe.execute("ROLLBACK;")
                    return cur_v

                probe.execute("ROLLBACK;")
            except Exception:
                if probe.in_transaction:
                    probe.execute("ROLLBACK;")
                raise

            # Non-empty DB requiring migration: verify live integrity first (never auto-restore).
            ic_rows = probe.execute("PRAGMA integrity_check;").fetchall()
            if ic_rows != [("ok",)]:
                raise MigrationError(
                    f"[{spec.store_name}] Live PRAGMA integrity_check failed: {ic_rows}"
                )

            if cur_v == 0:
                v0_ddl = verify_legacy_schema_v0(probe, spec)
            else:
                v0_ddl = []
                _authorize_v1_plus_migration(path, cur_v, spec.target_version, prompt_fn=prompt_fn)
        finally:
            probe.close()

        # Combined 13-Step Snapshot Identity Proof
        from scripts.secure_data_backup import create_pre_migration_snapshot

        last_err: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            snap_info = create_pre_migration_snapshot([path], snapshot_dir=snapshot_dir)
            snap_meta = next(iter(snap_info["files"].values()))
            snap_path = snap_meta["snapshot_path"]

            snap_conn = sqlite3.connect(f"file:{snap_path}?mode=ro", uri=True, timeout=10.0)
            try:
                snap_digest = compute_logical_db_digest(snap_conn)
            finally:
                snap_conn.close()

            live_conn = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
            try:
                _configure_connection_pragmas(live_conn, spec)
                live_conn.execute("BEGIN IMMEDIATE;")
                try:
                    live_v = int(live_conn.execute("PRAGMA user_version;").fetchone()[0])
                    if live_v != cur_v:
                        raise MigrationError(
                            f"[{spec.store_name}] user_version changed concurrently ({cur_v} -> {live_v})"
                        )
                    live_digest = compute_logical_db_digest(live_conn)
                    if live_digest != snap_digest:
                        live_conn.execute("ROLLBACK;")
                        last_err = MigrationError(
                            f"[{spec.store_name}] Snapshot-to-live digest mismatch on attempt {attempt + 1}"
                        )
                        continue

                    if cur_v == 0:
                        for stmt in v0_ddl:
                            live_conn.execute(stmt)
                        live_conn.execute("PRAGMA user_version = 1;")
                        ver = 1
                    else:
                        ver = cur_v

                    while ver < spec.target_version:
                        next_v = ver + 1
                        for stmt in spec.upgrade_steps.get(next_v, ()):
                            live_conn.execute(stmt)
                        live_conn.execute(f"PRAGMA user_version = {int(next_v)};")
                        ver = next_v

                    live_conn.execute("COMMIT;")
                    return ver
                except Exception as exc:
                    if live_conn.in_transaction:
                        live_conn.execute("ROLLBACK;")
                    if isinstance(exc, MigrationError):
                        raise
                    raise MigrationError(f"[{spec.store_name}] Migration failed and rolled back: {exc}") from exc
            finally:
                live_conn.close()

        raise last_err or MigrationError(
            f"[{spec.store_name}] Failed to prove snapshot equivalence after {max_retries + 1} attempts"
        )


# ---------------------------------------------------------------------------
# Canonical v1.1 Baseline Store Specifications (SPEC-V11-DB-01 Section B.1)
# ---------------------------------------------------------------------------

SESSIONS_SPEC = StoreMigrationSpec(
    store_name="sessions.db",
    target_version=1,
    synchronous_normal=False,
    foreign_keys_on=True,
    tables=(
        TableSpec(
            name="sessions",
            columns=(
                ColumnSpec("session_hash", "TEXT", pk=1),
                ColumnSpec("username", "TEXT", notnull=True),
                ColumnSpec("role", "TEXT", notnull=True),
                ColumnSpec("csrf_token", "TEXT", notnull=True),
                ColumnSpec("created_at", "REAL", notnull=True),
                ColumnSpec("last_activity", "REAL", notnull=True),
                ColumnSpec("expires_at", "REAL", notnull=True),
                ColumnSpec("revoked", "INTEGER", notnull=True, default="0"),
            ),
        ),
    ),
    fresh_ddl=(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_hash TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            role TEXT NOT NULL,
            csrf_token TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_activity REAL NOT NULL,
            expires_at REAL NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        );
        """,
    ),
)

SHIELD_EVENTS_SPEC = StoreMigrationSpec(
    store_name="shield_events.db",
    target_version=1,
    synchronous_normal=False,
    foreign_keys_on=True,
    tables=(
        TableSpec(
            name="shield_events",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("event_type", "TEXT", notnull=True),
                ColumnSpec("timestamp_utc", "TEXT", notnull=True),
                ColumnSpec("source", "TEXT", notnull=True),
                ColumnSpec("severity", "TEXT", notnull=True),
                ColumnSpec("title", "TEXT", notnull=True),
                ColumnSpec("description", "TEXT", notnull=True),
                ColumnSpec("subject", "TEXT", notnull=False),
                ColumnSpec("metadata_json", "TEXT", notnull=True),
                ColumnSpec("evidence_json", "TEXT", notnull=True),
                ColumnSpec("fingerprint", "TEXT", notnull=True),
                ColumnSpec("created_at", "TEXT", notnull=True),
            ),
            unique_column_sets=(("fingerprint",),),
            indexes=(
                IndexSpec("idx_shield_evt_ts", ("timestamp_utc",), False, "CREATE INDEX IF NOT EXISTS idx_shield_evt_ts ON shield_events(timestamp_utc DESC);"),
                IndexSpec("idx_shield_evt_type", ("event_type",), False, "CREATE INDEX IF NOT EXISTS idx_shield_evt_type ON shield_events(event_type);"),
                IndexSpec("idx_shield_evt_sev", ("severity",), False, "CREATE INDEX IF NOT EXISTS idx_shield_evt_sev ON shield_events(severity);"),
                IndexSpec("idx_shield_evt_fp", ("fingerprint",), False, "CREATE INDEX IF NOT EXISTS idx_shield_evt_fp ON shield_events(fingerprint);"),
            ),
        ),
    ),
    fresh_ddl=(
        """
        CREATE TABLE IF NOT EXISTS shield_events (
            id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            timestamp_utc TEXT NOT NULL,
            source TEXT NOT NULL,
            severity TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            subject TEXT,
            metadata_json TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            fingerprint TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_shield_evt_ts ON shield_events(timestamp_utc DESC);",
        "CREATE INDEX IF NOT EXISTS idx_shield_evt_type ON shield_events(event_type);",
        "CREATE INDEX IF NOT EXISTS idx_shield_evt_sev ON shield_events(severity);",
        "CREATE INDEX IF NOT EXISTS idx_shield_evt_fp ON shield_events(fingerprint);",
    ),
)

SHIELD_ACTIONS_SPEC = StoreMigrationSpec(
    store_name="shield_actions.db",
    target_version=1,
    synchronous_normal=True,
    foreign_keys_on=True,
    tables=(
        TableSpec(
            name="policies",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("name", "TEXT", notnull=True),
                ColumnSpec("enabled", "INTEGER", notnull=True, default="0"),
                ColumnSpec("trigger_type", "TEXT", notnull=True),
                ColumnSpec("minimum_level", "TEXT", notnull=True),
                ColumnSpec("minimum_confidence", "TEXT", notnull=True),
                ColumnSpec("required_signals", "TEXT", notnull=True),
                ColumnSpec("allowed_action", "TEXT", notnull=True),
                ColumnSpec("approval_mode", "TEXT", notnull=True),
                ColumnSpec("cooldown_seconds", "INTEGER", notnull=True, default="300"),
                ColumnSpec("max_actions_per_hour", "INTEGER", notnull=True, default="6"),
                ColumnSpec("created_at_utc", "TEXT", notnull=True),
                ColumnSpec("updated_at_utc", "TEXT", notnull=True),
                ColumnSpec("metadata", "TEXT", notnull=True, default="'{}'"),
            ),
        ),
        TableSpec(
            name="action_requests",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("assessment_id", "TEXT", notnull=True),
                ColumnSpec("policy_id", "TEXT"),
                ColumnSpec("action_type", "TEXT", notnull=True),
                ColumnSpec("target_type", "TEXT", notnull=True),
                ColumnSpec("target_id", "TEXT"),
                ColumnSpec("requested_at_utc", "TEXT", notnull=True),
                ColumnSpec("status", "TEXT", notnull=True),
                ColumnSpec("requires_approval", "INTEGER", notnull=True, default="1"),
                ColumnSpec("approved_at_utc", "TEXT"),
                ColumnSpec("executed_at_utc", "TEXT"),
                ColumnSpec("expires_at_utc", "TEXT"),
                ColumnSpec("action_key", "TEXT"),
                ColumnSpec("target_hash", "TEXT"),
                ColumnSpec("target_path", "TEXT"),
                ColumnSpec("result", "TEXT", notnull=True, default="'{}'"),
                ColumnSpec("evidence", "TEXT", notnull=True, default="'{}'"),
                ColumnSpec("error", "TEXT"),
                ColumnSpec("challenge_id", "TEXT", legacy_alter_sql="ALTER TABLE action_requests ADD COLUMN challenge_id TEXT"),
                ColumnSpec("action_mode", "TEXT", default="'dry_run'", legacy_alter_sql="ALTER TABLE action_requests ADD COLUMN action_mode TEXT DEFAULT 'dry_run'"),
                ColumnSpec("evidence_hash", "TEXT", legacy_alter_sql="ALTER TABLE action_requests ADD COLUMN evidence_hash TEXT"),
            ),
            unique_column_sets=(("action_key",),),
            indexes=(
                IndexSpec("idx_action_status", ("status",), False, "CREATE INDEX IF NOT EXISTS idx_action_status ON action_requests(status);"),
                IndexSpec("idx_action_assessment", ("assessment_id",), False, "CREATE INDEX IF NOT EXISTS idx_action_assessment ON action_requests(assessment_id);"),
                IndexSpec("idx_action_key", ("action_key",), False, "CREATE INDEX IF NOT EXISTS idx_action_key ON action_requests(action_key);"),
            ),
        ),
        TableSpec(
            name="action_audit_log",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("action_id", "TEXT", notnull=True),
                ColumnSpec("timestamp_utc", "TEXT", notnull=True),
                ColumnSpec("actor", "TEXT", notnull=True),
                ColumnSpec("action_type", "TEXT", notnull=True),
                ColumnSpec("target_fingerprint", "TEXT", notnull=True),
                ColumnSpec("policy_id", "TEXT"),
                ColumnSpec("approval_mode", "TEXT", notnull=True),
                ColumnSpec("status", "TEXT", notnull=True),
                ColumnSpec("provider", "TEXT", notnull=True),
                ColumnSpec("duration_ms", "REAL", notnull=True, default="0.0"),
                ColumnSpec("result", "TEXT", notnull=True, default="'{}'"),
                ColumnSpec("error", "TEXT"),
                ColumnSpec("previous_hash", "TEXT", notnull=True, default="'GENESIS'", legacy_alter_sql="ALTER TABLE action_audit_log ADD COLUMN previous_hash TEXT NOT NULL DEFAULT 'GENESIS'"),
                ColumnSpec("entry_hash", "TEXT", notnull=True, default="''", legacy_alter_sql="ALTER TABLE action_audit_log ADD COLUMN entry_hash TEXT NOT NULL DEFAULT ''"),
            ),
            indexes=(
                IndexSpec("idx_audit_action_id", ("action_id",), False, "CREATE INDEX IF NOT EXISTS idx_audit_action_id ON action_audit_log(action_id);"),
                IndexSpec("idx_audit_timestamp", ("timestamp_utc",), False, "CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON action_audit_log(timestamp_utc);"),
            ),
        ),
        TableSpec(
            name="approval_challenges",
            columns=(
                ColumnSpec("challenge_id", "TEXT", pk=1),
                ColumnSpec("action_id", "TEXT", notnull=True),
                ColumnSpec("token_hash", "TEXT", notnull=True),
                ColumnSpec("action_type", "TEXT", notnull=True),
                ColumnSpec("target_id", "TEXT"),
                ColumnSpec("policy_id", "TEXT"),
                ColumnSpec("evidence_hash", "TEXT", notnull=True),
                ColumnSpec("session_id", "TEXT", notnull=True),
                ColumnSpec("owner_username", "TEXT", notnull=True),
                ColumnSpec("created_at_utc", "TEXT", notnull=True),
                ColumnSpec("expires_at_utc", "TEXT", notnull=True),
                ColumnSpec("consumed_at_utc", "TEXT"),
                ColumnSpec("attempts", "INTEGER", notnull=True, default="0"),
                ColumnSpec("revoked", "INTEGER", notnull=True, default="0"),
            ),
            foreign_keys=(ForeignKeySpec("action_requests", "action_id", "id"),),
            indexes=(
                IndexSpec("idx_chal_action", ("action_id",), False, "CREATE INDEX IF NOT EXISTS idx_chal_action ON approval_challenges(action_id);"),
                IndexSpec("idx_chal_token_hash", ("token_hash",), False, "CREATE INDEX IF NOT EXISTS idx_chal_token_hash ON approval_challenges(token_hash);"),
                IndexSpec("idx_chal_session", ("session_id",), False, "CREATE INDEX IF NOT EXISTS idx_chal_session ON approval_challenges(session_id);"),
            ),
        ),
        TableSpec(
            name="trusted_items",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("item_type", "TEXT", notnull=True),
                ColumnSpec("identifier", "TEXT", notnull=True),
                ColumnSpec("scope", "TEXT", notnull=True),
                ColumnSpec("label", "TEXT", notnull=True),
                ColumnSpec("created_at_utc", "TEXT", notnull=True),
                ColumnSpec("expires_at_utc", "TEXT"),
                ColumnSpec("metadata", "TEXT", notnull=True, default="'{}'"),
            ),
            indexes=(
                IndexSpec("idx_trusted_ident", ("identifier", "item_type"), False, "CREATE INDEX IF NOT EXISTS idx_trusted_ident ON trusted_items(identifier, item_type);"),
            ),
        ),
    ),
    fresh_ddl=(
        """
        CREATE TABLE IF NOT EXISTS policies (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0,
            trigger_type TEXT NOT NULL,
            minimum_level TEXT NOT NULL,
            minimum_confidence TEXT NOT NULL,
            required_signals TEXT NOT NULL,
            allowed_action TEXT NOT NULL,
            approval_mode TEXT NOT NULL,
            cooldown_seconds INTEGER NOT NULL DEFAULT 300,
            max_actions_per_hour INTEGER NOT NULL DEFAULT 6,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}'
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS action_requests (
            id TEXT PRIMARY KEY,
            assessment_id TEXT NOT NULL,
            policy_id TEXT,
            action_type TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT,
            requested_at_utc TEXT NOT NULL,
            status TEXT NOT NULL,
            requires_approval INTEGER NOT NULL DEFAULT 1,
            approved_at_utc TEXT,
            executed_at_utc TEXT,
            expires_at_utc TEXT,
            action_key TEXT UNIQUE,
            target_hash TEXT,
            target_path TEXT,
            result TEXT NOT NULL DEFAULT '{}',
            evidence TEXT NOT NULL DEFAULT '{}',
            error TEXT,
            challenge_id TEXT,
            action_mode TEXT DEFAULT 'dry_run',
            evidence_hash TEXT
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS action_audit_log (
            id TEXT PRIMARY KEY,
            action_id TEXT NOT NULL,
            timestamp_utc TEXT NOT NULL,
            actor TEXT NOT NULL,
            action_type TEXT NOT NULL,
            target_fingerprint TEXT NOT NULL,
            policy_id TEXT,
            approval_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            provider TEXT NOT NULL,
            duration_ms REAL NOT NULL DEFAULT 0.0,
            result TEXT NOT NULL DEFAULT '{}',
            error TEXT,
            previous_hash TEXT NOT NULL DEFAULT 'GENESIS',
            entry_hash TEXT NOT NULL DEFAULT ''
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS approval_challenges (
            challenge_id TEXT PRIMARY KEY,
            action_id TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            action_type TEXT NOT NULL,
            target_id TEXT,
            policy_id TEXT,
            evidence_hash TEXT NOT NULL,
            session_id TEXT NOT NULL,
            owner_username TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            expires_at_utc TEXT NOT NULL,
            consumed_at_utc TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            revoked INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(action_id) REFERENCES action_requests(id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS trusted_items (
            id TEXT PRIMARY KEY,
            item_type TEXT NOT NULL,
            identifier TEXT NOT NULL,
            scope TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            expires_at_utc TEXT,
            metadata TEXT NOT NULL DEFAULT '{}'
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_action_status ON action_requests(status);",
        "CREATE INDEX IF NOT EXISTS idx_action_assessment ON action_requests(assessment_id);",
        "CREATE INDEX IF NOT EXISTS idx_action_key ON action_requests(action_key);",
        "CREATE INDEX IF NOT EXISTS idx_audit_action_id ON action_audit_log(action_id);",
        "CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON action_audit_log(timestamp_utc);",
        "CREATE INDEX IF NOT EXISTS idx_trusted_ident ON trusted_items(identifier, item_type);",
        "CREATE INDEX IF NOT EXISTS idx_chal_action ON approval_challenges(action_id);",
        "CREATE INDEX IF NOT EXISTS idx_chal_token_hash ON approval_challenges(token_hash);",
        "CREATE INDEX IF NOT EXISTS idx_chal_session ON approval_challenges(session_id);",
    ),
)

SHIELD_THREATS_SPEC = StoreMigrationSpec(
    store_name="shield_threats.db",
    target_version=1,
    synchronous_normal=True,
    foreign_keys_on=True,
    tables=(
        TableSpec(
            name="threat_assessments",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("created_at_utc", "TEXT", notnull=True),
                ColumnSpec("updated_at_utc", "TEXT", notnull=True),
                ColumnSpec("subject_type", "TEXT", notnull=True),
                ColumnSpec("subject_id", "TEXT"),
                ColumnSpec("subject_label", "TEXT", notnull=True),
                ColumnSpec("score", "INTEGER", notnull=True),
                ColumnSpec("level", "TEXT", notnull=True),
                ColumnSpec("confidence", "TEXT", notnull=True),
                ColumnSpec("summary", "TEXT", notnull=True),
                ColumnSpec("reasons_json", "TEXT", notnull=True),
                ColumnSpec("evidence_event_ids_json", "TEXT", notnull=True),
                ColumnSpec("status", "TEXT", notnull=True),
                ColumnSpec("evidence_semantic", "TEXT", notnull=True, default="'SUSPICIOUS_INDICATOR'", legacy_alter_sql="ALTER TABLE threat_assessments ADD COLUMN evidence_semantic TEXT NOT NULL DEFAULT 'SUSPICIOUS_INDICATOR';"),
                ColumnSpec("metadata_json", "TEXT", notnull=True, default="'{}'"),
            ),
            indexes=(
                IndexSpec("idx_threat_subject", ("subject_id",), False, "CREATE INDEX IF NOT EXISTS idx_threat_subject ON threat_assessments(subject_id);"),
                IndexSpec("idx_threat_level", ("level",), False, "CREATE INDEX IF NOT EXISTS idx_threat_level ON threat_assessments(level);"),
                IndexSpec("idx_threat_status", ("status",), False, "CREATE INDEX IF NOT EXISTS idx_threat_status ON threat_assessments(status);"),
                IndexSpec("idx_threat_updated", ("updated_at_utc",), False, "CREATE INDEX IF NOT EXISTS idx_threat_updated ON threat_assessments(updated_at_utc DESC);"),
                IndexSpec("idx_threat_score", ("score",), False, "CREATE INDEX IF NOT EXISTS idx_threat_score ON threat_assessments(score DESC);"),
            ),
        ),
        TableSpec(
            name="security_signals",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("signal_type", "TEXT", notnull=True),
                ColumnSpec("timestamp_utc", "TEXT", notnull=True),
                ColumnSpec("severity", "TEXT", notnull=True),
                ColumnSpec("weight", "INTEGER", notnull=True),
                ColumnSpec("subject_type", "TEXT", notnull=True),
                ColumnSpec("subject_id", "TEXT"),
                ColumnSpec("description", "TEXT", notnull=True),
                ColumnSpec("evidence_event_ids_json", "TEXT", notnull=True),
                ColumnSpec("metadata_json", "TEXT", notnull=True, default="'{}'"),
            ),
            indexes=(
                IndexSpec("idx_sig_subject", ("subject_id",), False, "CREATE INDEX IF NOT EXISTS idx_sig_subject ON security_signals(subject_id);"),
                IndexSpec("idx_sig_ts", ("timestamp_utc",), False, "CREATE INDEX IF NOT EXISTS idx_sig_ts ON security_signals(timestamp_utc DESC);"),
            ),
        ),
        TableSpec(
            name="assessment_signals",
            columns=(
                ColumnSpec("assessment_id", "TEXT", notnull=True, pk=1),
                ColumnSpec("signal_id", "TEXT", notnull=True, pk=2),
            ),
            foreign_keys=(
                ForeignKeySpec("threat_assessments", "assessment_id", "id", on_delete="CASCADE"),
                ForeignKeySpec("security_signals", "signal_id", "id", on_delete="CASCADE"),
            ),
        ),
        TableSpec(
            name="security_alerts",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("assessment_id", "TEXT", notnull=True),
                ColumnSpec("alert_key", "TEXT", notnull=True),
                ColumnSpec("level", "TEXT", notnull=True),
                ColumnSpec("title", "TEXT", notnull=True),
                ColumnSpec("message", "TEXT", notnull=True),
                ColumnSpec("created_at_utc", "TEXT", notnull=True),
                ColumnSpec("acknowledged", "INTEGER", notnull=True, default="0"),
                ColumnSpec("acknowledged_at_utc", "TEXT"),
                ColumnSpec("dispatched_notification", "INTEGER", notnull=True, default="0"),
                ColumnSpec("category", "TEXT", notnull=True, default="'SECURITY_THREAT_ALERT'", legacy_alter_sql="ALTER TABLE security_alerts ADD COLUMN category TEXT NOT NULL DEFAULT 'SECURITY_THREAT_ALERT';"),
                ColumnSpec("evidence_json", "TEXT", notnull=True, default="'{}'"),
            ),
            unique_column_sets=(("alert_key",),),
            indexes=(
                IndexSpec("idx_alerts_key", ("alert_key",), False, "CREATE INDEX IF NOT EXISTS idx_alerts_key ON security_alerts(alert_key);"),
                IndexSpec("idx_alerts_created", ("created_at_utc",), False, "CREATE INDEX IF NOT EXISTS idx_alerts_created ON security_alerts(created_at_utc DESC);"),
                IndexSpec("idx_alerts_ack", ("acknowledged",), False, "CREATE INDEX IF NOT EXISTS idx_alerts_ack ON security_alerts(acknowledged);"),
            ),
        ),
        TableSpec(
            name="threat_checkpoints",
            columns=(
                ColumnSpec("key", "TEXT", pk=1),
                ColumnSpec("value", "TEXT", notnull=True),
                ColumnSpec("updated_at_utc", "TEXT", notnull=True),
            ),
        ),
    ),
    fresh_ddl=(
        """
        CREATE TABLE IF NOT EXISTS threat_assessments (
            id TEXT PRIMARY KEY,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL,
            subject_type TEXT NOT NULL,
            subject_id TEXT,
            subject_label TEXT NOT NULL,
            score INTEGER NOT NULL,
            level TEXT NOT NULL,
            confidence TEXT NOT NULL,
            summary TEXT NOT NULL,
            reasons_json TEXT NOT NULL,
            evidence_event_ids_json TEXT NOT NULL,
            status TEXT NOT NULL,
            evidence_semantic TEXT NOT NULL DEFAULT 'SUSPICIOUS_INDICATOR',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_threat_subject ON threat_assessments(subject_id);",
        "CREATE INDEX IF NOT EXISTS idx_threat_level ON threat_assessments(level);",
        "CREATE INDEX IF NOT EXISTS idx_threat_status ON threat_assessments(status);",
        "CREATE INDEX IF NOT EXISTS idx_threat_updated ON threat_assessments(updated_at_utc DESC);",
        "CREATE INDEX IF NOT EXISTS idx_threat_score ON threat_assessments(score DESC);",
        """
        CREATE TABLE IF NOT EXISTS security_signals (
            id TEXT PRIMARY KEY,
            signal_type TEXT NOT NULL,
            timestamp_utc TEXT NOT NULL,
            severity TEXT NOT NULL,
            weight INTEGER NOT NULL,
            subject_type TEXT NOT NULL,
            subject_id TEXT,
            description TEXT NOT NULL,
            evidence_event_ids_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_sig_subject ON security_signals(subject_id);",
        "CREATE INDEX IF NOT EXISTS idx_sig_ts ON security_signals(timestamp_utc DESC);",
        """
        CREATE TABLE IF NOT EXISTS assessment_signals (
            assessment_id TEXT NOT NULL,
            signal_id TEXT NOT NULL,
            PRIMARY KEY (assessment_id, signal_id),
            FOREIGN KEY (assessment_id) REFERENCES threat_assessments(id) ON DELETE CASCADE,
            FOREIGN KEY (signal_id) REFERENCES security_signals(id) ON DELETE CASCADE
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS security_alerts (
            id TEXT PRIMARY KEY,
            assessment_id TEXT NOT NULL,
            alert_key TEXT UNIQUE NOT NULL,
            level TEXT NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            acknowledged INTEGER NOT NULL DEFAULT 0,
            acknowledged_at_utc TEXT,
            dispatched_notification INTEGER NOT NULL DEFAULT 0,
            category TEXT NOT NULL DEFAULT 'SECURITY_THREAT_ALERT',
            evidence_json TEXT NOT NULL DEFAULT '{}'
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_alerts_key ON security_alerts(alert_key);",
        "CREATE INDEX IF NOT EXISTS idx_alerts_created ON security_alerts(created_at_utc DESC);",
        "CREATE INDEX IF NOT EXISTS idx_alerts_ack ON security_alerts(acknowledged);",
        """
        CREATE TABLE IF NOT EXISTS threat_checkpoints (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );
        """,
    ),
)

NEXUS_SHIELD_SPEC = StoreMigrationSpec(
    store_name="nexus_shield.db",
    target_version=1,
    synchronous_normal=False,
    foreign_keys_on=True,
    tables=(
        TableSpec(
            name="shield_trusted_devices",
            columns=(
                ColumnSpec("device_id", "TEXT", pk=1),
                ColumnSpec("name", "TEXT", notnull=True),
                ColumnSpec("vendor_id", "TEXT"),
                ColumnSpec("product_id", "TEXT"),
                ColumnSpec("trust_level", "TEXT", notnull=True),
                ColumnSpec("enrolled_at", "TEXT", notnull=True),
                ColumnSpec("enrolled_by", "TEXT", notnull=True),
                ColumnSpec("label", "TEXT"),
                ColumnSpec("notes", "TEXT"),
                ColumnSpec("updated_at", "TEXT", notnull=True),
            ),
        ),
        TableSpec(
            name="shield_device_trust_audit",
            columns=(
                ColumnSpec("id", "TEXT", pk=1),
                ColumnSpec("device_id", "TEXT", notnull=True),
                ColumnSpec("actor", "TEXT", notnull=True),
                ColumnSpec("action", "TEXT", notnull=True),
                ColumnSpec("previous_level", "TEXT"),
                ColumnSpec("new_level", "TEXT"),
                ColumnSpec("timestamp_utc", "TEXT", notnull=True),
                ColumnSpec("reason", "TEXT"),
            ),
        ),
    ),
    fresh_ddl=(
        """
        CREATE TABLE IF NOT EXISTS shield_trusted_devices (
            device_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            vendor_id TEXT,
            product_id TEXT,
            trust_level TEXT NOT NULL,
            enrolled_at TEXT NOT NULL,
            enrolled_by TEXT NOT NULL,
            label TEXT,
            notes TEXT,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS shield_device_trust_audit (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            previous_level TEXT,
            new_level TEXT,
            timestamp_utc TEXT NOT NULL,
            reason TEXT
        );
        """,
    ),
)
