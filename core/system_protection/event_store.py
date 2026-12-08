"""
NEXUS Shield Phase 2: Local Persistent Security Event Store.

Provides:
- SQLite persistent storage at data/shield_events.db
- Thread-safe event insertion and deduplication via deterministic fingerprint
- Bounded retention enforcement (<= 30 days, <= 10,000 events)
- Filtered query support (type, severity, since, clamped limit <= 200)
- Burst detection support for repeated failed logins
"""

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .events import SecurityEvent, EventType, EventSeverity
from .models import _format_iso_utc

logger = logging.getLogger("nexus.shield.event_store")

DEFAULT_DB_PATH = Path("data") / "shield_events.db"
DEFAULT_MAX_RETENTION_DAYS = 30
DEFAULT_MAX_RETENTION_EVENTS = 10000


class ShieldEventStore:
    """Thread-safe SQLite persistent store for NEXUS Shield security events."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        max_retention_days: int = DEFAULT_MAX_RETENTION_DAYS,
        max_retention_events: int = DEFAULT_MAX_RETENTION_EVENTS,
    ):
        from core.config.test_isolation import is_test_mode, resolve_test_contained_path
        if db_path is None or db_path == DEFAULT_DB_PATH:
            if is_test_mode():
                if os.environ.get("NEXUS_SHIELD_DIR", "").strip():
                    shield_root = resolve_test_contained_path("shield", "NEXUS_SHIELD_DIR", is_dir=True)
                    self.db_path = shield_root / "shield_events.db"
                elif os.environ.get("NEXUS_SHIELD_EVENTS_DB", "").strip():
                    raw_val = os.environ["NEXUS_SHIELD_EVENTS_DB"].strip()
                    resolved = resolve_test_contained_path(
                        os.path.join("shield", "shield_events.db"),
                        "NEXUS_SHIELD_EVENTS_DB",
                        is_dir=not raw_val.endswith(".db"),
                    )
                    self.db_path = resolved if str(resolved).endswith(".db") else resolved / "shield_events.db"
                else:
                    self.db_path = resolve_test_contained_path(os.path.join("shield", "shield_events.db"))
            else:
                shield_dir = os.environ.get("NEXUS_SHIELD_DIR") or os.environ.get("NEXUS_SHIELD_EVENTS_DB")
                if shield_dir:
                    self.db_path = Path(shield_dir) if str(shield_dir).endswith(".db") else Path(shield_dir) / "shield_events.db"
                else:
                    self.db_path = Path(DEFAULT_DB_PATH)
        else:
            self.db_path = Path(db_path)

        self.max_retention_days = max_retention_days
        self.max_retention_events = max_retention_events
        self._lock = threading.Lock()

        # Ensure directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            detect_types=sqlite3.PARSE_DECLTYPES,
            check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("""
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
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_shield_evt_ts ON shield_events(timestamp_utc DESC);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_shield_evt_type ON shield_events(event_type);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_shield_evt_sev ON shield_events(severity);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_shield_evt_fp ON shield_events(fingerprint);")
            finally:
                conn.close()

    def record_event(self, event: SecurityEvent) -> bool:
        """
        Records a security event.
        Returns True if the event was newly recorded.
        Returns False if the event was dropped as a duplicate.
        """
        fp = event.generate_fingerprint()
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""
        ts_iso = _format_iso_utc(event.timestamp_utc) or now_iso

        meta_str = json.dumps(event.metadata or {})
        evid_str = json.dumps(event.evidence or {})

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("""
                        INSERT OR IGNORE INTO shield_events (
                            id, event_type, timestamp_utc, source, severity,
                            title, description, subject, metadata_json,
                            evidence_json, fingerprint, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        event.id,
                        event.event_type,
                        ts_iso,
                        event.source,
                        event.severity,
                        event.title,
                        event.description,
                        event.subject,
                        meta_str,
                        evid_str,
                        fp,
                        now_iso
                    ))
                    is_inserted = (cur.rowcount > 0)
                    if is_inserted:
                        # Auto-prune on insert every so often
                        self._enforce_retention_locked(conn)
                    return is_inserted
            except Exception as e:
                logger.error(f"Failed to record security event {event.id}: {e}", exc_info=True)
                return False
            finally:
                conn.close()

    def get_events(
        self,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        since: Optional[str] = None,
        limit: int = 50,
        subject: Optional[str] = None,
        subject_id: Optional[str] = None,
    ) -> List[SecurityEvent]:
        """
        Retrieves security events with optional filtering.
        Limit is strictly clamped to [1, 200].
        """
        clamped_limit = max(1, min(200, limit))
        clauses = []
        params: List[Any] = []

        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if severity:
            clauses.append("severity = ?")
            params.append(severity.upper())
        if since:
            clauses.append("timestamp_utc >= ?")
            params.append(since)
        subj_filter = subject or subject_id
        if subj_filter:
            clauses.append("(subject LIKE ? OR metadata_json LIKE ?)")
            params.append(f"%{subj_filter}%")
            params.append(f"%{subj_filter}%")

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        query = f"""
            SELECT id, event_type, timestamp_utc, source, severity,
                   title, description, subject, metadata_json, evidence_json
            FROM shield_events
            {where_sql}
            ORDER BY timestamp_utc DESC
            LIMIT ?
        """
        params.append(clamped_limit)

        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute(query, params).fetchall()
                events = []
                for r in rows:
                    try:
                        meta = json.loads(r["metadata_json"])
                    except Exception:
                        meta = {}
                    try:
                        evid = json.loads(r["evidence_json"])
                    except Exception:
                        evid = {}

                    events.append(SecurityEvent.from_dict({
                        "id": r["id"],
                        "event_type": r["event_type"],
                        "timestamp_utc": r["timestamp_utc"],
                        "source": r["source"],
                        "severity": r["severity"],
                        "title": r["title"],
                        "description": r["description"],
                        "subject": r["subject"],
                        "metadata": meta,
                        "evidence": evid,
                    }))
                return events
            finally:
                conn.close()

    def get_recent_events(self, limit: int = 20) -> List[SecurityEvent]:
        """Convenience method for recent activity feed."""
        return self.get_events(limit=limit)

    def get_event_count_24h(self) -> int:
        """Counts total events recorded in the last 24 hours."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM shield_events WHERE timestamp_utc >= ?",
                    (cutoff,)
                ).fetchone()
                return int(row["cnt"]) if row else 0
            finally:
                conn.close()

    def get_last_event_time(self) -> Optional[str]:
        """Returns ISO-8601 UTC timestamp of the most recent recorded event."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute(
                    "SELECT timestamp_utc FROM shield_events ORDER BY timestamp_utc DESC LIMIT 1"
                ).fetchone()
                return str(row["timestamp_utc"]) if row else None
            finally:
                conn.close()

    def get_recent_failed_logins(self, account: Optional[str] = None, window_minutes: int = 5) -> int:
        """
        Returns number of LOGIN_FAILURE events in the last window_minutes.
        Used for burst detection (Section 21).
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            conn = self._get_connection()
            try:
                if account:
                    row = conn.execute(
                        """
                        SELECT COUNT(*) as cnt FROM shield_events
                        WHERE event_type = ? AND timestamp_utc >= ? AND subject = ?
                        """,
                        (EventType.LOGIN_FAILURE, cutoff, account)
                    ).fetchone()
                else:
                    row = conn.execute(
                        """
                        SELECT COUNT(*) as cnt FROM shield_events
                        WHERE event_type = ? AND timestamp_utc >= ?
                        """,
                        (EventType.LOGIN_FAILURE, cutoff)
                    ).fetchone()
                return int(row["cnt"]) if row else 0
            finally:
                conn.close()

    def prune_events(self, max_age_days: Optional[int] = None, max_events: Optional[int] = None) -> int:
        """Public method to manually trigger retention pruning."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    days = max_age_days if max_age_days is not None else self.max_retention_days
                    max_ev = max_events if max_events is not None else self.max_retention_events
                    cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    deleted_count = 0
                    cur = conn.execute("DELETE FROM shield_events WHERE timestamp_utc < ?", (cutoff_date,))
                    deleted_count += cur.rowcount
                    count_row = conn.execute("SELECT COUNT(*) as cnt FROM shield_events").fetchone()
                    total_count = int(count_row["cnt"]) if count_row else 0
                    if total_count > max_ev:
                        excess = total_count - max_ev
                        cur2 = conn.execute("""
                            DELETE FROM shield_events WHERE id IN (
                                SELECT id FROM shield_events ORDER BY timestamp_utc ASC LIMIT ?
                            )
                        """, (excess,))
                        deleted_count += cur2.rowcount
                    return deleted_count
            finally:
                conn.close()

    def _enforce_retention_locked(self, conn: sqlite3.Connection) -> int:
        """Prunes events older than max_retention_days or exceeding max_retention_events."""
        cutoff_date = (datetime.now(timezone.utc) - timedelta(days=self.max_retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        deleted_count = 0

        # 1. Age-based pruning
        cur = conn.execute("DELETE FROM shield_events WHERE timestamp_utc < ?", (cutoff_date,))
        deleted_count += cur.rowcount

        # 2. Count-based pruning (keep newest max_retention_events)
        count_row = conn.execute("SELECT COUNT(*) as cnt FROM shield_events").fetchone()
        total_count = int(count_row["cnt"]) if count_row else 0
        if total_count > self.max_retention_events:
            excess = total_count - self.max_retention_events
            cur2 = conn.execute("""
                DELETE FROM shield_events WHERE id IN (
                    SELECT id FROM shield_events ORDER BY timestamp_utc ASC LIMIT ?
                )
            """, (excess,))
            deleted_count += cur2.rowcount

        return deleted_count

    def clear_for_test(self) -> None:
        """Safely clears event table in unit tests."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("DELETE FROM shield_events")
            finally:
                conn.close()

    def close(self) -> None:
        """No-op cleanup method for unit test harnesses."""
        pass


# Global Singleton Event Store
shield_event_store = ShieldEventStore()
