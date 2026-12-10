"""
NEXUS Schedule Storage Engine
SQLite persistent backend with versioned migrations, ACID transactions,
fired occurrence deduplication, soft deletion, and audit logging.
"""

from __future__ import annotations
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from .models import ScheduleItem, ItemType, ItemStatus, _format_iso_utc, _parse_iso_utc

DEFAULT_DB_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "schedule.db")
)

SCHEMA_VERSION = 1


class ScheduleDatabase:
    """
    Thread-safe SQLite storage engine for NEXUS Scheduling.
    """

    def __init__(self, db_path: Optional[str] = None):
        from core.config.test_isolation import resolve_path_for_mode
        if db_path:
            self.db_path = db_path
        else:
            self.db_path = str(
                resolve_path_for_mode(
                    DEFAULT_DB_PATH,
                    "schedule.db",
                    "NEXUS_SCHEDULE_DB",
                )
            )
        self._lock = threading.Lock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if self.db_path != ":memory:":
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        else:
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False, timeout=10.0)
            self._mem_conn.row_factory = sqlite3.Row
            self._mem_conn.execute("PRAGMA foreign_keys = ON;")
        self._run_migrations()

    def _get_connection(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _close_connection(self, conn: sqlite3.Connection):
        if self.db_path != ":memory:":
            try:
                conn.close()
            except Exception:
                pass

    def _run_migrations(self):
        """Run versioned schema migrations inside an explicit transaction."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    # Version tracking table
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS schema_version (
                            version INTEGER PRIMARY KEY,
                            applied_at TEXT NOT NULL
                        );
                    """)
                    row = conn.execute("SELECT MAX(version) as max_v FROM schema_version;").fetchone()
                    current_version = row["max_v"] if (row and row["max_v"] is not None) else 0

                    if current_version > SCHEMA_VERSION:
                        raise RuntimeError(
                            f"Unsupported future schedule.db schema_version v{current_version} > v{SCHEMA_VERSION}"
                        )

                    if current_version < 1:
                        # Migration 1: Base canonical tables
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS schedule_items (
                                id TEXT PRIMARY KEY,
                                item_type TEXT NOT NULL,
                                title TEXT NOT NULL,
                                description TEXT DEFAULT '',
                                start_at_utc TEXT,
                                due_at_utc TEXT,
                                end_at_utc TEXT,
                                timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
                                recurrence_rule TEXT,
                                status TEXT NOT NULL DEFAULT 'active',
                                priority TEXT DEFAULT 'normal',
                                time_precision TEXT DEFAULT 'minute',
                                location TEXT DEFAULT '',
                                participants TEXT DEFAULT '[]',
                                duration_minutes INTEGER DEFAULT 0,
                                notification_sent INTEGER DEFAULT 0,
                                notification_sent_at TEXT,
                                notification_delivered INTEGER DEFAULT 0,
                                completed_at TEXT,
                                cancelled_at TEXT,
                                source TEXT DEFAULT 'nlp',
                                metadata TEXT DEFAULT '{}',
                                idempotency_key TEXT UNIQUE,
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL
                            );
                        """)
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_status ON schedule_items(status);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_start_utc ON schedule_items(start_at_utc);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_due_utc ON schedule_items(due_at_utc);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_type ON schedule_items(item_type);")

                        # Recurrence rules
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS recurrence_rules (
                                id TEXT PRIMARY KEY,
                                item_id TEXT NOT NULL,
                                rrule_string TEXT NOT NULL,
                                created_at TEXT NOT NULL,
                                FOREIGN KEY (item_id) REFERENCES schedule_items(id) ON DELETE CASCADE
                            );
                        """)

                        # Fired occurrences (duplicate fire prevention)
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS fired_occurrences (
                                execution_key TEXT PRIMARY KEY,
                                item_id TEXT NOT NULL,
                                occurrence_utc TEXT NOT NULL,
                                fired_at_utc TEXT NOT NULL,
                                status TEXT DEFAULT 'fired',
                                FOREIGN KEY (item_id) REFERENCES schedule_items(id) ON DELETE CASCADE
                            );
                        """)
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_fired_item ON fired_occurrences(item_id);")

                        # Audit log
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS audit_log (
                                id TEXT PRIMARY KEY,
                                item_id TEXT NOT NULL,
                                action TEXT NOT NULL,
                                details TEXT DEFAULT '{}',
                                actor TEXT DEFAULT 'user',
                                timestamp_utc TEXT NOT NULL
                            );
                        """)
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_item ON audit_log(item_id);")

                        # External sync metadata
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS sync_metadata (
                                item_id TEXT PRIMARY KEY,
                                external_provider TEXT NOT NULL,
                                external_event_id TEXT NOT NULL,
                                sync_status TEXT DEFAULT 'synced',
                                last_synced_at TEXT,
                                error_details TEXT,
                                FOREIGN KEY (item_id) REFERENCES schedule_items(id) ON DELETE CASCADE
                            );
                        """)

                        conn.execute(
                            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?);",
                            (1, datetime.now(timezone.utc).isoformat())
                        )
            finally:
                self._close_connection(conn)

    def _row_to_item(self, row: sqlite3.Row) -> ScheduleItem:
        return ScheduleItem.from_dict(dict(row))

    def create_item(self, item: ScheduleItem, audit_action: str = "created") -> ScheduleItem:
        """Persists a new schedule item atomically with audit logging."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    # Idempotency check
                    if item.idempotency_key:
                        existing = conn.execute(
                            "SELECT * FROM schedule_items WHERE idempotency_key = ?;",
                            (item.idempotency_key,)
                        ).fetchone()
                        if existing:
                            return self._row_to_item(existing)

                    d = item.to_dict()
                    conn.execute("""
                        INSERT INTO schedule_items (
                            id, item_type, title, description,
                            start_at_utc, due_at_utc, end_at_utc,
                            timezone, recurrence_rule, status, priority, time_precision,
                            location, participants, duration_minutes,
                            notification_sent, notification_sent_at, notification_delivered,
                            completed_at, cancelled_at, source, metadata,
                            idempotency_key, created_at, updated_at
                        ) VALUES (
                            ?, ?, ?, ?,
                            ?, ?, ?,
                            ?, ?, ?, ?, ?,
                            ?, ?, ?,
                            ?, ?, ?,
                            ?, ?, ?, ?,
                            ?, ?, ?
                        );
                    """, (
                        d["id"], d["item_type"], d["title"], d["description"],
                        d["start_at_utc"], d["due_at_utc"], d["end_at_utc"],
                        d["timezone"], d["recurrence_rule"], d["status"], d["priority"], d["time_precision"],
                        d["location"], json.dumps(d["participants"]), d["duration_minutes"],
                        1 if d["notification_sent"] else 0, d["notification_sent_at"], 1 if d["notification_delivered"] else 0,
                        d["completed_at"], d["cancelled_at"], d["source"], json.dumps(d["metadata"]),
                        d["idempotency_key"], d["created_at"], d["updated_at"]
                    ))

                    # Audit entry
                    audit_id = f"aud_{int(datetime.now().timestamp() * 1000)}"
                    conn.execute("""
                        INSERT INTO audit_log (id, item_id, action, details, actor, timestamp_utc)
                        VALUES (?, ?, ?, ?, ?, ?);
                    """, (
                        audit_id, item.id, audit_action,
                        json.dumps({"title": item.title, "type": item.item_type, "time": item.display_time()}),
                        "user", datetime.now(timezone.utc).isoformat()
                    ))
                return item
            finally:
                self._close_connection(conn)

    def get_item(self, item_id: str) -> Optional[ScheduleItem]:
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM schedule_items WHERE id = ?;", (item_id,)).fetchone()
                if row:
                    return self._row_to_item(row)
                return None
            finally:
                self._close_connection(conn)

    def update_item(self, item: ScheduleItem, audit_action: str = "edited", details: Optional[Dict[str, Any]] = None) -> ScheduleItem:
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    item.updated_at = datetime.now(timezone.utc)
                    d = item.to_dict()
                    conn.execute("""
                        UPDATE schedule_items SET
                            item_type = ?, title = ?, description = ?,
                            start_at_utc = ?, due_at_utc = ?, end_at_utc = ?,
                            timezone = ?, recurrence_rule = ?, status = ?, priority = ?, time_precision = ?,
                            location = ?, participants = ?, duration_minutes = ?,
                            notification_sent = ?, notification_sent_at = ?, notification_delivered = ?,
                            completed_at = ?, cancelled_at = ?, source = ?, metadata = ?,
                            updated_at = ?
                        WHERE id = ?;
                    """, (
                        d["item_type"], d["title"], d["description"],
                        d["start_at_utc"], d["due_at_utc"], d["end_at_utc"],
                        d["timezone"], d["recurrence_rule"], d["status"], d["priority"], d["time_precision"],
                        d["location"], json.dumps(d["participants"]), d["duration_minutes"],
                        1 if d["notification_sent"] else 0, d["notification_sent_at"], 1 if d["notification_delivered"] else 0,
                        d["completed_at"], d["cancelled_at"], d["source"], json.dumps(d["metadata"]),
                        d["updated_at"], d["id"]
                    ))

                    audit_id = f"aud_{int(datetime.now().timestamp() * 1000)}"
                    conn.execute("""
                        INSERT INTO audit_log (id, item_id, action, details, actor, timestamp_utc)
                        VALUES (?, ?, ?, ?, ?, ?);
                    """, (
                        audit_id, item.id, audit_action,
                        json.dumps(details or {"title": item.title, "status": item.status}),
                        "user", datetime.now(timezone.utc).isoformat()
                    ))
                return item
            finally:
                self._close_connection(conn)

    def cancel_item(self, item_id: str, reason: str = "") -> Optional[ScheduleItem]:
        """Soft-cancels an item."""
        item = self.get_item(item_id)
        if not item:
            return None
        item.status = ItemStatus.CANCELLED.value
        item.cancelled_at = datetime.now(timezone.utc)
        return self.update_item(item, audit_action="cancelled", details={"reason": reason})

    def complete_item(self, item_id: str) -> Optional[ScheduleItem]:
        """Marks an item as completed."""
        item = self.get_item(item_id)
        if not item:
            return None
        item.status = ItemStatus.COMPLETED.value
        item.completed_at = datetime.now(timezone.utc)
        return self.update_item(item, audit_action="completed")

    def reschedule_item(
        self,
        item_id: str,
        new_start_utc: datetime,
        new_end_utc: Optional[datetime] = None
    ) -> Optional[ScheduleItem]:
        """Reschedules an existing item without creating duplicates."""
        item = self.get_item(item_id)
        if not item:
            return None
        old_time = item.display_time()
        item.start_at_utc = new_start_utc
        item.end_at_utc = new_end_utc
        item.notification_sent = False
        item.notification_sent_at = None
        item.notification_delivered = False
        item.status = ItemStatus.ACTIVE.value
        return self.update_item(
            item,
            audit_action="rescheduled",
            details={"old_time": old_time, "new_time": item.display_time()}
        )

    def delete_item_hard(self, item_id: str) -> bool:
        """Physical deletion (when explicitly requested)."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("DELETE FROM schedule_items WHERE id = ?;", (item_id,))
                    return cur.rowcount > 0
            finally:
                self._close_connection(conn)

    def list_items(
        self,
        item_type: Optional[str] = None,
        status: Optional[str] = None,
        from_utc: Optional[datetime] = None,
        to_utc: Optional[datetime] = None,
        limit: int = 100
    ) -> List[ScheduleItem]:
        with self._lock:
            conn = self._get_connection()
            try:
                query = "SELECT * FROM schedule_items WHERE 1=1"
                params: List[Any] = []

                if item_type:
                    query += " AND item_type = ?"
                    params.append(item_type.upper())

                if status:
                    query += " AND status = ?"
                    params.append(status.lower())

                if from_utc:
                    query += " AND (COALESCE(start_at_utc, due_at_utc) >= ?)"
                    params.append(_format_iso_utc(from_utc))

                if to_utc:
                    query += " AND (COALESCE(start_at_utc, due_at_utc) <= ? AND COALESCE(start_at_utc, due_at_utc) IS NOT NULL)"
                    params.append(_format_iso_utc(to_utc))

                query += " ORDER BY COALESCE(start_at_utc, due_at_utc) ASC LIMIT ?;"
                params.append(limit)

                rows = conn.execute(query, params).fetchall()
                return [self._row_to_item(r) for r in rows]
            finally:
                self._close_connection(conn)

    def get_agenda(self, start_utc: datetime, end_utc: datetime) -> List[ScheduleItem]:
        """Returns all items falling within the time window sorted chronologically."""
        with self._lock:
            conn = self._get_connection()
            try:
                s_str = _format_iso_utc(start_utc)
                e_str = _format_iso_utc(end_utc)
                rows = conn.execute("""
                    SELECT * FROM schedule_items
                    WHERE status != 'cancelled'
                      AND (
                          (start_at_utc >= ? AND start_at_utc <= ?)
                          OR (due_at_utc >= ? AND due_at_utc <= ?)
                      )
                    ORDER BY COALESCE(start_at_utc, due_at_utc) ASC;
                """, (s_str, e_str, s_str, e_str)).fetchall()
                return [self._row_to_item(r) for r in rows]
            finally:
                self._close_connection(conn)

    def get_overdue_tasks(self, as_of_utc: Optional[datetime] = None) -> List[ScheduleItem]:
        """Tasks with due_at < now and status active."""
        now_dt = as_of_utc or datetime.now(timezone.utc)
        now_str = _format_iso_utc(now_dt)
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM schedule_items
                    WHERE status = 'active'
                      AND due_at_utc IS NOT NULL
                      AND due_at_utc < ?
                    ORDER BY due_at_utc ASC;
                """, (now_str,)).fetchall()
                return [self._row_to_item(r) for r in rows]
            finally:
                self._close_connection(conn)

    def get_upcoming_deadlines(self, limit: int = 10, as_of_utc: Optional[datetime] = None) -> List[ScheduleItem]:
        now_dt = as_of_utc or datetime.now(timezone.utc)
        now_str = _format_iso_utc(now_dt)
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM schedule_items
                    WHERE status = 'active'
                      AND due_at_utc IS NOT NULL
                      AND due_at_utc >= ?
                    ORDER BY due_at_utc ASC
                    LIMIT ?;
                """, (now_str, limit)).fetchall()
                return [self._row_to_item(r) for r in rows]
            finally:
                self._close_connection(conn)

    def search_items(self, query_text: str, status: Optional[str] = None) -> List[ScheduleItem]:
        """Fuzzy/substring search by title or description to match items for cancel/edit/complete."""
        q = query_text.strip().lower()
        if not q:
            return []
        with self._lock:
            conn = self._get_connection()
            try:
                # 1. Direct substring match
                sql = "SELECT * FROM schedule_items WHERE (LOWER(title) LIKE ? OR LOWER(description) LIKE ?)"
                params = [f"%{q}%", f"%{q}%"]
                if status:
                    sql += " AND status = ?"
                    params.append(status.lower())
                else:
                    sql += " AND status != 'cancelled'"
                sql += " ORDER BY updated_at DESC LIMIT 20;"
                rows = conn.execute(sql, params).fetchall()
                if rows:
                    return [self._row_to_item(r) for r in rows]

                # 2. Token keyword fallback (e.g. 'paying electric bill' -> 'electric', 'bill', 'pay')
                stop_words = {"the", "a", "an", "my", "to", "for", "about", "in", "on", "at", "of", "with", "is", "by"}
                raw_words = [w.strip() for w in q.split() if w.strip() and w.strip() not in stop_words]
                if not raw_words:
                    return []

                # Add simple de-inflected stems for common verbs
                tokens = []
                for w in raw_words:
                    tokens.append(w)
                    if w.endswith("ing") and len(w) > 4:
                        stem = w[:-3]
                        tokens.append(stem)
                        if stem.endswith("y"):
                            pass
                        elif not stem.endswith("e"):
                            tokens.append(stem + "e")

                # Search items matching any of the main keywords
                token_clauses = " OR ".join(["LOWER(title) LIKE ?"] * len(tokens))
                token_params = [f"%{t}%" for t in tokens]
                sql2 = f"SELECT * FROM schedule_items WHERE ({token_clauses})"
                if status:
                    sql2 += " AND status = ?"
                    token_params.append(status.lower())
                else:
                    sql2 += " AND status != 'cancelled'"
                sql2 += " ORDER BY updated_at DESC LIMIT 20;"
                rows2 = conn.execute(sql2, token_params).fetchall()
                return [self._row_to_item(r) for r in rows2]
            finally:
                self._close_connection(conn)

    # -----------------------------------------------------------------
    # DUPLICATE FIRING PREVENTION (Section 25)
    # Execution key: item_id + ':' + occurrence_utc
    # -----------------------------------------------------------------
    def record_fired_occurrence(self, item_id: str, occurrence_utc: str, status: str = "fired") -> bool:
        """
        Records a fired occurrence. Returns True if recorded, False if already fired.
        """
        execution_key = f"{item_id}:{occurrence_utc}"
        now_str = _format_iso_utc(datetime.now(timezone.utc))
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("""
                        INSERT INTO fired_occurrences (execution_key, item_id, occurrence_utc, fired_at_utc, status)
                        VALUES (?, ?, ?, ?, ?);
                    """, (execution_key, item_id, occurrence_utc, now_str, status))
                return True
            except sqlite3.IntegrityError:
                # Primary key violation -> already fired!
                return False
            finally:
                self._close_connection(conn)

    def has_occurrence_fired(self, item_id: str, occurrence_utc: str) -> bool:
        execution_key = f"{item_id}:{occurrence_utc}"
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute(
                    "SELECT 1 FROM fired_occurrences WHERE execution_key = ?;",
                    (execution_key,)
                ).fetchone()
                return row is not None
            finally:
                self._close_connection(conn)

    # -----------------------------------------------------------------
    # AUDIT LOG (Section 58)
    # -----------------------------------------------------------------
    def get_audit_log(self, item_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute(
                    "SELECT * FROM audit_log WHERE item_id = ? ORDER BY timestamp_utc ASC;",
                    (item_id,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                self._close_connection(conn)

    # -----------------------------------------------------------------
    # SYNC METADATA (Section 39)
    # -----------------------------------------------------------------
    def save_sync_metadata(self, item_id: str, provider: str, external_id: str, status: str = "synced", error: str = ""):
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    now_str = datetime.now(timezone.utc).isoformat()
                    conn.execute("""
                        INSERT INTO sync_metadata (item_id, external_provider, external_event_id, sync_status, last_synced_at, error_details)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(item_id) DO UPDATE SET
                            external_provider = excluded.external_provider,
                            external_event_id = excluded.external_event_id,
                            sync_status = excluded.sync_status,
                            last_synced_at = excluded.last_synced_at,
                            error_details = excluded.error_details;
                    """, (item_id, provider, external_id, status, now_str, error))
            finally:
                self._close_connection(conn)

    def get_sync_metadata(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM sync_metadata WHERE item_id = ?;", (item_id,)).fetchone()
                return dict(row) if row else None
            finally:
                self._close_connection(conn)
