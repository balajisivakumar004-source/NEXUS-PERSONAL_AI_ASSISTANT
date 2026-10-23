"""
NEXUS Shield Phase 4: Approval Service.

Manages the approval lifecycle for defensive action requests:
- PENDING -> APPROVED -> EXECUTING -> SUCCEEDED / FAILED
- PENDING -> REJECTED (Rejected actions NEVER execute)
- PENDING -> EXPIRED (Stale requests past expiration abort execution)
- Prevents double-approvals and duplicate execution attempts.
"""

from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .policy_models import (
    DefensiveActionRequest,
    ActionStatus,
    ActionAuthorizationLevel,
    ActionAuditEntry,
    _iso_now,
    _to_iso,
)
from .action_store import ShieldActionStore, shield_action_store
from .action_executor import ActionExecutor, action_executor

logger = logging.getLogger("nexus.shield.approval_service")


class ApprovalService:
    """Orchestrates human-in-the-loop approvals for defensive security actions."""

    def __init__(
        self,
        action_store: Optional[ShieldActionStore] = None,
        executor: Optional[ActionExecutor] = None
    ):
        self.action_store = action_store or shield_action_store
        self.executor = executor or action_executor

    def approve_action(self, action_id: str, approver: str = "user") -> Tuple[bool, Optional[DefensiveActionRequest], str]:
        """
        Approves a pending action request and triggers immediate execution.
        Returns (success, updated_request, message).
        """
        req = self.action_store.get_action_request(action_id)
        if not req:
            return False, None, f"Action request '{action_id}' not found."

        # 1. Check current status
        if req.status != ActionStatus.PENDING:
            return False, req, f"Cannot approve action with status '{req.status}'."

        now = _iso_now()

        # 2. Check Expiration (Section 25)
        if req.expires_at_utc and now > req.expires_at_utc:
            self.action_store.update_action_status(req.id, ActionStatus.EXPIRED, error="Approval request expired.")
            req.status = ActionStatus.EXPIRED
            req.error = "Approval request expired."
            logger.warning("Action approval attempted for expired request '%s'", action_id)
            return False, req, "Action approval expired. Fresh evidence required."

        # 3. Transition to APPROVED atomically
        approved_time = now
        updated = self.action_store.update_action_status(
            req.id,
            ActionStatus.APPROVED,
            approved_at_utc=approved_time
        )
        if not updated:
            return False, req, "Failed to update action status to APPROVED."

        req.status = ActionStatus.APPROVED
        req.approved_at_utc = approved_time

        # 4. Record Approval in Audit Log
        audit_entry = ActionAuditEntry(
            id=f"audit_appr_{req.id[:8]}_{int(now.timestamp())}",
            action_id=req.id,
            timestamp_utc=now,
            actor=approver,
            action_type=req.action_type,
            target_fingerprint=req.target_id or req.target_path or "system",
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.APPROVED,
            provider="approval_service",
            duration_ms=0.0,
            result={"approved_by": approver},
            error=None
        )
        self.action_store.record_audit(audit_entry)

        # 5. Hand off to ActionExecutor for execution and verification
        executed_req = self.executor.execute_action(req, actor=approver)
        return True, executed_req, f"Action '{req.action_type}' approved and dispatched ({executed_req.status})."

    def reject_action(self, action_id: str, reason: str = "User dismissed action", actor: str = "user") -> Tuple[bool, Optional[DefensiveActionRequest], str]:
        """
        Rejects a pending action request. A rejected action NEVER executes.
        Returns (success, updated_request, message).
        """
        req = self.action_store.get_action_request(action_id)
        if not req:
            return False, None, f"Action request '{action_id}' not found."

        if req.status != ActionStatus.PENDING:
            return False, req, f"Cannot reject action with status '{req.status}'."

        now = _iso_now()
        updated = self.action_store.update_action_status(
            req.id,
            ActionStatus.REJECTED,
            error=reason
        )
        if not updated:
            return False, req, "Failed to update action status to REJECTED."

        req.status = ActionStatus.REJECTED
        req.error = reason

        # Audit Rejection
        audit_entry = ActionAuditEntry(
            id=f"audit_rej_{req.id[:8]}_{int(now.timestamp())}",
            action_id=req.id,
            timestamp_utc=now,
            actor=actor,
            action_type=req.action_type,
            target_fingerprint=req.target_id or req.target_path or "system",
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.REJECTED,
            provider="approval_service",
            duration_ms=0.0,
            result={"rejected_by": actor, "reason": reason},
            error=reason
        )
        self.action_store.record_audit(audit_entry)

        logger.info("Action request '%s' rejected by %s: %s", action_id, actor, reason)
        return True, req, f"Action '{req.action_type}' was rejected."


# Global singleton instance
approval_service = ApprovalService()
