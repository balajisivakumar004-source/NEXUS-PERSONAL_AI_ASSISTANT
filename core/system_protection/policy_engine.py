"""
NEXUS Shield Phase 4: Policy Engine & Action Eligibility Validator.

Enforces:
- DETECT RISK -> CHECK POLICY -> VERIFY EVIDENCE -> REQUEST APPROVAL -> EXECUTE -> VERIFY -> AUDIT
- NEVER risk score alone: requires high-confidence evidence + specific policy match + action eligibility + approval state.
- False-positive suppression checks before generating any defensive action.
- Strict cooldown and rate limiting.
- Deterministic action idempotency keys to prevent duplicate actions.
"""

from __future__ import annotations
import hashlib
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    _iso_now,
    _to_iso,
)
from .action_store import ShieldActionStore, shield_action_store
from .threat_models import ThreatAssessment, ThreatLevel, ThreatConfidence, ThreatStatus

logger = logging.getLogger("nexus.shield.policy_engine")


class PolicyEngine:
    """Evaluates active threat assessments against enabled security policies."""

    LEVEL_RANKS = {
        ThreatLevel.INFO: 0,
        ThreatLevel.LOW: 1,
        ThreatLevel.MEDIUM: 2,
        ThreatLevel.HIGH: 3,
        ThreatLevel.CRITICAL: 4,
    }

    CONFIDENCE_RANKS = {
        ThreatConfidence.LOW: 1,
        ThreatConfidence.MEDIUM: 2,
        ThreatConfidence.HIGH: 3,
    }

    def __init__(self, action_store: Optional[ShieldActionStore] = None):
        self.action_store = action_store or shield_action_store

    def evaluate_assessment(self, assessment: ThreatAssessment) -> List[DefensiveActionRequest]:
        """
        Evaluates an assessment against all configured policies.
        Returns newly generated DefensiveActionRequest objects.
        """
        generated_actions: List[DefensiveActionRequest] = []

        # 1. Assessment must be ACTIVE
        if assessment.status != ThreatStatus.ACTIVE:
            return []

        # 2. Check False-Positive Suppressions (Section 18)
        if self._is_assessment_suppressed(assessment):
            logger.info("Threat assessment '%s' is suppressed by user trust policy.", assessment.id)
            return []

        # 3. Pull active policies
        policies = self.action_store.list_policies()

        for policy in policies:
            if not policy.enabled:
                continue

            matches, reason = self._check_policy_match(policy, assessment)
            if not matches:
                continue

            # 4. Check Cooldown and Hourly Limits (Section 27)
            rate_ok, rate_err = self._check_rate_limits(policy)
            if not rate_ok:
                logger.info("Policy '%s' action suppressed by rate limit: %s", policy.name, rate_err)
                continue

            # 5. Build Candidate DefensiveActionRequest
            action_req = self._build_action_request(policy, assessment)
            if not action_req:
                continue

            # 6. Idempotency Check (Section 26)
            existing = self.action_store.get_action_by_key(action_req.action_key)
            if existing:
                # If existing is still PENDING or SUCCEEDED recently, skip duplicate
                continue

            # 7. Persist to action store
            saved = self.action_store.create_action_request(action_req)
            if saved:
                generated_actions.append(action_req)
                logger.info("Generated defensive action request '%s' (%s) for assessment '%s'",
                            action_req.id, action_req.action_type, assessment.id)

        return generated_actions

    def _check_policy_match(self, policy: SecurityPolicy, assessment: ThreatAssessment) -> Tuple[bool, str]:
        """Validates all policy preconditions against the assessment."""
        # A. Minimum Level Check
        req_level_rank = self.LEVEL_RANKS.get(policy.minimum_level.upper(), 3)
        actual_level_rank = self.LEVEL_RANKS.get(assessment.level.upper(), 0)
        if actual_level_rank < req_level_rank:
            return False, f"Assessment level {assessment.level} below policy requirement {policy.minimum_level}"

        # B. Minimum Confidence Check
        req_conf_rank = self.CONFIDENCE_RANKS.get(policy.minimum_confidence.upper(), 2)
        actual_conf_rank = self.CONFIDENCE_RANKS.get(assessment.confidence.upper(), 1)
        if actual_conf_rank < req_conf_rank:
            return False, f"Assessment confidence {assessment.confidence} below policy requirement {policy.minimum_confidence}"

        # C. Required Signals Check
        # NEVER risk score alone: ALL required signals must be present in assessment
        observed_signal_types = {s.signal_type for s in assessment.signals}
        for req_sig in policy.required_signals:
            if req_sig not in observed_signal_types:
                return False, f"Missing required signal '{req_sig}'"

        # D. Remediation Eligibility Check (Requirement 4)
        if policy.allowed_action == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            threat_id = None
            is_unresolved = False
            for sig in assessment.signals:
                meta = sig.metadata or {}
                t_id = meta.get("threat_id") or meta.get("detection_id") or meta.get("ThreatID")
                if t_id:
                    threat_id = str(t_id)
                st = (meta.get("status") or meta.get("ThreatStatus") or "").lower()
                st_code = meta.get("threat_status_error_code") or meta.get("ThreatStatusErrorCode")
                if st in ("active", "unresolved") or st_code in (102, 103) or (t_id and st not in ("cleaned", "quarantined", "removed", "allowed")):
                    is_unresolved = True

            if not threat_id:
                return False, "Remediation ineligible: Missing stable Windows Defender ThreatID / DetectionID"
            if not is_unresolved:
                return False, "Remediation ineligible: Detection is already resolved or not active"

        return True, "Policy matched"

    def _check_rate_limits(self, policy: SecurityPolicy) -> Tuple[bool, str]:
        """Checks cooldown window and max actions per hour for a policy action."""
        now = _iso_now()

        # Cooldown check
        if policy.cooldown_seconds > 0:
            cooldown_since = now - timedelta(seconds=policy.cooldown_seconds)
            recent_count = self.action_store.count_recent_actions(policy.allowed_action, cooldown_since)
            if recent_count > 0:
                return False, f"Action in cooldown period ({policy.cooldown_seconds}s)"

        # Max actions per hour check
        if policy.max_actions_per_hour > 0:
            one_hour_ago = now - timedelta(hours=1)
            hourly_count = self.action_store.count_recent_actions(policy.allowed_action, one_hour_ago)
            if hourly_count >= policy.max_actions_per_hour:
                return False, f"Exceeded max {policy.max_actions_per_hour} actions per hour"

        return True, ""

    def _build_action_request(
        self,
        policy: SecurityPolicy,
        assessment: ThreatAssessment
    ) -> Optional[DefensiveActionRequest]:
        """Constructs a canonical DefensiveActionRequest from policy and assessment context."""
        now = _iso_now()

        # Determine target details from assessment
        target_path = None
        target_hash = None
        target_type = assessment.subject_type
        target_id = assessment.subject_id

        for sig in assessment.signals:
            meta = sig.metadata or {}
            if "exe" in meta or "path" in meta or "exe_path" in meta:
                target_path = meta.get("exe") or meta.get("path") or meta.get("exe_path")
            if "sha256" in meta or "hash" in meta:
                target_hash = meta.get("sha256") or meta.get("hash")

        # Specific action adjustments
        action_type = policy.allowed_action
        if action_type == DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN and not target_path:
            # Fall back to quick scan if no specific file path is targeted
            action_type = DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN

        # Remediation: Bind detection identity (Requirement 5)
        evidence_det_meta = {}
        if action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            for sig in assessment.signals:
                meta = sig.metadata or {}
                t_id = meta.get("threat_id") or meta.get("detection_id") or meta.get("ThreatID")
                if t_id:
                    target_id = str(t_id)
                    evidence_det_meta["defender_threat_id"] = str(t_id)
                    evidence_det_meta["affected_resource"] = meta.get("resource") or meta.get("resources") or meta.get("path")
                    evidence_det_meta["detection_timestamp"] = meta.get("initial_detection_time") or meta.get("InitialDetectionTime")
                    evidence_det_meta["provider_status"] = meta.get("status") or meta.get("ThreatStatus") or "Active"
                    break

        # Action key for idempotency
        key_raw = f"{assessment.id}:{action_type}:{target_path or target_id or 'system'}"
        action_key = hashlib.sha256(key_raw.encode()).hexdigest()

        # Expiry: 5 minutes for file actions, 15 minutes for system actions (Section 25)
        expiry_minutes = 5 if target_path else 15
        expires_at = now + timedelta(minutes=expiry_minutes)

        # Remediation always requires user approval (Requirement 4)
        if action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            requires_approval = True
        else:
            requires_approval = (policy.approval_mode == ActionAuthorizationLevel.USER_APPROVAL_REQUIRED)

        # Collect evidence summary
        evidence = {
            "assessment_id": assessment.id,
            "assessment_score": assessment.score,
            "assessment_level": assessment.level,
            "confidence": assessment.confidence,
            "evidence_semantic": getattr(assessment, "evidence_semantic", "SUSPICIOUS_INDICATOR"),
            "reasons": assessment.reasons,
            "signals": [s.signal_type for s in assessment.signals],
            "evidence_event_ids": assessment.evidence_event_ids,
        }
        evidence.update(evidence_det_meta)

        from .challenge_manager import compute_evidence_hash
        ev_hash = compute_evidence_hash(evidence)

        action_id = f"act_{hashlib.md5(f'{action_key}_{now.timestamp()}'.encode()).hexdigest()[:12]}"

        return DefensiveActionRequest(
            id=action_id,
            assessment_id=assessment.id,
            policy_id=policy.id,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            requested_at_utc=now,
            status=ActionStatus.PROPOSED if requires_approval else ActionStatus.PENDING,
            requires_approval=requires_approval,
            approved_at_utc=None,
            executed_at_utc=None,
            expires_at_utc=expires_at,
            action_key=action_key,
            target_hash=target_hash,
            target_path=target_path,
            result={},
            evidence=evidence,
            error=None,
            challenge_id=None,
            action_mode="dry_run",
            evidence_hash=ev_hash
        )

    def _is_assessment_suppressed(self, assessment: ThreatAssessment) -> bool:
        """Checks if assessment subject is present in trusted items store."""
        # 1. Subject ID check
        if assessment.subject_id and self.action_store.is_item_trusted(assessment.subject_id):
            return True

        # 2. Path / Hash check from signals
        for sig in assessment.signals:
            meta = sig.metadata or {}
            sha = meta.get("sha256") or meta.get("hash")
            if sha and self.action_store.is_item_trusted(sha, item_type="file_hash"):
                return True
            path = meta.get("exe") or meta.get("path") or meta.get("exe_path")
            if path and self.action_store.is_item_trusted(path, item_type="path"):
                return True
            pub = meta.get("publisher")
            if pub and self.action_store.is_item_trusted(pub, item_type="publisher"):
                return True

        return False


# Global singleton instance
policy_engine = PolicyEngine()
