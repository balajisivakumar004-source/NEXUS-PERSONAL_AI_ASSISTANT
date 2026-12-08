"""
NEXUS Shield Phase 3: Threat, Signal & Alert Persistence Store.

Provides thread-safe SQLite persistence for:
- Threat Assessments (active, acknowledged, resolved, expired)
- Security Signals
- Security Alerts with stable deduplication keys
- Incremental processing checkpoints
- Time-bounded expiration and 30-day retention pruning

Operates on data/shield_threats.db in complete isolation from scheduling/history DBs.
"""

from datetime import datetime, timezone, timedelta
import os
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple

from .models import _format_iso_utc, _redact_user_path
from .threat_models import (
    SecuritySignal,
    ThreatAssessment,
    SecurityAlert,
    ThreatLevel,
    ThreatStatus,
    ThreatConfidence,
)

logger = logging.getLogger("nexus.shield.threat_store")

DEFAULT_THREAT_DB_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "shield_threats.db"


class ThreatStore:
    """Thread-safe SQLite store for threat assessments, signals, and security alerts."""

    def __init__(self, db_path: Optional[Any] = None):
        from core.config.test_isolation import is_test_mode, resolve_test_contained_path
        if db_path:
            self.db_path = Path(db_path)
        elif is_test_mode():
            if os.environ.get("NEXUS_SHIELD_DIR", "").strip():
                shield_root = resolve_test_contained_path("shield", "NEXUS_SHIELD_DIR", is_dir=True)
                self.db_path = shield_root / "shield_threats.db"
            elif os.environ.get("NEXUS_SHIELD_THREATS_DB", "").strip():
                raw_val = os.environ["NEXUS_SHIELD_THREATS_DB"].strip()
                resolved = resolve_test_contained_path(
                    os.path.join("shield", "shield_threats.db"),
                    "NEXUS_SHIELD_THREATS_DB",
                    is_dir=not raw_val.endswith(".db"),
                )
                self.db_path = resolved if str(resolved).endswith(".db") else resolved / "shield_threats.db"
            else:
                self.db_path = resolve_test_contained_path(os.path.join("shield", "shield_threats.db"))
        else:
            shield_dir = os.environ.get("NEXUS_SHIELD_DIR") or os.environ.get("NEXUS_SHIELD_THREATS_DB")
            if shield_dir:
                self.db_path = Path(shield_dir) if str(shield_dir).endswith(".db") else Path(shield_dir) / "shield_threats.db"
            else:
                self.db_path = DEFAULT_THREAT_DB_PATH
        self._lock = threading.Lock()
        self._ensure_db_dir()
        self._init_schema()

    def _ensure_db_dir(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    # 1. Threat Assessments Table
                    conn.execute("""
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
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_threat_subject ON threat_assessments(subject_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_threat_level ON threat_assessments(level);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_threat_status ON threat_assessments(status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_threat_updated ON threat_assessments(updated_at_utc DESC);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_threat_score ON threat_assessments(score DESC);")

                    # 2. Security Signals Table
                    conn.execute("""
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
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_sig_subject ON security_signals(subject_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_sig_ts ON security_signals(timestamp_utc DESC);")

                    # 3. Assessment-Signal Links (Many-to-Many)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS assessment_signals (
                            assessment_id TEXT NOT NULL,
                            signal_id TEXT NOT NULL,
                            PRIMARY KEY (assessment_id, signal_id),
                            FOREIGN KEY (assessment_id) REFERENCES threat_assessments(id) ON DELETE CASCADE,
                            FOREIGN KEY (signal_id) REFERENCES security_signals(id) ON DELETE CASCADE
                        );
                    """)

                    # 4. Security Alerts Table
                    conn.execute("""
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
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_key ON security_alerts(alert_key);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_created ON security_alerts(created_at_utc DESC);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_ack ON security_alerts(acknowledged);")

                    # 5. Checkpoints Table (for restart-safe incremental processing)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS threat_checkpoints (
                            key TEXT PRIMARY KEY,
                            value TEXT NOT NULL,
                            updated_at_utc TEXT NOT NULL
                        );
                    """)

                    # Backward-compatible migrations for existing databases
                    try:
                        conn.execute("ALTER TABLE threat_assessments ADD COLUMN evidence_semantic TEXT NOT NULL DEFAULT 'SUSPICIOUS_INDICATOR';")
                    except Exception:
                        pass
                    try:
                        conn.execute("ALTER TABLE security_alerts ADD COLUMN category TEXT NOT NULL DEFAULT 'SECURITY_THREAT_ALERT';")
                    except Exception:
                        pass
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 1. CHECKPOINT MANAGEMENT (Section 30, 31)
    # -------------------------------------------------------------------------
    def get_checkpoint(self, key: str) -> Optional[str]:
        """Retrieves checkpoint value (e.g., last_processed_event_id)."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT value FROM threat_checkpoints WHERE key = ?", (key,)).fetchone()
                return str(row["value"]) if row else None
            finally:
                conn.close()

    def set_checkpoint(self, key: str, value: str) -> None:
        """Saves incremental checkpoint to prevent duplicate event processing on restart."""
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("""
                        INSERT INTO threat_checkpoints (key, value, updated_at_utc)
                        VALUES (?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at_utc = excluded.updated_at_utc
                    """, (key, str(value), now_iso))
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 2. THREAT ASSESSMENTS
    # -------------------------------------------------------------------------
    def save_assessment(self, assessment: ThreatAssessment) -> None:
        """Upserts a threat assessment along with its linked security signals."""
        c_at_iso = _format_iso_utc(assessment.created_at_utc) or ""
        u_at_iso = _format_iso_utc(assessment.updated_at_utc) or ""
        reasons_json = json.dumps(assessment.reasons or [])
        evidence_json = json.dumps(assessment.evidence_event_ids or [])

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    # Upsert assessment
                    conn.execute("""
                        INSERT INTO threat_assessments (
                            id, created_at_utc, updated_at_utc, subject_type,
                            subject_id, subject_label, score, level, confidence,
                            summary, reasons_json, evidence_event_ids_json, status,
                            evidence_semantic
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            updated_at_utc = excluded.updated_at_utc,
                            score = excluded.score,
                            level = excluded.level,
                            confidence = excluded.confidence,
                            summary = excluded.summary,
                            reasons_json = excluded.reasons_json,
                            evidence_event_ids_json = excluded.evidence_event_ids_json,
                            status = excluded.status,
                            evidence_semantic = excluded.evidence_semantic
                    """, (
                        assessment.id,
                        c_at_iso,
                        u_at_iso,
                        assessment.subject_type,
                        assessment.subject_id,
                        assessment.subject_label,
                        assessment.score,
                        assessment.level,
                        assessment.confidence,
                        assessment.summary,
                        reasons_json,
                        evidence_json,
                        assessment.status,
                        getattr(assessment, "evidence_semantic", "SUSPICIOUS_INDICATOR")
                    ))

                    # Insert signals and link
                    for sig in assessment.signals:
                        sig_ts_iso = _format_iso_utc(sig.timestamp_utc) or ""
                        sig_meta_json = json.dumps(sig.metadata or {})
                        sig_ev_json = json.dumps(sig.evidence_event_ids or [])

                        conn.execute("""
                            INSERT OR IGNORE INTO security_signals (
                                id, signal_type, timestamp_utc, severity,
                                weight, subject_type, subject_id, description,
                                evidence_event_ids_json, metadata_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """, (
                            sig.id,
                            sig.signal_type,
                            sig_ts_iso,
                            sig.severity,
                            sig.weight,
                            sig.subject_type,
                            sig.subject_id,
                            sig.description,
                            sig_ev_json,
                            sig_meta_json
                        ))

                        conn.execute("""
                            INSERT OR IGNORE INTO assessment_signals (assessment_id, signal_id)
                            VALUES (?, ?)
                        """, (assessment.id, sig.id))
            finally:
                conn.close()

    def get_assessment(self, assessment_id: str) -> Optional[ThreatAssessment]:
        """Retrieves a single threat assessment by ID including all linked signals."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM threat_assessments WHERE id = ?", (assessment_id,)).fetchone()
                if not row:
                    return None
                return self._row_to_assessment(row, conn)
            finally:
                conn.close()

    def get_assessment_by_subject(self, subject_type: str, subject_id: str) -> Optional[ThreatAssessment]:
        """Looks up active assessment by subject entity."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("""
                    SELECT * FROM threat_assessments
                    WHERE subject_type = ? AND subject_id = ? AND status = ?
                    ORDER BY updated_at_utc DESC LIMIT 1
                """, (subject_type, subject_id, ThreatStatus.ACTIVE)).fetchone()
                if not row:
                    return None
                return self._row_to_assessment(row, conn)
            finally:
                conn.close()

    def get_assessments(
        self,
        status: Optional[str] = None,
        level: Optional[str] = None,
        limit: int = 50
    ) -> List[ThreatAssessment]:
        """Retrieves threat assessments matching filters, clamped <= 200."""
        clamped_limit = max(1, min(200, int(limit)))
        query = "SELECT * FROM threat_assessments"
        params: List[Any] = []
        conds: List[str] = []

        if status:
            conds.append("status = ?")
            params.append(status.upper())
        if level:
            conds.append("level = ?")
            params.append(level.upper())

        if conds:
            query += " WHERE " + " AND ".join(conds)

        query += " ORDER BY score DESC, updated_at_utc DESC LIMIT ?"
        params.append(clamped_limit)

        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute(query, params).fetchall()
                return [self._row_to_assessment(r, conn) for r in rows]
            finally:
                conn.close()

    def get_active_threats(self, limit: int = 50) -> List[ThreatAssessment]:
        """Convenience query for active assessments sorted by highest risk score."""
        return self.get_assessments(status=ThreatStatus.ACTIVE, limit=limit)

    def _row_to_assessment(self, row: sqlite3.Row, conn: sqlite3.Connection) -> ThreatAssessment:
        """Hydrates a ThreatAssessment dataclass from database row."""
        # Load linked signals
        sig_rows = conn.execute("""
            SELECT s.* FROM security_signals s
            INNER JOIN assessment_signals a ON s.id = a.signal_id
            WHERE a.assessment_id = ?
            ORDER BY s.timestamp_utc DESC
        """, (row["id"],)).fetchall()

        signals = []
        for sr in sig_rows:
            try:
                ts = datetime.fromisoformat(sr["timestamp_utc"].replace("Z", "+00:00"))
            except Exception:
                ts = datetime.now(timezone.utc)
            signals.append(SecuritySignal(
                id=sr["id"],
                signal_type=sr["signal_type"],
                timestamp_utc=ts,
                severity=sr["severity"],
                weight=sr["weight"],
                subject_type=sr["subject_type"],
                subject_id=sr["subject_id"],
                description=sr["description"],
                evidence_event_ids=json.loads(sr["evidence_event_ids_json"] or "[]"),
                metadata=json.loads(sr["metadata_json"] or "{}"),
            ))

        try:
            c_at = datetime.fromisoformat(row["created_at_utc"].replace("Z", "+00:00"))
        except Exception:
            c_at = datetime.now(timezone.utc)
        try:
            u_at = datetime.fromisoformat(row["updated_at_utc"].replace("Z", "+00:00"))
        except Exception:
            u_at = datetime.now(timezone.utc)

        ev_sem = "SUSPICIOUS_INDICATOR"
        try:
            if "evidence_semantic" in row.keys() and row["evidence_semantic"]:
                ev_sem = row["evidence_semantic"]
        except Exception:
            pass

        return ThreatAssessment(
            id=row["id"],
            created_at_utc=c_at,
            updated_at_utc=u_at,
            subject_type=row["subject_type"],
            subject_id=row["subject_id"],
            subject_label=row["subject_label"],
            score=int(row["score"]),
            level=row["level"],
            signals=signals,
            evidence_event_ids=json.loads(row["evidence_event_ids_json"] or "[]"),
            confidence=row["confidence"],
            summary=row["summary"],
            reasons=json.loads(row["reasons_json"] or "[]"),
            status=row["status"],
            evidence_semantic=ev_sem,
        )

    # -------------------------------------------------------------------------
    # 3. SECURITY ALERTS (Section 17, 18)
    # -------------------------------------------------------------------------
    def save_alert(self, alert: SecurityAlert) -> bool:
        """
        Saves a SecurityAlert with unique alert_key deduplication.
        Returns True if newly inserted, False if dropped as duplicate.
        """
        c_at_iso = _format_iso_utc(alert.created_at_utc) or ""
        ev_json = json.dumps(alert.evidence_summary or {})

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("""
                        INSERT OR IGNORE INTO security_alerts (
                            id, assessment_id, alert_key, level, title,
                            message, created_at_utc, acknowledged,
                            dispatched_notification, category, evidence_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """, (
                        alert.id,
                        alert.assessment_id,
                        alert.alert_key,
                        alert.level,
                        alert.title,
                        alert.message,
                        c_at_iso,
                        1 if alert.dispatched_notification else 0,
                        getattr(alert, "category", "SECURITY_THREAT_ALERT"),
                        ev_json
                    ))
                    return cur.rowcount > 0
            except Exception as e:
                logger.error(f"Failed to record security alert {alert.id}: {e}", exc_info=True)
                return False
            finally:
                conn.close()

    def get_alerts(self, acknowledged: Optional[bool] = None, limit: int = 50) -> List[SecurityAlert]:
        """Retrieves stored security alerts."""
        clamped_limit = max(1, min(200, int(limit)))
        query = "SELECT * FROM security_alerts"
        params: List[Any] = []

        if acknowledged is not None:
            query += " WHERE acknowledged = ?"
            params.append(1 if acknowledged else 0)

        query += " ORDER BY created_at_utc DESC LIMIT ?"
        params.append(clamped_limit)

        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute(query, params).fetchall()
                alerts = []
                for r in rows:
                    try:
                        c_at = datetime.fromisoformat(r["created_at_utc"].replace("Z", "+00:00"))
                    except Exception:
                        c_at = datetime.now(timezone.utc)
                    ack_at = None
                    if r["acknowledged_at_utc"]:
                        try:
                            ack_at = datetime.fromisoformat(r["acknowledged_at_utc"].replace("Z", "+00:00"))
                        except Exception:
                            pass
                    alert_cat = "SECURITY_THREAT_ALERT"
                    try:
                        if "category" in r.keys() and r["category"]:
                            alert_cat = r["category"]
                    except Exception:
                        pass
                    alerts.append(SecurityAlert(
                        id=r["id"],
                        assessment_id=r["assessment_id"],
                        alert_key=r["alert_key"],
                        level=r["level"],
                        title=r["title"],
                        message=r["message"],
                        created_at_utc=c_at,
                        acknowledged=bool(r["acknowledged"]),
                        acknowledged_at_utc=ack_at,
                        dispatched_notification=bool(r["dispatched_notification"]),
                        category=alert_cat,
                        evidence_summary=json.loads(r["evidence_json"] or "{}"),
                    ))
                return alerts
            finally:
                conn.close()

    def acknowledge_alert(self, alert_id: str) -> bool:
        """
        Marks an alert as acknowledged by user in UI.
        Non-remediating: strictly updates database status.
        """
        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("""
                        UPDATE security_alerts
                        SET acknowledged = 1, acknowledged_at_utc = ?
                        WHERE id = ? AND acknowledged = 0
                    """, (now_iso, alert_id))
                    return cur.rowcount > 0
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 4. RISK SUMMARY & HEALTH STATS (Section 35)
    # -------------------------------------------------------------------------
    def get_risk_summary(self) -> Dict[str, Any]:
        """Generates executive summary of active threats and alerts."""
        with self._lock:
            conn = self._get_connection()
            try:
                # Active assessments count and highest score
                row_act = conn.execute("""
                    SELECT COUNT(*) as total_active,
                           COALESCE(MAX(score), 0) as max_score,
                           SUM(CASE WHEN level = 'HIGH' THEN 1 ELSE 0 END) as high_count,
                           SUM(CASE WHEN level = 'CRITICAL' THEN 1 ELSE 0 END) as crit_count
                    FROM threat_assessments
                    WHERE status = ?
                """, (ThreatStatus.ACTIVE,)).fetchone()

                total_active = int(row_act["total_active"]) if row_act else 0
                max_score = int(row_act["max_score"]) if row_act else 0
                high_count = int(row_act["high_count"] or 0) if row_act else 0
                crit_count = int(row_act["crit_count"] or 0) if row_act else 0

                overall_level = ThreatLevel.from_score(max_score)

                # Recent unacknowledged alerts
                alert_rows = conn.execute("""
                    SELECT id, level, title, message, created_at_utc
                    FROM security_alerts
                    WHERE acknowledged = 0
                    ORDER BY created_at_utc DESC LIMIT 5
                """).fetchall()

                alerts = [{
                    "id": ar["id"],
                    "level": ar["level"],
                    "title": ar["title"],
                    "message": ar["message"],
                    "created_at_utc": ar["created_at_utc"]
                } for ar in alert_rows]

                return {
                    "overall_risk": overall_level,
                    "highest_score": max_score,
                    "active_assessments": total_active,
                    "high_risk_count": high_count,
                    "critical_count": crit_count,
                    "active_alerts_count": len(alerts),
                    "recent_alerts": alerts,
                }
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 5. EXPIRATION & RETENTION PRUNING (Section 16, 52)
    # -------------------------------------------------------------------------
    def prune_and_expire(self, now: Optional[datetime] = None) -> Dict[str, int]:
        """
        Expires inactive assessments based on level:
        - INFO / LOW: 24h
        - MEDIUM: 72h
        - HIGH / CRITICAL: 7 days
        Prunes resolved/expired records older than 30 days.
        """
        curr = now or datetime.now(timezone.utc)
        if curr.tzinfo is None:
            curr = curr.replace(tzinfo=timezone.utc)

        iso_24h = _format_iso_utc(curr - timedelta(hours=24)) or ""
        iso_72h = _format_iso_utc(curr - timedelta(hours=72)) or ""
        iso_7d = _format_iso_utc(curr - timedelta(days=7)) or ""
        iso_30d = _format_iso_utc(curr - timedelta(days=30)) or ""

        expired_count = 0
        pruned_count = 0

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    # 1. Expire INFO / LOW past 24h
                    c1 = conn.execute("""
                        UPDATE threat_assessments
                        SET status = ?
                        WHERE status = ? AND level IN ('INFO', 'LOW') AND updated_at_utc < ?
                    """, (ThreatStatus.EXPIRED, ThreatStatus.ACTIVE, iso_24h))
                    expired_count += c1.rowcount

                    # 2. Expire MEDIUM past 72h
                    c2 = conn.execute("""
                        UPDATE threat_assessments
                        SET status = ?
                        WHERE status = ? AND level = 'MEDIUM' AND updated_at_utc < ?
                    """, (ThreatStatus.EXPIRED, ThreatStatus.ACTIVE, iso_72h))
                    expired_count += c2.rowcount

                    # 3. Expire HIGH past 7d
                    c3 = conn.execute("""
                        UPDATE threat_assessments
                        SET status = ?
                        WHERE status = ? AND level IN ('HIGH', 'CRITICAL') AND updated_at_utc < ?
                    """, (ThreatStatus.EXPIRED, ThreatStatus.ACTIVE, iso_7d))
                    expired_count += c3.rowcount

                    # 4. Prune EXPIRED or RESOLVED assessments older than 30 days
                    c4 = conn.execute("""
                        DELETE FROM threat_assessments
                        WHERE status IN (?, ?) AND updated_at_utc < ?
                    """, (ThreatStatus.EXPIRED, ThreatStatus.RESOLVED, iso_30d))
                    pruned_count += c4.rowcount

                    # 5. Prune old alerts older than 30 days
                    c5 = conn.execute("DELETE FROM security_alerts WHERE created_at_utc < ?", (iso_30d,))
                    pruned_count += c5.rowcount

                return {"expired": expired_count, "pruned": pruned_count}
            finally:
                conn.close()

    def close(self) -> None:
        """No-op cleanup method for unit test harnesses."""
        pass
