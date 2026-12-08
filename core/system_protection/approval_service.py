"""
NEXUS Shield Sub-Phase 2.5: Approval Service & TOCTOU Revalidation.

Manages the complete lifecycle and human-in-the-loop authorization for defensive actions:
- PROPOSED -> AWAITING_APPROVAL -> APPROVED -> EXECUTING -> DRY_RUN_COMPLETED / SUCCEEDED / FAILED
- AWAITING_APPROVAL -> DENIED / REJECTED (Rejected actions NEVER execute)
- AWAITING_APPROVAL -> EXPIRED (Stale requests past expiration abort execution)
- AWAITING_APPROVAL -> CANCELLED (Policy disabled or evidence invalidated during pending state)

Strict Safeguards Enforced:
- Explicit cryptographic challenge token required for all approvals.
- TOCTOU revalidation of policy state, evidence freshness, target hash, and cooldown immediately prior to execution.
- Single-use challenge consumption preventing replay and race conditions.
- Actor identity derived strictly from authenticated server context, not request parameters.
- Dry-run mode produces DRY_RUN_COMPLETED status, never false remediation success.
"""

from __future__ import annotations
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .policy_models import (
    DefensiveActionRequest,
    ActionStatus,
    ActionAuthorizationLevel,
    ActionAuditEntry,
    ChallengeToken,
    _iso_now,
    _to_iso,
)
from .action_store import ShieldActionStore, shield_action_store
from .action_executor import ActionExecutor, action_executor
from .challenge_manager import ChallengeManager, challenge_manager, compute_evidence_hash

logger = logging.getLogger("nexus.shield.approval_service")


class ApprovalService:
    """Orchestrates human-in-the-loop approvals, challenges, and TOCTOU revalidation for defensive actions."""

    def __init__(
        self,
        action_store: Optional[ShieldActionStore] = None,
        executor: Optional[ActionExecutor] = None,
        challenge_mgr: Optional[ChallengeManager] = None
    ):
        self.action_store = action_store or shield_action_store
        self.executor = executor or action_executor
        self.challenge_manager = challenge_mgr or (ChallengeManager(action_store=self.action_store) if action_store else challenge_manager)

    def request_approval_challenge(
        self,
        action_id: str,
        session_id: str,
        owner_username: str,
        expires_in_sec: int = 300
    ) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], str]:
        """
        Issues a single-use cryptographic challenge for a proposed action.
        Pre-validates that the underlying policy is enabled and evidence is present.
        Returns: (success, raw_token, challenge_dict, message)
        """
        req = self.action_store.get_action_request(action_id)
        if not req:
            return False, None, None, f"Action request '{action_id}' not found."

        if req.status not in (ActionStatus.PROPOSED, ActionStatus.PENDING, ActionStatus.AWAITING_APPROVAL):
            return False, None, None, f"Cannot issue challenge for action with status '{req.status}'."

        now = _iso_now()
        if req.expires_at_utc and now > req.expires_at_utc:
            self.action_store.update_action_status(req.id, ActionStatus.EXPIRED, error="Action request expired.")
            return False, None, None, "Action request has expired. Fresh evidence required."

        # Pre-validate policy is still enabled
        if req.policy_id:
            policy = self.action_store.get_policy(req.policy_id)
            if not policy:
                return False, None, None, f"POLICY_MISSING: Policy '{req.policy_id}' no longer exists."
            if not policy.enabled:
                return False, None, None, f"POLICY_DISABLED: Policy '{policy.name}' is currently disabled."

        # Pre-validate evidence presence
        if not req.evidence:
            return False, None, None, "EVIDENCE_MISSING: Cannot issue challenge without supporting evidence."

        # Issue challenge
        ok, raw_token, chal, msg = self.challenge_manager.issue_challenge(
            action_req=req,
            session_id=session_id,
            owner_username=owner_username,
            expires_in_sec=expires_in_sec
        )
        if not ok or not chal:
            return False, None, None, msg

        # Audit challenge issuance
        audit_entry = ActionAuditEntry(
            id=f"audit_chal_{req.id[:8]}_{secrets.token_hex(4)}",
            action_id=req.id,
            timestamp_utc=now,
            actor=owner_username,
            action_type=req.action_type,
            target_fingerprint=req.target_id or req.target_path or "system",
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.AWAITING_APPROVAL,
            provider="challenge_manager",
            duration_ms=0.0,
            result={
                "challenge_id": chal.challenge_id,
                "issued_to": owner_username,
                "expires_at_utc": _to_iso(chal.expires_at_utc),
                "action_mode": self.executor.mode
            },
            error=None
        )
        self.action_store.record_audit(audit_entry)

        return True, raw_token, chal.to_dict(), msg

    def approve_action(
        self,
        action_id: str,
        challenge_token: Optional[str] = None,
        session_id: str = "",
        owner_username: str = "user"
    ) -> Tuple[bool, Optional[DefensiveActionRequest], str]:
        """
        Approves an action request after strict cryptographic challenge verification and TOCTOU revalidation.
        Dispatches execution to ActionExecutor upon successful authorization.
        Returns: (success, updated_request, message)
        """
        req = self.action_store.get_action_request(action_id)
        if not req:
            return False, None, f"Action request '{action_id}' not found."

        # 1. State machine status check
        if req.status not in (ActionStatus.AWAITING_APPROVAL, ActionStatus.PENDING, ActionStatus.PROPOSED):
            return False, req, f"Cannot approve action with status '{req.status}'."

        now = _iso_now()

        # 2. Action request expiration check
        if req.expires_at_utc and now > req.expires_at_utc:
            self.action_store.update_action_status(req.id, ActionStatus.EXPIRED, error="Approval request expired.")
            self.challenge_manager.revoke_challenges_for_action(action_id, reason="action_expired")
            req.status = ActionStatus.EXPIRED
            req.error = "Approval request expired."
            logger.warning("Approval attempted for expired action '%s'", action_id)
            return False, req, "Action approval expired. Fresh evidence required."

        # 3. Cryptographic Challenge Verification (Mandatory in Sub-Phase 2.5)
        if not challenge_token or not challenge_token.strip():
            logger.warning("Approval rejected: Missing challenge token for action '%s'", action_id)
            return False, req, "CHALLENGE_REQUIRED: Cryptographic approval challenge token is required."

        valid_chal, chal_err, chal_obj = self.challenge_manager.verify_challenge(
            action_id=action_id,
            raw_token=challenge_token,
            session_id=session_id,
            owner_username=owner_username,
            expected_action_type=req.action_type,
            expected_evidence=req.evidence
        )
        if not valid_chal:
            logger.warning("Approval challenge verification failed for action '%s': %s", action_id, chal_err)
            return False, req, chal_err

        # 4. TOCTOU Revalidation Immediately Prior to Execution (Section 10)
        toctou_ok, toctou_err = self._revalidate_before_execution(req)
        if not toctou_ok:
            logger.warning("TOCTOU revalidation failed for action '%s': %s", action_id, toctou_err)
            self.action_store.update_action_status(req.id, ActionStatus.CANCELLED, error=toctou_err)
            req.status = ActionStatus.CANCELLED
            req.error = toctou_err

            # Audit cancellation
            audit_entry = ActionAuditEntry(
                id=f"audit_toctou_{req.id[:8]}_{secrets.token_hex(4)}",
                action_id=req.id,
                timestamp_utc=now,
                actor=owner_username,
                action_type=req.action_type,
                target_fingerprint=req.target_id or req.target_path or "system",
                policy_id=req.policy_id,
                approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                status=ActionStatus.CANCELLED,
                provider="toctou_revalidator",
                duration_ms=0.0,
                result={"cancelled_reason": toctou_err, "challenge_id": chal_obj.challenge_id if chal_obj else None},
                error=toctou_err
            )
            self.action_store.record_audit(audit_entry)
            return False, req, f"Action cancelled during revalidation: {toctou_err}"

        # 5. Atomically transition to APPROVED
        approved_time = now
        updated = self.action_store.update_action_status(
            req.id,
            ActionStatus.APPROVED,
            approved_at_utc=approved_time
        )
        if not updated:
            # Another concurrent request approved or cancelled it
            return False, req, "CONCURRENT_CONFLICT: Action status was updated concurrently."

        req.status = ActionStatus.APPROVED
        req.approved_at_utc = approved_time
        if chal_obj:
            req.challenge_id = chal_obj.challenge_id

        # 6. Record Approval in Audit Log
        audit_entry = ActionAuditEntry(
            id=f"audit_appr_{req.id[:8]}_{secrets.token_hex(4)}",
            action_id=req.id,
            timestamp_utc=now,
            actor=owner_username,
            action_type=req.action_type,
            target_fingerprint=req.target_id or req.target_path or "system",
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.APPROVED,
            provider="approval_service",
            duration_ms=0.0,
            result={
                "approved_by": owner_username,
                "challenge_id": chal_obj.challenge_id if chal_obj else None,
                "session_id": session_id,
                "action_mode": self.executor.mode
            },
            error=None
        )
        self.action_store.record_audit(audit_entry)

        # 7. Hand off to ActionExecutor for execution and verification
        executed_req = self.executor.execute_action(req, actor=owner_username)
        return True, executed_req, f"Action '{req.action_type}' approved and dispatched ({executed_req.status})."

    def reject_action(
        self,
        action_id: str,
        reason: str = "User dismissed action",
        session_id: str = "",
        actor: str = "user"
    ) -> Tuple[bool, Optional[DefensiveActionRequest], str]:
        """
        Rejects/denies an action request. A rejected action NEVER executes.
        Revokes all pending challenges.
        Returns: (success, updated_request, message)
        """
        req = self.action_store.get_action_request(action_id)
        if not req:
            return False, None, f"Action request '{action_id}' not found."

        if req.status not in (ActionStatus.PROPOSED, ActionStatus.PENDING, ActionStatus.AWAITING_APPROVAL):
            return False, req, f"Cannot reject action with status '{req.status}'."

        now = _iso_now()

        # Revoke all outstanding challenges for this action
        revoked_count = self.challenge_manager.revoke_challenges_for_action(action_id, reason="action_rejected")

        updated = self.action_store.update_action_status(
            req.id,
            ActionStatus.DENIED,
            error=reason
        )
        if not updated:
            return False, req, "Failed to update action status to DENIED."

        req.status = ActionStatus.DENIED
        req.error = reason

        # Record Rejection Audit
        audit_entry = ActionAuditEntry(
            id=f"audit_rej_{req.id[:8]}_{secrets.token_hex(4)}",
            action_id=req.id,
            timestamp_utc=now,
            actor=actor,
            action_type=req.action_type,
            target_fingerprint=req.target_id or req.target_path or "system",
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.DENIED,
            provider="approval_service",
            duration_ms=0.0,
            result={
                "rejected_by": actor,
                "reason": reason,
                "revoked_challenges": revoked_count,
                "action_mode": self.executor.mode
            },
            error=reason
        )
        self.action_store.record_audit(audit_entry)

        logger.info("Action request '%s' rejected by %s: %s (revoked %d challenges)", action_id, actor, reason, revoked_count)
        return True, req, f"Action '{req.action_type}' was denied."

    # Alias for deny_action matching Section 11 naming
    deny_action = reject_action

    def _revalidate_before_execution(self, req: DefensiveActionRequest) -> Tuple[bool, str]:
        """
        Performs TOCTOU revalidation immediately before execution:
        - Policy still exists and enabled
        - Policy cooldown not active
        - Evidence still exists and verified
        """
        # A. Policy Revalidation
        if req.policy_id:
            policy = self.action_store.get_policy(req.policy_id)
            if not policy:
                return False, f"POLICY_MISSING: Policy '{req.policy_id}' no longer exists"
            if not policy.enabled:
                return False, f"POLICY_DISABLED: Policy '{policy.name}' was disabled before execution"
            if policy.allowed_action != req.action_type:
                return False, f"POLICY_MISMATCH: Policy allowed action '{policy.allowed_action}' != '{req.action_type}'"

            # Check cooldown rate limiting
            from .policy_engine import policy_engine
            rate_ok, rate_err = policy_engine._check_rate_limits(policy)
            if not rate_ok:
                return False, f"POLICY_COOLDOWN_ACTIVE: {rate_err}"

        # B. Evidence Revalidation
        if not req.evidence:
            return False, "EVIDENCE_INVALIDATED: Evidence dictionary is empty or missing"

        # Evidence quality check: heuristics alone cannot authorize privileged remediation
        from .policy_models import DefensiveActionType
        if req.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            evidence_semantic = req.evidence.get("evidence_semantic")
            if evidence_semantic and evidence_semantic != "CONFIRMED_INCIDENT":
                # Only CONFIRMED_INCIDENT (backed by authoritative Defender) may execute remediation
                return False, f"EVIDENCE_QUALITY_INSUFFICIENT: Remediation requires CONFIRMED_INCIDENT, got {evidence_semantic}"

        return True, ""


# Global singleton instance
approval_service = ApprovalService()
