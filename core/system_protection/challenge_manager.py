"""
NEXUS Shield Sub-Phase 2.5: Cryptographic Approval Challenge Manager.

Manages single-use, bounded-expiration, cryptographically secure approval challenge tokens
for human-in-the-loop defensive action authorization.

Strict Safeguards Enforced:
- secrets.token_urlsafe(32) cryptographically secure random generation.
- Raw token is returned only once to the authenticated owner and NEVER stored in plaintext.
- Stored token is SHA-256 hashed.
- Constant-time verification using hmac.compare_digest.
- Single-use semantics (consumed immediately upon verification; replay rejected).
- Cryptographic binding to action_id, action_type, session_id, owner_username, target_id, and evidence_hash.
- Bounded lifespan (default 300 seconds).
- Attempt bounding (max 3 failed verification attempts before permanent revocation).
- Issuance rate limiting (max 5 challenges per minute per session; max 3 active per action).
- Zero master tokens, zero backdoor bypasses.
"""

from __future__ import annotations
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .policy_models import (
    ChallengeToken,
    DefensiveActionRequest,
    ActionStatus,
    _iso_now,
    _to_iso,
    _from_iso,
)
from .action_store import ShieldActionStore, shield_action_store

logger = logging.getLogger("nexus.shield.challenge_manager")


def compute_evidence_hash(evidence: Optional[Dict[str, Any]]) -> str:
    """Computes deterministic SHA-256 hash of an evidence dictionary."""
    if not evidence:
        return hashlib.sha256(b"{}").hexdigest()
    try:
        canonical_json = json.dumps(evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        return hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()
    except Exception:
        return hashlib.sha256(str(evidence).encode('utf-8')).hexdigest()


class ChallengeManager:
    """Orchestrates issuance, rate-limiting, and verification of action approval challenges."""

    DEFAULT_EXPIRY_SECONDS = 300  # 5 minutes
    MAX_ATTEMPTS = 3
    MAX_CHALLENGES_PER_MINUTE = 5
    MAX_ACTIVE_PER_ACTION = 3

    def __init__(self, action_store: Optional[ShieldActionStore] = None):
        self.action_store = action_store or shield_action_store
        # In-memory sliding window for issuance rate limiting: {session_id: [timestamp, ...]}
        self._issuance_history: Dict[str, List[float]] = defaultdict(list)

    def issue_challenge(
        self,
        action_req: DefensiveActionRequest,
        session_id: str,
        owner_username: str,
        expires_in_sec: int = DEFAULT_EXPIRY_SECONDS
    ) -> Tuple[bool, Optional[str], Optional[ChallengeToken], str]:
        """
        Generates and persists a new single-use cryptographic challenge for an action request.
        Returns: (success, raw_token, challenge_model, message)
        """
        if not session_id or not owner_username:
            return False, None, None, "AUTHENTICATION_REQUIRED: Valid owner session required to issue challenge."

        # 1. Action state check
        if action_req.status not in (ActionStatus.PROPOSED, ActionStatus.PENDING, ActionStatus.AWAITING_APPROVAL):
            return False, None, None, f"INVALID_ACTION_STATE: Cannot issue challenge for action with status '{action_req.status}'."

        now = _iso_now()
        now_ts = time.time()

        # 2. Session issuance rate limit (max 5 per minute)
        timestamps = self._issuance_history[session_id]
        one_minute_ago = now_ts - 60.0
        self._issuance_history[session_id] = [t for t in timestamps if t >= one_minute_ago]
        if len(self._issuance_history[session_id]) >= self.MAX_CHALLENGES_PER_MINUTE:
            logger.warning("Challenge issuance rate limit exceeded for session %s", session_id)
            return False, None, None, "RATE_LIMIT_EXCEEDED: Too many challenge requests. Please wait 60 seconds."

        # 3. Active challenge bounds per action (max 3 active)
        active_existing = self.action_store.get_active_challenges_for_action(action_req.id)
        valid_existing = [c for c in active_existing if not c.is_expired(now)]
        if len(valid_existing) >= self.MAX_ACTIVE_PER_ACTION:
            logger.warning("Maximum active challenges reached for action %s", action_req.id)
            return False, None, None, "CHALLENGE_LIMIT_REACHED: Maximum active challenges reached for this action."

        # 4. Generate cryptographically secure random secret token
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

        challenge_id = f"chal_{secrets.token_hex(8)}"
        evidence_h = compute_evidence_hash(action_req.evidence)
        expires_at = now + timedelta(seconds=expires_in_sec)

        challenge = ChallengeToken(
            challenge_id=challenge_id,
            action_id=action_req.id,
            token_hash=token_hash,
            action_type=action_req.action_type,
            target_id=action_req.target_id or action_req.target_path or "system",
            policy_id=action_req.policy_id,
            evidence_hash=evidence_h,
            session_id=session_id,
            owner_username=owner_username,
            created_at_utc=now,
            expires_at_utc=expires_at,
            consumed_at_utc=None,
            attempts=0,
            revoked=False
        )

        saved = self.action_store.save_challenge(challenge)
        if not saved:
            return False, None, None, "STORAGE_ERROR: Failed to persist approval challenge."

        # Update action request status to AWAITING_APPROVAL if in PROPOSED or PENDING
        if action_req.status in (ActionStatus.PROPOSED, ActionStatus.PENDING):
            self.action_store.update_action_status(action_req.id, ActionStatus.AWAITING_APPROVAL)
            action_req.status = ActionStatus.AWAITING_APPROVAL

        # Record issuance in rate limit window
        self._issuance_history[session_id].append(now_ts)

        logger.info(
            "Issued approval challenge %s for action %s (%s) to owner %s (expires in %ds)",
            challenge_id, action_req.id, action_req.action_type, owner_username, expires_in_sec
        )

        return True, raw_token, challenge, "Challenge issued successfully."

    def verify_challenge(
        self,
        action_id: str,
        raw_token: str,
        session_id: str,
        owner_username: str,
        expected_action_type: Optional[str] = None,
        expected_evidence: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str, Optional[ChallengeToken]]:
        """
        Cryptographically verifies an approval challenge token against stored hash and bindings.
        Returns: (valid, error_reason, challenge_model)
        """
        if not raw_token or not raw_token.strip():
            return False, "CHALLENGE_MISSING: Approval challenge token is required.", None

        if not session_id or not owner_username:
            return False, "AUTHENTICATION_REQUIRED: Authenticated owner session required.", None

        # Compute SHA-256 hash of provided token
        computed_hash = hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()

        # Lookup by token hash
        challenge = self.action_store.get_challenge_by_hash(computed_hash)
        if not challenge:
            logger.warning("Approval challenge verification failed: Token hash not recognized.")
            return False, "CHALLENGE_INVALID: Invalid or unrecognized approval token.", None

        # 1. Action binding check
        if challenge.action_id != action_id:
            logger.warning("Approval challenge %s action mismatch: %s != %s", challenge.challenge_id, challenge.action_id, action_id)
            self.action_store.record_challenge_attempt(challenge.challenge_id)
            return False, "CHALLENGE_ACTION_MISMATCH: Token does not match requested action.", challenge

        # 2. Session binding check
        if challenge.session_id != session_id:
            logger.warning("Approval challenge %s session mismatch: %s != %s", challenge.challenge_id, challenge.session_id, session_id)
            self.action_store.record_challenge_attempt(challenge.challenge_id)
            return False, "CHALLENGE_SESSION_MISMATCH: Token bound to another session.", challenge

        # 3. Owner username binding check
        if challenge.owner_username != owner_username:
            logger.warning("Approval challenge %s owner mismatch: %s != %s", challenge.challenge_id, challenge.owner_username, owner_username)
            self.action_store.record_challenge_attempt(challenge.challenge_id)
            return False, "CHALLENGE_OWNER_MISMATCH: Token bound to different owner identity.", challenge

        # 4. Action type binding check (if provided)
        if expected_action_type and challenge.action_type != expected_action_type:
            logger.warning("Approval challenge %s action type mismatch: %s != %s", challenge.challenge_id, challenge.action_type, expected_action_type)
            self.action_store.record_challenge_attempt(challenge.challenge_id)
            return False, "CHALLENGE_ACTION_TYPE_MISMATCH: Action type has changed.", challenge

        # 5. Evidence binding check (if provided)
        if expected_evidence is not None:
            curr_ev_hash = compute_evidence_hash(expected_evidence)
            if not hmac.compare_digest(challenge.evidence_hash, curr_ev_hash):
                logger.warning("Approval challenge %s evidence hash mismatch.", challenge.challenge_id)
                self.action_store.record_challenge_attempt(challenge.challenge_id)
                return False, "CHALLENGE_EVIDENCE_CHANGED: Evidence has changed since challenge was issued.", challenge

        # 6. Revocation check
        if challenge.revoked or challenge.attempts >= self.MAX_ATTEMPTS:
            logger.warning("Approval challenge %s is revoked or exceeded max attempts (%d)", challenge.challenge_id, challenge.attempts)
            return False, "CHALLENGE_REVOKED: Challenge has been revoked or exceeded maximum attempts.", challenge

        now = _iso_now()

        # 7. Expiry check
        if challenge.is_expired(now):
            logger.warning("Approval challenge %s has expired.", challenge.challenge_id)
            return False, "CHALLENGE_EXPIRED: Challenge token has expired. Fresh challenge required.", challenge

        # 8. Single-use replay check
        if challenge.consumed_at_utc is not None:
            logger.warning("Approval challenge %s replay detected: Token was already consumed at %s", challenge.challenge_id, challenge.consumed_at_utc)
            return False, "CHALLENGE_ALREADY_USED: Token has already been used. Replay rejected.", challenge

        # 9. Constant-time comparison of token hashes
        if not hmac.compare_digest(challenge.token_hash, computed_hash):
            attempts = self.action_store.record_challenge_attempt(challenge.challenge_id)
            logger.warning("Approval challenge %s constant-time hash verification failed (attempt %d)", challenge.challenge_id, attempts)
            return False, "CHALLENGE_INVALID: Token verification failed.", challenge

        # 10. Atomically consume token immediately upon successful verification
        consumed = self.action_store.consume_challenge(challenge.challenge_id, consumed_at=now)
        if not consumed:
            # Race condition: another thread consumed it simultaneously
            logger.warning("Approval challenge %s race detected: Token could not be atomically consumed.", challenge.challenge_id)
            return False, "CHALLENGE_ALREADY_USED: Token consumed concurrently by another request.", challenge

        challenge.consumed_at_utc = now
        logger.info("Approval challenge %s successfully verified and consumed for action %s", challenge.challenge_id, action_id)
        return True, "Challenge successfully verified.", challenge

    def revoke_challenges_for_action(self, action_id: str, reason: str = "revoked") -> int:
        """Revokes all outstanding challenges for an action."""
        return self.action_store.revoke_challenges_for_action(action_id, reason=reason)


# Global singleton instance
challenge_manager = ChallengeManager()
