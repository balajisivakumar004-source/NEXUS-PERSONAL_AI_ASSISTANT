"""
NEXUS Shield Phase 4: Persistent Action, Policy, Audit, and Trust Store.

Thread-safe SQLite store located at data/shield_actions.db.
Provides persistent storage and ACID transactions for:
- Security policies
- Defensive action requests
- Immutable append-only audit log
- Trusted items & false-positive suppressions
"""

from __future__ import annotations
import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from .policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    ActionAuditEntry,
    TrustedItem,
    ChallengeToken,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    TrustScope,
    is_valid_transition,
    _to_iso,
    _from_iso,
    _iso_now,
)

logger = logging.getLogger("nexus.shield.action_store")


class ShieldActionStore:
    """Thread-safe SQLite store for Phase 4 policies, actions, and audit logs."""

    DEFAULT_DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data",
        "shield_actions.db"
    )

    def __init__(self, db_path: Optional[str] = None):
        from core.config.test_isolation import is_test_mode, resolve_test_contained_path
        if db_path:
            self.db_path = db_path
        elif is_test_mode():
            if os.environ.get("NEXUS_SHIELD_DIR", "").strip():
                shield_root = resolve_test_contained_path("shield", "NEXUS_SHIELD_DIR", is_dir=True)
                self.db_path = str(shield_root / "shield_actions.db")
            elif os.environ.get("NEXUS_SHIELD_ACTIONS_DB", "").strip():
                raw_val = os.environ["NEXUS_SHIELD_ACTIONS_DB"].strip()
                resolved = resolve_test_contained_path(
                    os.path.join("shield", "shield_actions.db"),
                    "NEXUS_SHIELD_ACTIONS_DB",
                    is_dir=not raw_val.endswith(".db"),
                )
                self.db_path = str(resolved if str(resolved).endswith(".db") else resolved / "shield_actions.db")
            else:
                self.db_path = str(resolve_test_contained_path(os.path.join("shield", "shield_actions.db")))
        else:
            shield_dir = os.environ.get("NEXUS_SHIELD_DIR") or os.environ.get("NEXUS_SHIELD_ACTIONS_DB")
            if shield_dir:
                self.db_path = shield_dir if shield_dir.endswith(".db") else os.path.join(shield_dir, "shield_actions.db")
            else:
                self.db_path = self.DEFAULT_DB_PATH
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()
        self._seed_default_policies()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                # 1. Policies Table
                conn.execute("""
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
                """)

                # 2. Defensive Action Requests Table
                conn.execute("""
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
                        error TEXT
                    );
                """)

                # Check and apply migrations for action_requests columns
                act_rows = conn.execute("PRAGMA table_info(action_requests)").fetchall()
                act_cols = [c[1] for c in act_rows]
                if "challenge_id" not in act_cols:
                    conn.execute("ALTER TABLE action_requests ADD COLUMN challenge_id TEXT")
                if "action_mode" not in act_cols:
                    conn.execute("ALTER TABLE action_requests ADD COLUMN action_mode TEXT DEFAULT 'dry_run'")
                if "evidence_hash" not in act_cols:
                    conn.execute("ALTER TABLE action_requests ADD COLUMN evidence_hash TEXT")

                # 3. Action Audit Log Table (Append-only Hash-Chained Ledger)
                conn.execute("""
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
                """)

                # Check and apply migrations for hash-chaining columns
                col_rows = conn.execute("PRAGMA table_info(action_audit_log)").fetchall()
                col_names = [c[1] for c in col_rows]
                if "previous_hash" not in col_names:
                    conn.execute("ALTER TABLE action_audit_log ADD COLUMN previous_hash TEXT NOT NULL DEFAULT 'GENESIS'")
                if "entry_hash" not in col_names:
                    conn.execute("ALTER TABLE action_audit_log ADD COLUMN entry_hash TEXT NOT NULL DEFAULT ''")

                # 4. Cryptographic Approval Challenges Table (Sub-Phase 2.5)
                conn.execute("""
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
                """)

                # 5. Trusted Items Table (False-Positive Suppressions & USB trust)
                conn.execute("""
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
                """)

                # Indexes
                conn.execute("CREATE INDEX IF NOT EXISTS idx_action_status ON action_requests(status);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_action_assessment ON action_requests(assessment_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_action_key ON action_requests(action_key);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_action_id ON action_audit_log(action_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON action_audit_log(timestamp_utc);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_trusted_ident ON trusted_items(identifier, item_type);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_chal_action ON approval_challenges(action_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_chal_token_hash ON approval_challenges(token_hash);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_chal_session ON approval_challenges(session_id);")

                conn.commit()
            finally:
                conn.close()

    def _seed_default_policies(self) -> None:
        """Seeds predefined Phase 4 defensive policies if not already present."""
        defaults = [
            SecurityPolicy(
                id="policy_defender_scan",
                name="Defender Scan Recommendation",
                enabled=True,  # Asks user, not automatic
                trigger_type="threat_assessment",
                minimum_level="HIGH",
                minimum_confidence="MEDIUM",
                required_signals=["UNSIGNED_PROCESS", "TEMP_PATH_EXECUTION"],
                allowed_action=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                cooldown_seconds=600,
                max_actions_per_hour=6,
                created_at_utc=_iso_now(),
                updated_at_utc=_iso_now(),
                metadata={"description": "Recommends a Microsoft Defender scan when high-risk executable activity is detected."}
            ),
            SecurityPolicy(
                id="policy_unauthorized_access",
                name="Unauthorized Access Protection",
                enabled=False,  # Section 14: Default disabled
                trigger_type="threat_assessment",
                minimum_level="HIGH",
                minimum_confidence="HIGH",
                required_signals=["REPEATED_LOGIN_FAILURES", "SUSPICIOUS_SESSION_UNLOCK"],
                allowed_action=DefensiveActionType.LOCK_WORKSTATION_FOR_SECURITY_POLICY,
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                cooldown_seconds=300,
                max_actions_per_hour=3,
                created_at_utc=_iso_now(),
                updated_at_utc=_iso_now(),
                metadata={"description": "Locks workstation upon high-confidence login failure burst followed by suspicious session unlock."}
            ),
            SecurityPolicy(
                id="policy_defender_remediation",
                name="Defender Detection Remediation",
                enabled=False,
                trigger_type="threat_assessment",
                minimum_level="HIGH",
                minimum_confidence="HIGH",
                required_signals=["DEFENDER_SEVERE_THREAT"],
                allowed_action=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                cooldown_seconds=600,
                max_actions_per_hour=6,
                created_at_utc=_iso_now(),
                updated_at_utc=_iso_now(),
                metadata={"description": "Orchestrates user approval to permit Windows Defender remediation of an active severe threat."}
            ),
        ]

        with self._lock:
            conn = self._get_connection()
            try:
                for p in defaults:
                    existing = conn.execute("SELECT id FROM policies WHERE id = ?", (p.id,)).fetchone()
                    if not existing:
                        conn.execute("""
                            INSERT INTO policies (
                                id, name, enabled, trigger_type, minimum_level, minimum_confidence,
                                required_signals, allowed_action, approval_mode, cooldown_seconds,
                                max_actions_per_hour, created_at_utc, updated_at_utc, metadata
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """, (
                            p.id, p.name, 1 if p.enabled else 0, p.trigger_type, p.minimum_level,
                            p.minimum_confidence, json.dumps(p.required_signals), p.allowed_action,
                            p.approval_mode, p.cooldown_seconds, p.max_actions_per_hour,
                            _to_iso(p.created_at_utc), _to_iso(p.updated_at_utc), json.dumps(p.metadata)
                        ))
                conn.commit()
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 1. POLICIES CRUD
    # -------------------------------------------------------------------------
    def get_policy(self, policy_id: str) -> Optional[SecurityPolicy]:
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM policies WHERE id = ?", (policy_id,)).fetchone()
                if not row:
                    return None
                return self._row_to_policy(row)
            finally:
                conn.close()

    def list_policies(self) -> List[SecurityPolicy]:
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("SELECT * FROM policies ORDER BY name ASC").fetchall()
                return [self._row_to_policy(r) for r in rows]
            finally:
                conn.close()

    def set_policy_enabled(self, policy_id: str, enabled: bool) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE policies
                    SET enabled = ?, updated_at_utc = ?
                    WHERE id = ?
                """, (1 if enabled else 0, _to_iso(_iso_now()), policy_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def set_policy_mode(self, policy_id: str, approval_mode: str) -> bool:
        if approval_mode not in ActionAuthorizationLevel.ALL:
            return False
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE policies
                    SET approval_mode = ?, updated_at_utc = ?
                    WHERE id = ?
                """, (approval_mode, _to_iso(_iso_now()), policy_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def save_policy(self, policy: SecurityPolicy) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("""
                    INSERT INTO policies (
                        id, name, enabled, trigger_type, minimum_level, minimum_confidence,
                        required_signals, allowed_action, approval_mode, cooldown_seconds,
                        max_actions_per_hour, created_at_utc, updated_at_utc, metadata
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        enabled = excluded.enabled,
                        trigger_type = excluded.trigger_type,
                        minimum_level = excluded.minimum_level,
                        minimum_confidence = excluded.minimum_confidence,
                        required_signals = excluded.required_signals,
                        allowed_action = excluded.allowed_action,
                        approval_mode = excluded.approval_mode,
                        cooldown_seconds = excluded.cooldown_seconds,
                        max_actions_per_hour = excluded.max_actions_per_hour,
                        updated_at_utc = excluded.updated_at_utc,
                        metadata = excluded.metadata
                """, (
                    policy.id, policy.name, 1 if policy.enabled else 0, policy.trigger_type,
                    policy.minimum_level, policy.minimum_confidence, json.dumps(policy.required_signals),
                    policy.allowed_action, policy.approval_mode, policy.cooldown_seconds,
                    policy.max_actions_per_hour, _to_iso(policy.created_at_utc),
                    _to_iso(policy.updated_at_utc), json.dumps(policy.metadata)
                ))
                conn.commit()
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 2. DEFENSIVE ACTION REQUESTS CRUD & IDEMPOTENCY
    # -------------------------------------------------------------------------
    def create_action_request(self, action_req: DefensiveActionRequest) -> bool:
        """Inserts a new action request. Fails gracefully if action_key duplicates an active action."""
        with self._lock:
            try:
                conn = self._get_connection()
            except Exception as e:
                logger.error("Database connection failure in create_action_request: %s", e)
                return False
            try:
                conn.execute("""
                    INSERT INTO action_requests (
                        id, assessment_id, policy_id, action_type, target_type, target_id,
                        requested_at_utc, status, requires_approval, approved_at_utc,
                        executed_at_utc, expires_at_utc, action_key, target_hash, target_path,
                        result, evidence, error, challenge_id, action_mode, evidence_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    action_req.id, action_req.assessment_id, action_req.policy_id,
                    action_req.action_type, action_req.target_type, action_req.target_id,
                    _to_iso(action_req.requested_at_utc), action_req.status,
                    1 if action_req.requires_approval else 0, _to_iso(action_req.approved_at_utc),
                    _to_iso(action_req.executed_at_utc), _to_iso(action_req.expires_at_utc),
                    action_req.action_key, action_req.target_hash, action_req.target_path,
                    json.dumps(action_req.result), json.dumps(action_req.evidence),
                    action_req.error, action_req.challenge_id, action_req.action_mode,
                    action_req.evidence_hash
                ))
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                logger.warning("Duplicate action_key rejected for idempotency: %s", action_req.action_key)
                return False
            except Exception as e:
                logger.error("Failed to execute create_action_request for %s: %s", action_req.id, e)
                return False
            finally:
                conn.close()

    def get_action_request(self, action_id: str) -> Optional[DefensiveActionRequest]:
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM action_requests WHERE id = ?", (action_id,)).fetchone()
                if not row:
                    return None
                return self._row_to_action(row)
            finally:
                conn.close()

    def get_action_by_key(self, action_key: str) -> Optional[DefensiveActionRequest]:
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM action_requests WHERE action_key = ?", (action_key,)).fetchone()
                if not row:
                    return None
                return self._row_to_action(row)
            finally:
                conn.close()

    def update_action_status(
        self,
        action_id: str,
        status: str,
        approved_at_utc: Optional[datetime] = None,
        executed_at_utc: Optional[datetime] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None
    ) -> bool:
        with self._lock:
            try:
                conn = self._get_connection()
            except Exception as e:
                logger.error("Database connection failure in update_action_status: %s", e)
                return False
            try:
                # 1. State machine validation
                current_row = conn.execute("SELECT status FROM action_requests WHERE id = ?", (action_id,)).fetchone()
                if not current_row:
                    return False
                curr_status = current_row["status"]
                if not is_valid_transition(curr_status, status):
                    logger.warning("Invalid action state transition rejected: %s -> %s for action %s", curr_status, status, action_id)
                    return False

                params = [status]
                updates = ["status = ?"]

                if approved_at_utc is not None:
                    updates.append("approved_at_utc = ?")
                    params.append(_to_iso(approved_at_utc))
                if executed_at_utc is not None:
                    updates.append("executed_at_utc = ?")
                    params.append(_to_iso(executed_at_utc))
                if result is not None:
                    updates.append("result = ?")
                    params.append(json.dumps(result))
                if error is not None:
                    updates.append("error = ?")
                    params.append(error)

                params.append(action_id)
                query = f"UPDATE action_requests SET {', '.join(updates)} WHERE id = ?"
                cur = conn.execute(query, params)
                conn.commit()
                return cur.rowcount > 0
            except Exception as e:
                logger.error("Failed to execute update_action_status for %s: %s", action_id, e)
                return False
            finally:
                conn.close()

    def list_pending_actions(self) -> List[DefensiveActionRequest]:
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM action_requests
                    WHERE status IN (?, ?, ?)
                    ORDER BY requested_at_utc DESC
                """, (ActionStatus.PENDING, ActionStatus.PROPOSED, ActionStatus.AWAITING_APPROVAL)).fetchall()
                return [self._row_to_action(r) for r in rows]
            finally:
                conn.close()

    def list_actions(self, status: Optional[str] = None, limit: int = 50) -> List[DefensiveActionRequest]:
        with self._lock:
            conn = self._get_connection()
            try:
                if status:
                    if status in (ActionStatus.PENDING, "PENDING"):
                        rows = conn.execute("""
                            SELECT * FROM action_requests
                            WHERE status IN (?, ?, ?)
                            ORDER BY requested_at_utc DESC LIMIT ?
                        """, (ActionStatus.PENDING, ActionStatus.PROPOSED, ActionStatus.AWAITING_APPROVAL, limit)).fetchall()
                    else:
                        rows = conn.execute("""
                            SELECT * FROM action_requests
                            WHERE status = ?
                            ORDER BY requested_at_utc DESC LIMIT ?
                        """, (status, limit)).fetchall()
                else:
                    rows = conn.execute("""
                        SELECT * FROM action_requests
                        ORDER BY requested_at_utc DESC LIMIT ?
                    """, (limit,)).fetchall()
                return [self._row_to_action(r) for r in rows]
            finally:
                conn.close()

    def count_recent_actions(self, action_type: str, since_utc: datetime) -> int:
        """Counts executed or pending actions of a given type within a window for rate limiting."""
        with self._lock:
            conn = self._get_connection()
            try:
                counted_statuses = (
                    ActionStatus.PENDING,
                    ActionStatus.PROPOSED,
                    ActionStatus.AWAITING_APPROVAL,
                    ActionStatus.APPROVED,
                    ActionStatus.EXECUTING,
                    ActionStatus.SUCCEEDED,
                    ActionStatus.DRY_RUN_COMPLETED,
                )
                placeholders = ", ".join("?" for _ in counted_statuses)
                query = f"""
                    SELECT COUNT(*) as cnt FROM action_requests
                    WHERE action_type = ?
                      AND requested_at_utc >= ?
                      AND status IN ({placeholders})
                """
                params = [action_type, _to_iso(since_utc)] + list(counted_statuses)
                row = conn.execute(query, params).fetchone()
                return int(row["cnt"]) if row else 0
            finally:
                conn.close()

    def expire_stale_requests(self) -> int:
        """Marks pending requests past their expires_at_utc timestamp as EXPIRED."""
        now_iso = _to_iso(_iso_now())
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE action_requests
                    SET status = ?
                    WHERE status = ?
                      AND expires_at_utc IS NOT NULL
                      AND expires_at_utc < ?
                """, (ActionStatus.EXPIRED, ActionStatus.PENDING, now_iso))
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 3. ACTION AUDIT LOG (Immutable)
    # -------------------------------------------------------------------------
    def record_audit(self, entry: ActionAuditEntry) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                # Fetch previous entry's entry_hash to maintain hash chain
                last_row = conn.execute("""
                    SELECT entry_hash FROM action_audit_log
                    ORDER BY rowid DESC LIMIT 1
                """).fetchone()

                if last_row and last_row["entry_hash"]:
                    entry.previous_hash = last_row["entry_hash"]
                else:
                    entry.previous_hash = "GENESIS"

                # Calculate entry_hash
                entry.entry_hash = entry.calculate_entry_hash(entry.previous_hash)

                conn.execute("""
                    INSERT INTO action_audit_log (
                        id, action_id, timestamp_utc, actor, action_type,
                        target_fingerprint, policy_id, approval_mode, status,
                        provider, duration_ms, result, error, previous_hash, entry_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    entry.id, entry.action_id, _to_iso(entry.timestamp_utc),
                    entry.actor, entry.action_type, entry.target_fingerprint,
                    entry.policy_id, entry.approval_mode, entry.status,
                    entry.provider, entry.duration_ms, json.dumps(entry.result),
                    entry.error, entry.previous_hash, entry.entry_hash
                ))
                conn.commit()
            finally:
                conn.close()

    def get_audit_history(self, limit: int = 100) -> List[ActionAuditEntry]:
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM action_audit_log
                    ORDER BY timestamp_utc DESC LIMIT ?
                """, (limit,)).fetchall()
                return [self._row_to_audit(r) for r in rows]
            finally:
                conn.close()

    def verify_audit_chain(self) -> Dict[str, Any]:
        """
        Cryptographically verifies the append-only hash-chained audit ledger.
        Returns:
        {
            "valid": bool,
            "entries_checked": int,
            "first_invalid_entry": Optional[Dict[str, Any]]
        }
        """
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM action_audit_log
                    ORDER BY rowid ASC
                """).fetchall()

                entries_checked = 0
                expected_prev = "GENESIS"

                for r in rows:
                    entry = self._row_to_audit(r)
                    entries_checked += 1

                    # 0. Reject missing or empty hashes without auto-repairing
                    if not entry.entry_hash or not entry.previous_hash:
                        return {
                            "valid": False,
                            "entries_checked": entries_checked,
                            "status": "ENTRY_HASH_MISSING",
                            "first_invalid_entry": {
                                "id": entry.id,
                                "action_id": entry.action_id,
                                "reason": "ENTRY_HASH_MISSING",
                            }
                        }

                    # 1. Verify previous_hash matches the previous record's entry_hash
                    if entry.previous_hash != expected_prev:
                        return {
                            "valid": False,
                            "entries_checked": entries_checked,
                            "status": "PREVIOUS_HASH_MISMATCH",
                            "first_invalid_entry": {
                                "id": entry.id,
                                "action_id": entry.action_id,
                                "reason": "PREVIOUS_HASH_MISMATCH",
                                "expected_previous_hash": expected_prev,
                                "actual_previous_hash": entry.previous_hash
                            }
                        }

                    # 2. Recompute entry_hash and compare
                    computed = entry.calculate_entry_hash(expected_prev)
                    if entry.entry_hash != computed:
                        return {
                            "valid": False,
                            "entries_checked": entries_checked,
                            "status": "ENTRY_HASH_MISMATCH",
                            "first_invalid_entry": {
                                "id": entry.id,
                                "action_id": entry.action_id,
                                "reason": "ENTRY_HASH_MISMATCH",
                                "expected_entry_hash": computed,
                                "actual_entry_hash": entry.entry_hash
                            }
                        }

                    expected_prev = entry.entry_hash

                if entries_checked == 0:
                    action_count = conn.execute(
                        "SELECT COUNT(*) FROM action_requests WHERE status NOT IN ('PROPOSED', 'PENDING', 'AWAITING_APPROVAL')"
                    ).fetchone()[0]
                    if action_count > 0:
                        return {
                            "valid": False,
                            "entries_checked": 0,
                            "status": "AUDIT_LOG_TRUNCATED",
                            "first_invalid_entry": {
                                "reason": "EMPTY_AUDIT_WITH_ACTIONS",
                                "action_requests_count": action_count,
                            }
                        }
                    return {
                        "valid": True,
                        "entries_checked": 0,
                        "status": "EMPTY_NO_ACTIONS",
                        "first_invalid_entry": None
                    }

                return {
                    "valid": True,
                    "entries_checked": entries_checked,
                    "status": "VERIFIED",
                    "first_invalid_entry": None
                }
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 4. TRUSTED ITEMS & SUPPRESSIONS
    # -------------------------------------------------------------------------
    def add_trusted_item(self, item: TrustedItem) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("""
                    INSERT INTO trusted_items (
                        id, item_type, identifier, scope, label,
                        created_at_utc, expires_at_utc, metadata
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        item_type = excluded.item_type,
                        identifier = excluded.identifier,
                        scope = excluded.scope,
                        label = excluded.label,
                        expires_at_utc = excluded.expires_at_utc,
                        metadata = excluded.metadata
                """, (
                    item.id, item.item_type, item.identifier, item.scope,
                    item.label, _to_iso(item.created_at_utc), _to_iso(item.expires_at_utc),
                    json.dumps(item.metadata)
                ))
                conn.commit()
                return True
            finally:
                conn.close()

    def get_trusted_items(self) -> List[TrustedItem]:
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("SELECT * FROM trusted_items ORDER BY created_at_utc DESC").fetchall()
                return [self._row_to_trusted(r) for r in rows]
            finally:
                conn.close()

    def remove_trusted_item(self, item_id: str) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("DELETE FROM trusted_items WHERE id = ?", (item_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def is_item_trusted(self, identifier: str, item_type: Optional[str] = None) -> bool:
        """Checks if a hash, publisher, or device ID is currently in the trusted set."""
        if not identifier:
            return False
        with self._lock:
            conn = self._get_connection()
            try:
                if item_type:
                    row = conn.execute("""
                        SELECT id FROM trusted_items
                        WHERE identifier = ? AND item_type = ?
                    """, (identifier, item_type)).fetchone()
                else:
                    row = conn.execute("""
                        SELECT id FROM trusted_items
                        WHERE identifier = ?
                    """, (identifier,)).fetchone()
                return bool(row)
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # 5. CRYPTOGRAPHIC APPROVAL CHALLENGES (Sub-Phase 2.5)
    # -------------------------------------------------------------------------
    def save_challenge(self, challenge: ChallengeToken) -> bool:
        """Saves a new cryptographic approval challenge to the store."""
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("""
                    INSERT INTO approval_challenges (
                        challenge_id, action_id, token_hash, action_type, target_id,
                        policy_id, evidence_hash, session_id, owner_username,
                        created_at_utc, expires_at_utc, consumed_at_utc, attempts, revoked
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    challenge.challenge_id, challenge.action_id, challenge.token_hash,
                    challenge.action_type, challenge.target_id, challenge.policy_id,
                    challenge.evidence_hash, challenge.session_id, challenge.owner_username,
                    _to_iso(challenge.created_at_utc), _to_iso(challenge.expires_at_utc),
                    _to_iso(challenge.consumed_at_utc), challenge.attempts,
                    1 if challenge.revoked else 0
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("Failed to save approval challenge: %s", e)
                return False
            finally:
                conn.close()

    def get_challenge(self, challenge_id: str) -> Optional[ChallengeToken]:
        """Retrieves an approval challenge by its ID."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM approval_challenges WHERE challenge_id = ?", (challenge_id,)).fetchone()
                return self._row_to_challenge(row) if row else None
            finally:
                conn.close()

    def get_challenge_by_hash(self, token_hash: str) -> Optional[ChallengeToken]:
        """Retrieves an approval challenge by the hash of its token."""
        with self._lock:
            conn = self._get_connection()
            try:
                row = conn.execute("SELECT * FROM approval_challenges WHERE token_hash = ?", (token_hash,)).fetchone()
                return self._row_to_challenge(row) if row else None
            finally:
                conn.close()

    def get_active_challenges_for_action(self, action_id: str) -> List[ChallengeToken]:
        """Retrieves all non-revoked, unconsumed challenges for a given action request."""
        with self._lock:
            conn = self._get_connection()
            try:
                rows = conn.execute("""
                    SELECT * FROM approval_challenges
                    WHERE action_id = ? AND revoked = 0 AND consumed_at_utc IS NULL
                    ORDER BY created_at_utc DESC
                """, (action_id,)).fetchall()
                return [self._row_to_challenge(r) for r in rows]
            finally:
                conn.close()

    def consume_challenge(self, challenge_id: str, consumed_at: Optional[datetime] = None) -> bool:
        """Atomically marks a challenge as consumed (single-use)."""
        now_iso = _to_iso(consumed_at or _iso_now())
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE approval_challenges
                    SET consumed_at_utc = ?
                    WHERE challenge_id = ? AND consumed_at_utc IS NULL AND revoked = 0
                """, (now_iso, challenge_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def record_challenge_attempt(self, challenge_id: str) -> int:
        """Increments failed verification attempts; burns/revokes if >= 3 attempts."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE approval_challenges
                    SET attempts = attempts + 1,
                        revoked = CASE WHEN attempts + 1 >= 3 THEN 1 ELSE revoked END
                    WHERE challenge_id = ?
                """, (challenge_id,))
                conn.commit()
                row = conn.execute("SELECT attempts FROM approval_challenges WHERE challenge_id = ?", (challenge_id,)).fetchone()
                return int(row["attempts"]) if row else 999
            finally:
                conn.close()

    def revoke_challenges_for_action(self, action_id: str, reason: str = "revoked") -> int:
        """Revokes all active challenges for an action (e.g. upon denial or policy modification)."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    UPDATE approval_challenges
                    SET revoked = 1
                    WHERE action_id = ? AND revoked = 0 AND consumed_at_utc IS NULL
                """, (action_id,))
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    def prune_expired_challenges(self) -> int:
        """Removes stale challenges expired more than 1 hour ago."""
        cutoff_iso = _to_iso(_iso_now() - timedelta(hours=1))
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    DELETE FROM approval_challenges
                    WHERE expires_at_utc < ?
                """, (cutoff_iso,))
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # ROW DESERIALIZERS
    # -------------------------------------------------------------------------
    def _row_to_policy(self, r: sqlite3.Row) -> SecurityPolicy:
        return SecurityPolicy(
            id=r["id"],
            name=r["name"],
            enabled=bool(r["enabled"]),
            trigger_type=r["trigger_type"],
            minimum_level=r["minimum_level"],
            minimum_confidence=r["minimum_confidence"],
            required_signals=json.loads(r["required_signals"] or "[]"),
            allowed_action=r["allowed_action"],
            approval_mode=r["approval_mode"],
            cooldown_seconds=int(r["cooldown_seconds"]),
            max_actions_per_hour=int(r["max_actions_per_hour"]),
            created_at_utc=_from_iso(r["created_at_utc"]),
            updated_at_utc=_from_iso(r["updated_at_utc"]),
            metadata=json.loads(r["metadata"] or "{}"),
        )

    def _row_to_action(self, r: sqlite3.Row) -> DefensiveActionRequest:
        keys = r.keys()
        return DefensiveActionRequest(
            id=r["id"],
            assessment_id=r["assessment_id"],
            policy_id=r["policy_id"],
            action_type=r["action_type"],
            target_type=r["target_type"],
            target_id=r["target_id"],
            requested_at_utc=_from_iso(r["requested_at_utc"]),
            status=r["status"],
            requires_approval=bool(r["requires_approval"]),
            approved_at_utc=_from_iso(r["approved_at_utc"]) if r["approved_at_utc"] else None,
            executed_at_utc=_from_iso(r["executed_at_utc"]) if r["executed_at_utc"] else None,
            expires_at_utc=_from_iso(r["expires_at_utc"]) if r["expires_at_utc"] else None,
            action_key=r["action_key"],
            target_hash=r["target_hash"],
            target_path=r["target_path"],
            result=json.loads(r["result"] or "{}"),
            evidence=json.loads(r["evidence"] or "{}"),
            error=r["error"],
            challenge_id=r["challenge_id"] if "challenge_id" in keys else None,
            action_mode=r["action_mode"] if "action_mode" in keys and r["action_mode"] else "dry_run",
            evidence_hash=r["evidence_hash"] if "evidence_hash" in keys else None,
        )

    def _row_to_challenge(self, r: sqlite3.Row) -> ChallengeToken:
        keys = r.keys()
        return ChallengeToken(
            challenge_id=r["challenge_id"],
            action_id=r["action_id"],
            token_hash=r["token_hash"],
            action_type=r["action_type"],
            target_id=r["target_id"] if "target_id" in keys else None,
            policy_id=r["policy_id"] if "policy_id" in keys else None,
            evidence_hash=r["evidence_hash"] if "evidence_hash" in keys else "",
            session_id=r["session_id"],
            owner_username=r["owner_username"],
            created_at_utc=_from_iso(r["created_at_utc"]),
            expires_at_utc=_from_iso(r["expires_at_utc"]),
            consumed_at_utc=_from_iso(r["consumed_at_utc"]) if r["consumed_at_utc"] else None,
            attempts=int(r["attempts"]),
            revoked=bool(r["revoked"]),
        )

    def _row_to_audit(self, r: sqlite3.Row) -> ActionAuditEntry:
        keys = r.keys()
        prev_h = r["previous_hash"] if "previous_hash" in keys and r["previous_hash"] else "GENESIS"
        e_hash = r["entry_hash"] if "entry_hash" in keys else None
        return ActionAuditEntry(
            id=r["id"],
            action_id=r["action_id"],
            timestamp_utc=_from_iso(r["timestamp_utc"]),
            actor=r["actor"],
            action_type=r["action_type"],
            target_fingerprint=r["target_fingerprint"],
            policy_id=r["policy_id"],
            approval_mode=r["approval_mode"],
            status=r["status"],
            provider=r["provider"],
            duration_ms=float(r["duration_ms"]),
            result=json.loads(r["result"] or "{}"),
            error=r["error"],
            previous_hash=prev_h,
            entry_hash=e_hash,
        )

    def _row_to_trusted(self, r: sqlite3.Row) -> TrustedItem:
        return TrustedItem(
            id=r["id"],
            item_type=r["item_type"],
            identifier=r["identifier"],
            scope=r["scope"],
            label=r["label"],
            created_at_utc=_from_iso(r["created_at_utc"]),
            expires_at_utc=_from_iso(r["expires_at_utc"]) if r["expires_at_utc"] else None,
            metadata=json.loads(r["metadata"] or "{}"),
        )


# Backward-compatible convenience aliases
ShieldActionStore.append_audit_entry = ShieldActionStore.record_audit
ShieldActionStore.save_request = ShieldActionStore.create_action_request
ShieldActionStore.list_requests = ShieldActionStore.list_actions

# Singleton instance
shield_action_store = ShieldActionStore()
