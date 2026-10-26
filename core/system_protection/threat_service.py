"""
NEXUS Shield Phase 3: Threat Monitoring Supervisor & Orchestration Service.

Coordinates:
- Incremental event consumption from Phase 2 ShieldEventStore (checkpoint-backed)
- Periodic ingestion of Phase 1 SecuritySnapshot posture data
- Signal extraction via SignalEngine
- Signal correlation via CorrelationEngine
- Deterministic scoring & assessment via ThreatScoringEngine
- Assessment and signal persistence via ThreatStore
- Threshold alerting and deduplicated notifications via AlertEngine
- Automated expiration and retention pruning

Runs in a non-blocking background daemon thread. Completely read-only and observational.
"""

import os
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Dict, List, Optional

from .event_store import ShieldEventStore, shield_event_store
from .service import SystemProtectionService, system_protection_service
from .threat_models import (
    SecuritySignal,
    ThreatAssessment,
    SecurityAlert,
    ThreatLevel,
    ThreatStatus,
)
from .threat_store import ThreatStore
from .signal_engine import SignalEngine
from .correlation_engine import CorrelationEngine
from .threat_scoring import ThreatScoringEngine
from .alert_engine import AlertEngine
from .policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    ActionAuditEntry,
    TrustedItem,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    TrustScope,
    USBTrustLevel,
    _iso_now,
    _to_iso,
)
from .action_store import ShieldActionStore, shield_action_store
from .policy_engine import PolicyEngine, policy_engine as global_policy_engine
from .action_executor import ActionExecutor, action_executor as global_action_executor
from .approval_service import ApprovalService, approval_service as global_approval_service

logger = logging.getLogger("nexus.shield.threat_service")


class ThreatMonitoringService:
    """Orchestrates Phase 3 threat intelligence, scoring, and alerting."""

    CHECKPOINT_KEY_TS = "last_processed_event_ts"

    def __init__(
        self,
        event_store: Optional[ShieldEventStore] = None,
        threat_store: Optional[ThreatStore] = None,
        posture_service: Optional[SystemProtectionService] = None,
        tick_interval_sec: float = 3.0,
        enable_toast: bool = True,
        action_store: Optional[ShieldActionStore] = None,
        policy_engine: Optional[PolicyEngine] = None,
        action_executor: Optional[ActionExecutor] = None,
        approval_service: Optional[ApprovalService] = None
    ):
        self.event_store = event_store or shield_event_store
        self.threat_store = threat_store or ThreatStore()
        self.posture_service = posture_service or system_protection_service
        self.tick_interval_sec = tick_interval_sec

        self.signal_engine = SignalEngine()
        self.correlation_engine = CorrelationEngine()
        self.scoring_engine = ThreatScoringEngine()
        self.alert_engine = AlertEngine(threat_store=self.threat_store, enable_toast=enable_toast)

        # Phase 4: Policy & Defensive Action Components
        self.action_store = action_store or shield_action_store
        self.policy_engine = policy_engine or (PolicyEngine(action_store=self.action_store) if action_store else global_policy_engine)
        self.action_executor = action_executor or (ActionExecutor(action_store=self.action_store) if action_store else global_action_executor)
        self.approval_service = approval_service or (ApprovalService(action_store=self.action_store, executor=self.action_executor) if action_store else global_approval_service)

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

        # Telemetry & Performance
        self._last_tick_time = 0.0
        self._last_posture_check = 0.0
        self._last_prune_check = 0.0
        self._events_evaluated_total = 0
        self._signals_extracted_total = 0
        self._assessments_updated_total = 0
        self._alerts_generated_total = 0
        self._timings_ms: Dict[str, float] = {
            "signal_extraction_ms": 0.0,
            "correlation_ms": 0.0,
            "scoring_ms": 0.0,
            "persistence_ms": 0.0,
            "total_tick_ms": 0.0,
        }

    # -------------------------------------------------------------------------
    # 1. LIFECYCLE MANAGEMENT
    # -------------------------------------------------------------------------
    def start(self) -> None:
        """Starts the threat evaluation supervisor in a background daemon thread."""
        if self._running:
            return

        # Startup Hash-Chained Audit Ledger Integrity Check (Requirement 13)
        try:
            chain_status = self.action_store.verify_audit_chain()
            if not chain_status.get("valid"):
                logger.warning("[AUDIT INTEGRITY WARNING] NEXUS Shield audit chain verification failed! %s", chain_status)
                print(f"[NEXUS Shield] AUDIT INTEGRITY WARNING: Action audit ledger hash-chain is invalid! Details: {chain_status.get('first_invalid_entry')}")
            else:
                logger.info("NEXUS Shield audit ledger hash-chain verified (%d entries checked).", chain_status.get("entries_checked", 0))
        except Exception as e:
            logger.warning("[AUDIT INTEGRITY WARNING] Error verifying audit chain on startup: %s", e)

        self._running = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._supervision_loop,
            name="NEXUSShieldThreatThread",
            daemon=True
        )
        self._thread.start()
        logger.info("NEXUS Shield Phase 3 Threat Monitoring Service started.")

    def stop(self) -> None:
        """Gracefully signals threat evaluation daemon to terminate."""
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        logger.info("NEXUS Shield Phase 3 Threat Monitoring Service stopped.")

    def _supervision_loop(self) -> None:
        """Continuous non-blocking supervision loop."""
        while not self._stop_event.is_set():
            t0 = time.time()
            try:
                self.evaluate_cycle()
            except Exception as e:
                logger.error(f"Unexpected error in threat evaluation loop: {e}", exc_info=True)

            self._timings_ms["total_tick_ms"] = round((time.time() - t0) * 1000.0, 2)
            self._stop_event.wait(timeout=self.tick_interval_sec)

    # -------------------------------------------------------------------------
    # 2. EVALUATION CYCLE (Section 30, 31, 33)
    # -------------------------------------------------------------------------
    def evaluate_cycle(self) -> Dict[str, Any]:
        """
        Executes a single incremental threat scoring cycle:
        1. Fetch new Phase 2 events since checkpoint
        2. Ingest Phase 1 posture data periodically
        3. Extract signals -> Correlate -> Score -> Store -> Alert
        4. Expire aged assessments
        """
        cycle_start = time.time()
        new_signals: List[SecuritySignal] = []

        # 1. Fetch new events from Phase 2 EventStore since checkpoint
        last_ts = self.threat_store.get_checkpoint(self.CHECKPOINT_KEY_TS)
        new_events = self.event_store.get_events(since=last_ts, limit=150)

        # Signal Extraction
        t_sig_start = time.time()
        latest_event_ts = last_ts

        for ev in new_events:
            self._events_evaluated_total += 1
            sigs = self.signal_engine.extract_signals_from_event(ev)
            if sigs:
                new_signals.extend(sigs)
                self._signals_extracted_total += len(sigs)

            ev_ts_str = ev.timestamp_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            if not latest_event_ts or ev_ts_str > latest_event_ts:
                latest_event_ts = ev_ts_str

        # 2. Ingest Phase 1 Posture Telemetry (every ~30 seconds)
        if (cycle_start - self._last_posture_check) >= 30.0:
            self._last_posture_check = cycle_start
            try:
                snapshot = self.posture_service.get_security_snapshot(force_refresh=False)
                posture_sigs = self.signal_engine.extract_signals_from_posture(snapshot)
                if posture_sigs:
                    new_signals.extend(posture_sigs)
                    self._signals_extracted_total += len(posture_sigs)
            except Exception as pe:
                logger.debug(f"Posture snapshot evaluation error (non-fatal): {pe}")

        self._timings_ms["signal_extraction_ms"] = round((time.time() - t_sig_start) * 1000.0, 2)

        # 3. Correlation Engine
        t_corr_start = time.time()
        active_clusters = self.correlation_engine.ingest_signals(new_signals)
        self._timings_ms["correlation_ms"] = round((time.time() - t_corr_start) * 1000.0, 2)

        # 4. Scoring Engine & Persistence
        t_score_start = time.time()
        updated_assessments = []

        for cluster in active_clusters:
            # Check if an existing assessment exists for this subject to maintain stability
            existing = self.threat_store.get_assessment_by_subject(cluster.subject_type, cluster.subject_id or "")
            assessment = self.scoring_engine.evaluate_cluster(cluster, existing_assessment=existing)
            self.threat_store.save_assessment(assessment)
            self._assessments_updated_total += 1
            updated_assessments.append(assessment)

            # 5. Alert Engine Evaluation
            alert = self.alert_engine.process_assessment(assessment)
            if alert:
                self._alerts_generated_total += 1

            # 5.5 Policy Engine Evaluation (Phase 4)
            try:
                actions = self.policy_engine.evaluate_assessment(assessment)
                for action in actions:
                    if not action.requires_approval and action.status == ActionStatus.PENDING:
                        self.action_executor.execute_action(action, actor="preapproved_security_policy")
            except Exception as e:
                logger.warning("Error evaluating security policies for assessment %s: %s", assessment.id, e)

        self._timings_ms["scoring_ms"] = round((time.time() - t_score_start) * 1000.0, 2)

        # Stale action request expiration (Phase 4)
        try:
            self.action_store.expire_stale_requests()
        except Exception:
            pass

        # 6. Checkpoint Persistence
        if latest_event_ts and latest_event_ts != last_ts:
            self.threat_store.set_checkpoint(self.CHECKPOINT_KEY_TS, latest_event_ts)

        # 7. Expiration & Retention Pruning (every ~5 minutes)
        if (cycle_start - self._last_prune_check) >= 300.0:
            self._last_prune_check = cycle_start
            self.threat_store.prune_and_expire()

        self._last_tick_time = cycle_start
        return {
            "new_events": len(new_events),
            "new_signals": len(new_signals),
            "active_clusters": len(active_clusters),
            "updated_assessments": len(updated_assessments),
            "timings_ms": self._timings_ms
        }

    tick = evaluate_cycle

    # -------------------------------------------------------------------------
    # 3. READ-ONLY QUERY INTERFACES FOR FLASK API
    # -------------------------------------------------------------------------
    def get_threat_assessments(
        self,
        status: Optional[str] = None,
        level: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        assessments = self.threat_store.get_assessments(status=status, level=level, limit=limit)
        return [a.to_dict() for a in assessments]

    def get_active_threats(self, limit: int = 50) -> List[Dict[str, Any]]:
        threats = self.threat_store.get_active_threats(limit=limit)
        return [t.to_dict() for t in threats]

    def get_threat_by_id(self, threat_id: str) -> Optional[Dict[str, Any]]:
        a = self.threat_store.get_assessment(threat_id)
        return a.to_dict() if a else None

    def get_alerts(self, acknowledged: Optional[bool] = None, limit: int = 50) -> List[Dict[str, Any]]:
        alerts = self.threat_store.get_alerts(acknowledged=acknowledged, limit=limit)
        return [al.to_dict() for al in alerts]

    def acknowledge_alert(self, alert_id: str) -> bool:
        return self.threat_store.acknowledge_alert(alert_id)

    def get_risk_summary(self) -> Dict[str, Any]:
        summary = self.threat_store.get_risk_summary()
        summary["current_risk_level"] = summary.get("overall_risk", "INFO")
        summary["highest_threat_score"] = summary.get("highest_score", 0)
        summary["active_assessments_count"] = summary.get("active_assessments", 0)
        summary["evaluated_events_count"] = self._events_evaluated_total
        return summary

    def get_health_status(self) -> Dict[str, Any]:
        risk = self.get_risk_summary()
        checkpoint = self.threat_store.get_checkpoint(self.CHECKPOINT_KEY_TS)
        return {
            "running": self._running,
            "last_tick_at": datetime.fromtimestamp(self._last_tick_time, tz=timezone.utc).isoformat() if self._last_tick_time > 0 else None,
            "events_evaluated_total": self._events_evaluated_total,
            "signals_extracted_total": self._signals_extracted_total,
            "assessments_updated_total": self._assessments_updated_total,
            "alerts_generated_total": self._alerts_generated_total,
            "checkpoint_ts": checkpoint,
            "last_processed_ts": checkpoint,
            "active_assessments_count": risk.get("active_assessments_count", 0),
            "active_alerts_count": risk.get("active_alerts_count", 0),
            "timings_ms": self._timings_ms,
        }

    # -------------------------------------------------------------------------
    # 4. PHASE 4: DEFENSIVE ACTIONS & POLICY APIS
    # -------------------------------------------------------------------------
    def get_policies(self) -> List[Dict[str, Any]]:
        policies = self.action_store.list_policies()
        return [p.to_dict() for p in policies]

    def set_policy_enabled(self, policy_id: str, enabled: bool) -> bool:
        updated = self.action_store.set_policy_enabled(policy_id, enabled)
        if updated and not enabled:
            # Policy changes invalidate pending approvals and challenges (Requirement 18)
            pending = self.action_store.list_pending_actions()
            for a in pending:
                if a.policy_id == policy_id:
                    self.action_store.update_action_status(a.id, ActionStatus.CANCELLED, error="Policy disabled by owner.")
                    self.approval_service.challenge_manager.revoke_challenges_for_action(a.id, reason="policy_disabled")
        return updated

    def set_policy_mode(self, policy_id: str, mode: str) -> bool:
        return self.action_store.set_policy_mode(policy_id, mode)

    def get_actions(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        actions = self.action_store.list_actions(status=status, limit=limit)
        return [a.to_dict() for a in actions]

    def get_pending_actions(self) -> List[Dict[str, Any]]:
        actions = self.action_store.list_pending_actions()
        return [a.to_dict() for a in actions]

    def get_action_by_id(self, action_id: str) -> Optional[Dict[str, Any]]:
        a = self.action_store.get_action_request(action_id)
        return a.to_dict() if a else None

    def request_approval_challenge(
        self,
        action_id: str,
        session_id: str,
        owner_username: str,
        expires_in_sec: int = 300
    ) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], str]:
        return self.approval_service.request_approval_challenge(
            action_id=action_id,
            session_id=session_id,
            owner_username=owner_username,
            expires_in_sec=expires_in_sec
        )

    def approve_action(
        self,
        action_id: str,
        challenge_token: Optional[str] = None,
        session_id: str = "",
        owner_username: str = "user"
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, req, msg = self.approval_service.approve_action(
            action_id=action_id,
            challenge_token=challenge_token,
            session_id=session_id,
            owner_username=owner_username
        )
        return ok, req.to_dict() if req else None, msg

    def reject_action(
        self,
        action_id: str,
        reason: str = "User dismissed",
        session_id: str = "",
        actor: str = "user"
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, req, msg = self.approval_service.reject_action(
            action_id=action_id,
            reason=reason,
            session_id=session_id,
            actor=actor
        )
        return ok, req.to_dict() if req else None, msg

    def get_audit_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        entries = self.action_store.get_audit_history(limit=limit)
        return [e.to_dict() for e in entries]

    def get_trusted_items(self) -> List[Dict[str, Any]]:
        items = self.action_store.get_trusted_items()
        return [i.to_dict() for i in items]

    def add_trusted_item(
        self,
        identifier: str,
        item_type: str = "file_hash",
        scope: str = "UNTIL_FILE_CHANGES",
        label: str = "Trusted Item",
        metadata: Optional[Dict[str, Any]] = None
    ) -> bool:
        import hashlib
        item = TrustedItem(
            id=f"trust_{hashlib.md5(f'{identifier}_{scope}'.encode()).hexdigest()[:12]}",
            item_type=item_type,
            identifier=identifier,
            scope=scope,
            label=label,
            created_at_utc=_iso_now(),
            expires_at_utc=None,
            metadata=metadata or {}
        )
        return self.action_store.add_trusted_item(item)

    def remove_trusted_item(self, item_id: str) -> bool:
        return self.action_store.remove_trusted_item(item_id)

    def get_action_mode(self) -> str:
        return self.action_executor.mode

    def set_action_mode(self, mode: str, confirm_live_protection: bool = False) -> Tuple[bool, str]:
        """
        Switches between 'dry_run' and 'live' defensive protection modes.
        Enforces explicit user confirmation before enabling live mode (Requirements 14, 16).
        Does NOT alter or enable any policies (Requirement 15).
        """
        if mode not in ("dry_run", "live"):
            return False, "Mode must be 'dry_run' or 'live'"

        if mode == "live" and not confirm_live_protection:
            return False, "Enabling live protection requires explicit user confirmation via confirm_live_protection: true"

        self.action_executor.set_mode(mode)
        logger.info("NEXUS Shield action mode updated to: %s (policies unchanged)", mode)
        return True, f"Action mode updated to {mode}"

    def verify_audit_chain(self) -> Dict[str, Any]:
        """Cryptographically verifies the append-only hash-chained audit ledger."""
        return self.action_store.verify_audit_chain()

    def request_manual_quick_scan(self, requester: str = "user") -> Tuple[bool, Dict[str, Any]]:
        """Handles manual user request for a Microsoft Defender Quick Scan."""
        import hashlib
        req_id = f"act_quick_{hashlib.md5(f'manual_quick_{time.time()}'.encode()).hexdigest()[:10]}"
        action_req = DefensiveActionRequest(
            id=req_id,
            assessment_id="manual_request",
            policy_id=None,
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="local_pc",
            requested_at_utc=_iso_now(),
            status=ActionStatus.APPROVED,
            requires_approval=False,
            approved_at_utc=_iso_now(),
            action_key=f"manual_quick_{req_id}",
            evidence={"requester": requester, "reason": "User manual quick scan request"}
        )
        self.action_store.create_action_request(action_req)
        executed = self.action_executor.execute_action(action_req, actor=requester)
        return executed.status == ActionStatus.SUCCEEDED, executed.to_dict()

    def ask_intelligence(self, question: str, context: Optional[dict] = None, detail: str = "standard", session_id: str = "default", use_llm: bool = True) -> Dict[str, Any]:
        """Routes a question through Phase 5 Jarvis security intelligence."""
        from .intelligence import shield_intelligence_service
        explanation = shield_intelligence_service.ask(question, context=context, detail=detail, session_id=session_id, use_llm=use_llm)
        return explanation.to_dict()

    def get_intelligence_briefing(self, window_minutes: int = 60, detail: str = "standard") -> Dict[str, Any]:
        """Generates a Phase 5 multi-phase security briefing."""
        from .intelligence import shield_intelligence_service
        briefing = shield_intelligence_service.get_briefing(window_minutes=window_minutes, detail=detail)
        return briefing.to_dict()



# Global singleton instance (disarmed in unconfigured test mode)
if os.environ.get("NEXUS_TEST_MODE") != "1" or os.environ.get("NEXUS_SHIELD_DIR") or os.environ.get("NEXUS_SHIELD_THREATS_DB"):
    threat_monitoring_service = ThreatMonitoringService()
else:
    threat_monitoring_service = None
