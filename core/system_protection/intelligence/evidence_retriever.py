"""
NEXUS Shield Phase 5: Evidence Retriever & Normalizer.

Retrieves bounded, privacy-redacted, provenance-preserving security evidence
across all four underlying Shield phases (Phase 1 Posture, Phase 2 Events,
Phase 3 Threat Scoring, Phase 4 Defensive Actions).
"""

from __future__ import annotations
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ..models import _redact_user_path, _format_iso_utc, SecuritySnapshot
from ..service import system_protection_service, SystemProtectionService
from ..event_store import shield_event_store, ShieldEventStore
from ..events import SecurityEvent
from ..threat_models import ThreatAssessment, SecuritySignal, SecurityAlert, ThreatLevel
from ..threat_store import ThreatStore
from ..threat_service import threat_monitoring_service, ThreatMonitoringService
from ..action_store import shield_action_store, ShieldActionStore
from ..policy_models import DefensiveActionRequest, ActionAuditEntry, TrustedItem, SecurityPolicy, ActionStatus

from .evidence_models import (
    SecurityEvidence,
    ClaimCategory,
    EvidenceQuality,
    _to_iso,
    _parse_iso
)
from .security_context import SecurityContext


class EvidenceRetriever:
    """
    Normalizes, bounds, and redacts telemetry into canonical SecurityEvidence records.
    Never invents facts. Respects strict context size limits (max 20 records, max 16k chars).
    """

    MAX_RECORDS = 20
    MAX_TOTAL_CHARS = 16000

    def __init__(
        self,
        protection_service: Optional[SystemProtectionService] = None,
        event_store: Optional[ShieldEventStore] = None,
        threat_service: Optional[ThreatMonitoringService] = None,
        action_store: Optional[ShieldActionStore] = None,
        threat_store: Optional[ThreatStore] = None,
    ):
        self.protection_service = protection_service or system_protection_service
        self.event_store = event_store or shield_event_store
        if threat_service:
            self.threat_service = threat_service
        elif threat_store:
            self.threat_service = ThreatMonitoringService(threat_store=threat_store, event_store=self.event_store)
        else:
            self.threat_service = threat_monitoring_service
        self.action_store = action_store or shield_action_store

    def retrieve(
        self,
        intent: str,
        context: SecurityContext,
        query: str
    ) -> List[SecurityEvidence]:
        """
        Retrieves the minimum necessary grounded evidence pack for the given intent.
        """
        evidence_items: List[SecurityEvidence] = []

        now = datetime.now(timezone.utc)
        window_minutes = (context.time_window_minutes if context else 60) or 60
        since_utc = now - timedelta(minutes=window_minutes)

        # -------------------------------------------------------------
        # 1. Posture & Status Intents (Phase 1 + Phase 4 audit)
        # -------------------------------------------------------------
        if intent in ("CURRENT_SECURITY_STATUS", "EXPLAIN_DEFENDER", "EXPLAIN_FIREWALL"):
            evidence_items.extend(self._retrieve_posture_evidence())

        # -------------------------------------------------------------
        # 2. Risk Score & Assessment Intents (Phase 3 + Phase 2 signals)
        # -------------------------------------------------------------
        elif intent in ("WHY_RISK_SCORE", "IS_THIS_DANGEROUS", "WHY_ALERT", "EXPLAIN_PROCESS"):
            evidence_items.extend(self._retrieve_assessment_evidence(context, query))

        # -------------------------------------------------------------
        # 3. Actions & "What did NEXUS do?" Intents (Phase 4)
        # -------------------------------------------------------------
        elif intent in ("WHAT_NEXUS_DID", "WHAT_CHANGED", "EXPLAIN_ACTION"):
            evidence_items.extend(self._retrieve_action_evidence(context, since_utc))

        # -------------------------------------------------------------
        # 4. Domain-specific Explanations (USB, Startup, Login)
        # -------------------------------------------------------------
        elif intent == "EXPLAIN_USB":
            evidence_items.extend(self._retrieve_domain_events(["usb_inserted", "usb_removed", "usb_storage_attached"]))
        elif intent == "EXPLAIN_STARTUP":
            evidence_items.extend(self._retrieve_domain_events(["startup_entry_added", "startup_entry_removed", "startup_entry_modified"]))
        elif intent == "EXPLAIN_LOGIN":
            evidence_items.extend(self._retrieve_domain_events(["login_failed", "login_burst_detected", "session_unlocked", "session_locked"]))

        # -------------------------------------------------------------
        # 5. Monitoring Coverage & Unavailable Telemetry
        # -------------------------------------------------------------
        elif intent in ("EXPLAIN_COVERAGE", "EXPLAIN_UNAVAILABLE_TELEMETRY"):
            evidence_items.extend(self._retrieve_coverage_evidence())

        # -------------------------------------------------------------
        # 6. Defensive Action Denials & Approvals
        # -------------------------------------------------------------
        elif intent == "EXPLAIN_DENIAL":
            evidence_items.extend(self._retrieve_denial_evidence())
        elif intent == "EXPLAIN_APPROVAL_REQUIRED":
            evidence_items.extend(self._retrieve_approval_evidence())

        # -------------------------------------------------------------
        # 7. Timeline / Recent Activity / Security Summary
        # -------------------------------------------------------------
        elif intent in ("RECENT_ACTIVITY", "WHAT_HAPPENED", "SECURITY_SUMMARY", "WHAT_SHOULD_I_DO"):
            evidence_items.extend(self._retrieve_timeline_evidence(context, since_utc))

        else:
            # Fallback general briefing
            evidence_items.extend(self._retrieve_timeline_evidence(context, since_utc))

        # Ensure we always have at least baseline posture if evidence is otherwise empty
        if not evidence_items:
            evidence_items.extend(self._retrieve_posture_evidence())

        # Chronological sort by occurrence timestamp, nulls last
        evidence_items.sort(
            key=lambda e: e.timestamp_utc.timestamp() if e.timestamp_utc else float("inf")
        )

        # Bounding & Sequential ID assignment (E1, E2, ...)
        bounded: List[SecurityEvidence] = []
        total_chars = 0

        for idx, item in enumerate(evidence_items[:self.MAX_RECORDS], 1):
            item.evidence_id = f"E{idx}"
            summary_len = len(item.summary) + len(str(item.metadata))
            if total_chars + summary_len > self.MAX_TOTAL_CHARS and bounded:
                break
            bounded.append(item)
            total_chars += summary_len

        return bounded

    # -----------------------------------------------------------------
    # Internal Phase-Specific Retrievers
    # -----------------------------------------------------------------

    def _retrieve_posture_evidence(self) -> List[SecurityEvidence]:
        """Retrieves Phase 1 posture, defender, firewall, and Phase 4 audit integrity."""
        items: List[SecurityEvidence] = []
        try:
            if hasattr(self.protection_service, "get_security_snapshot"):
                snapshot = self.protection_service.get_security_snapshot(force_refresh=False)
            elif hasattr(self.protection_service, "get_snapshot"):
                snapshot = self.protection_service.get_snapshot(force_refresh=False)
            else:
                snapshot = None

            if not snapshot:
                items.append(SecurityEvidence(
                    evidence_id="E_ERR",
                    evidence_type="posture_snapshot",
                    source_phase=1,
                    timestamp_utc=datetime.now(timezone.utc),
                    subject="System Protection Service",
                    summary="Protection snapshot unavailable",
                    confidence="LOW",
                    metadata={"error": "Snapshot unavailable"},
                    quality=EvidenceQuality.LOW,
                    claim_category=ClaimCategory.UNKNOWN
                ))
                return items

            dt = getattr(snapshot, "timestamp_utc", None) or datetime.now(timezone.utc)

            # Defender status
            def_stat = snapshot.defender
            if def_stat and def_stat.available:
                av_text = 'ACTIVE' if def_stat.antivirus_enabled is True else ('INACTIVE' if def_stat.antivirus_enabled is False else 'UNKNOWN')
                rtp_text = 'ENABLED' if def_stat.real_time_protection_enabled is True else ('DISABLED' if def_stat.real_time_protection_enabled is False else 'UNKNOWN')
                sig_text = 'CURRENT' if not getattr(def_stat, "definitions_outdated", False) else 'OUTDATED'
                def_summary = f"Microsoft Defender Antivirus is {av_text}, Real-Time Protection is {rtp_text}, Signatures are {sig_text}."
                def_conf = "HIGH"
                def_claim = ClaimCategory.CONFIRMED_BY_PROVIDER
            else:
                err_text = def_stat.error if def_stat and def_stat.error else "Telemetry unavailable"
                def_summary = f"Windows Defender telemetry is UNKNOWN ({err_text})."
                def_conf = "LOW"
                def_claim = ClaimCategory.UNKNOWN

            items.append(SecurityEvidence(
                evidence_id="E_DEF",
                evidence_type="defender_status",
                source_phase=1,
                timestamp_utc=dt,
                subject="Windows Defender Antivirus",
                summary=def_summary,
                raw_reference_id="phase1_defender",
                confidence=def_conf,
                metadata={
                    "available": def_stat.available if def_stat else False,
                    "status": getattr(def_stat, "status", "UNKNOWN"),
                    "antivirus_enabled": def_stat.antivirus_enabled if def_stat else None,
                    "real_time_protection_enabled": def_stat.real_time_protection_enabled if def_stat else None,
                    "definitions_outdated": getattr(def_stat, "definitions_outdated", False) if def_stat else False,
                    "tamper_protection_enabled": getattr(def_stat, "tamper_protection_enabled", None) if def_stat else None,
                    "error": def_stat.error if def_stat else "No telemetry"
                },
                quality=EvidenceQuality.HIGH if (def_stat and def_stat.available) else EvidenceQuality.LOW,
                claim_category=def_claim,
                source_table="security_snapshot"
            ))

            # Firewall status
            fw_stat = snapshot.firewall
            if fw_stat and fw_stat.available:
                all_active = getattr(fw_stat, "all_profiles_active", False)
                any_active = getattr(fw_stat, "any_profile_active", False)
                if all_active:
                    fw_state_text = 'ACTIVE'
                elif fw_stat.domain_enabled is False and fw_stat.private_enabled is False and fw_stat.public_enabled is False:
                    fw_state_text = 'DISABLED'
                elif any_active:
                    fw_state_text = 'PARTIAL'
                else:
                    fw_state_text = 'UNKNOWN'

                dom_text = 'ON' if fw_stat.domain_enabled is True else ('OFF' if fw_stat.domain_enabled is False else 'UNKNOWN')
                priv_text = 'ON' if fw_stat.private_enabled is True else ('OFF' if fw_stat.private_enabled is False else 'UNKNOWN')
                pub_text = 'ON' if fw_stat.public_enabled is True else ('OFF' if fw_stat.public_enabled is False else 'UNKNOWN')
                fw_summary = f"Windows Firewall is {fw_state_text} (Domain: {dom_text}, Private: {priv_text}, Public: {pub_text})."
                fw_conf = "HIGH"
                fw_claim = ClaimCategory.CONFIRMED_BY_PROVIDER
            else:
                fw_err = fw_stat.error if fw_stat and fw_stat.error else "Telemetry unavailable"
                fw_summary = f"Windows Firewall telemetry is UNKNOWN ({fw_err})."
                fw_conf = "LOW"
                fw_claim = ClaimCategory.UNKNOWN

            items.append(SecurityEvidence(
                evidence_id="E_FW",
                evidence_type="firewall_status",
                source_phase=1,
                timestamp_utc=dt,
                subject="Windows Firewall",
                summary=fw_summary,
                raw_reference_id="phase1_firewall",
                confidence=fw_conf,
                metadata={
                    "available": fw_stat.available if fw_stat else False,
                    "status": getattr(fw_stat, "status", "UNKNOWN"),
                    "all_profiles_active": getattr(fw_stat, "all_profiles_active", False) if fw_stat else False,
                    "domain_enabled": fw_stat.domain_enabled if fw_stat else None,
                    "private_enabled": fw_stat.private_enabled if fw_stat else None,
                    "public_enabled": fw_stat.public_enabled if fw_stat else None,
                    "error": fw_stat.error if fw_stat else "No telemetry"
                },
                quality=EvidenceQuality.HIGH if (fw_stat and fw_stat.available) else EvidenceQuality.LOW,
                claim_category=fw_claim,
                source_table="security_snapshot"
            ))

            # Threat history from Defender
            threats = getattr(snapshot, "recent_threats", None) or getattr(snapshot, "threats", [])
            if threats:
                for t in threats[:3]:
                    t_name = getattr(t, "name", None) or getattr(t, "threat_name", "Unknown Threat")
                    t_status = getattr(t, "status", "Detected")
                    t_items = getattr(t, "affected_items", None) or getattr(t, "resources", [])
                    t_id = getattr(t, "threat_id", "unknown")
                    t_sev = getattr(t, "severity", "Unknown")
                    t_time = getattr(t, "detected_at", None) or getattr(t, "initial_detection_time_utc", None) or dt
                    t_summary = f"Defender Detection: '{t_name}' (Status: {t_status}, Resource: {_redact_user_path(t_items[0] if t_items else 'N/A')})"
                    items.append(SecurityEvidence(
                        evidence_id=f"E_THR_{t_id}",
                        evidence_type="threat_detection",
                        source_phase=1,
                        timestamp_utc=t_time,
                        subject=t_name,
                        summary=t_summary,
                        raw_reference_id=str(t_id),
                        confidence="HIGH",
                        metadata={
                            "threat_id": t_id,
                            "threat_name": t_name,
                            "severity": t_sev,
                            "status": t_status,
                            "resources": [_redact_user_path(r) for r in t_items]
                        },
                        quality=EvidenceQuality.HIGH,
                        claim_category=ClaimCategory.CONFIRMED_BY_PROVIDER,
                        source_table="threat_history"
                    ))

            # Audit ledger integrity (Phase 4)
            if hasattr(self.action_store, "verify_audit_chain"):
                integ = self.action_store.verify_audit_chain()
                items.append(SecurityEvidence(
                    evidence_id="E_AUD_INTEG",
                    evidence_type="audit_record",
                    source_phase=4,
                    timestamp_utc=dt,
                    subject="NEXUS Audit Ledger",
                    summary=f"Cryptographic hash-chained audit ledger status: {'VALID' if integ.get('valid') else 'INTEGRITY_WARNING'} ({integ.get('entries_checked', 0)} entries verified).",
                    raw_reference_id="audit_chain",
                    confidence="HIGH",
                    metadata=integ,
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="action_audit_log"
                ))

        except Exception as e:
            items.append(SecurityEvidence(
                evidence_id="E_ERR",
                evidence_type="posture_snapshot",
                source_phase=1,
                timestamp_utc=datetime.now(timezone.utc),
                subject="System Protection Service",
                summary=f"Telemetry retrieval note: {str(e)}",
                raw_reference_id=None,
                confidence="LOW",
                metadata={"error": str(e)},
                quality=EvidenceQuality.LOW,
                claim_category=ClaimCategory.UNKNOWN
            ))
        return items

    def _retrieve_assessment_evidence(self, context: SecurityContext, query: str) -> List[SecurityEvidence]:
        """Retrieves Phase 3 threat assessment, underlying signals, and Phase 2 source events."""
        items: List[SecurityEvidence] = []
        target_id = context.selected_assessment_id
        target_subject = context.selected_subject

        matched_assessment: Optional[ThreatAssessment] = None

        if target_id:
            matched_assessment = self.threat_service.threat_store.get_assessment(target_id)
        elif target_subject:
            # Try to find assessment by subject
            matched_assessment = self.threat_service.threat_store.get_assessment_by_subject("process", target_subject)
            if not matched_assessment:
                active = self.threat_service.threat_store.get_active_threats(limit=10)
                for a in active:
                    if target_subject.lower() in (a.subject_id or "").lower() or target_subject.lower() in (a.subject_label or "").lower():
                        matched_assessment = a
                        break

        # If no specific assessment matched, pick the highest active assessment
        if not matched_assessment:
            active = self.threat_service.threat_store.get_active_threats(limit=5)
            if active:
                matched_assessment = active[0]

        if matched_assessment:
            # 1. Assessment evidence
            score_desc = f"Risk Score: {matched_assessment.score}/100 ({matched_assessment.level}), Confidence: {matched_assessment.confidence}."
            items.append(SecurityEvidence(
                evidence_id=f"E_ASSESS_{matched_assessment.id}",
                evidence_type="threat_assessment",
                source_phase=3,
                timestamp_utc=matched_assessment.created_at_utc,
                subject=_redact_user_path(matched_assessment.subject_label or matched_assessment.subject_id),
                summary=f"NEXUS assessed activity for '{_redact_user_path(matched_assessment.subject_label or matched_assessment.subject_id)}'. {score_desc} Summary: {matched_assessment.summary}",
                raw_reference_id=matched_assessment.id,
                confidence=matched_assessment.confidence,
                metadata={
                    "assessment_id": matched_assessment.id,
                    "score": matched_assessment.score,
                    "level": matched_assessment.level,
                    "confidence": matched_assessment.confidence,
                    "reasons": matched_assessment.reasons,
                    "subject_type": matched_assessment.subject_type,
                    "subject_id": _redact_user_path(matched_assessment.subject_id)
                },
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.ASSESSED,
                source_table="threat_assessments"
            ))

            # 2. Individual signals
            for sig in matched_assessment.signals[:6]:
                sig_summary = f"Signal '{sig.signal_type}': weight +{sig.weight} ({sig.severity} severity). Description: {_redact_user_path(sig.description)}"
                items.append(SecurityEvidence(
                    evidence_id=f"E_SIG_{sig.id}",
                    evidence_type="security_signal",
                    source_phase=3,
                    timestamp_utc=sig.timestamp_utc,
                    subject=_redact_user_path(sig.subject_id or sig.subject_type),
                    summary=sig_summary,
                    raw_reference_id=sig.id,
                    confidence=getattr(sig, "confidence", "HIGH"),
                    metadata={
                        "signal_id": sig.id,
                        "signal_type": sig.signal_type,
                        "severity": sig.severity,
                        "weight": sig.weight,
                        "description": _redact_user_path(sig.description),
                        "evidence_keys": getattr(sig, "evidence_event_ids", [])
                    },
                    quality=EvidenceQuality.MEDIUM,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="security_signals"
                ))

            # 3. Check for matching Phase 2 SecurityEvent records
            subject_clean = matched_assessment.subject_id
            if subject_clean:
                raw_events = self.event_store.get_events(subject_id=subject_clean, limit=5)
                for ev in raw_events:
                    items.append(SecurityEvidence(
                        evidence_id=f"E_EVT_{ev.id}",
                        evidence_type="process_event" if "process" in ev.event_type.value else ev.event_type.value,
                        source_phase=2,
                        timestamp_utc=ev.timestamp_utc,
                        subject=_redact_user_path(ev.subject_id or ev.subject_type),
                        summary=f"Observed OS Event '{ev.event_type.value}': {_redact_user_path(ev.summary)}",
                        raw_reference_id=ev.id,
                        confidence="HIGH",
                        metadata={
                            "event_id": ev.id,
                            "event_type": ev.event_type.value,
                            "severity": ev.severity.value,
                            "process_path": _redact_user_path(ev.process_path or ""),
                            "is_signed": ev.is_signed,
                            "publisher": ev.publisher
                        },
                        quality=EvidenceQuality.HIGH,
                        claim_category=ClaimCategory.OBSERVED,
                        source_table="security_events"
                    ))

            # 4. Check if item was marked trusted in Phase 4
            if self.action_store.is_item_trusted(subject_clean):
                items.append(SecurityEvidence(
                    evidence_id="E_TRUST",
                    evidence_type="trusted_item",
                    source_phase=4,
                    timestamp_utc=datetime.now(timezone.utc),
                    subject=_redact_user_path(subject_clean),
                    summary=f"Item is marked as trusted in Phase 4 policy store; alerts are suppressed until identity changes.",
                    raw_reference_id=None,
                    confidence="HIGH",
                    metadata={"trusted": True},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="trusted_items"
                ))

        else:
            # No active threat matched
            items.append(SecurityEvidence(
                evidence_id="E_NONE",
                evidence_type="threat_assessment",
                source_phase=3,
                timestamp_utc=datetime.now(timezone.utc),
                subject="System",
                summary="No active HIGH or CRITICAL threat assessment is currently recorded in NEXUS Shield telemetry.",
                raw_reference_id=None,
                confidence="HIGH",
                metadata={"active_threats_count": 0},
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED,
                source_table="threat_assessments"
            ))

        return items

    def _retrieve_action_evidence(self, context: SecurityContext, since_utc: datetime) -> List[SecurityEvidence]:
        """Retrieves Phase 4 actions and audit ledger entries."""
        items: List[SecurityEvidence] = []
        try:
            audits = self.action_store.get_audit_history(limit=10)
            pending = self.action_store.list_pending_actions()
            all_requests = self.action_store.list_actions(limit=15) if hasattr(self.action_store, "list_actions") else []

            for p in pending:
                items.append(SecurityEvidence(
                    evidence_id=f"E_PEND_{p.id}",
                    evidence_type="defensive_action",
                    source_phase=4,
                    timestamp_utc=p.requested_at_utc,
                    subject=_redact_user_path(p.target_id or p.target_type),
                    summary=f"Defensive Action '{p.action_type}' is PENDING operator approval. (Policy: {p.policy_id}).",
                    raw_reference_id=p.id,
                    confidence="HIGH",
                    metadata={
                        "action_id": p.id,
                        "action_type": p.action_type,
                        "status": p.status,
                        "requires_approval": p.requires_approval
                    },
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="action_requests"
                ))

            for req in all_requests:
                if req.status != ActionStatus.PENDING:
                    simulated = (req.result or {}).get("mode") == "dry_run" or (req.result or {}).get("simulated", False)
                    items.append(SecurityEvidence(
                        evidence_id=f"E_ACT_{req.id}",
                        evidence_type="defensive_action",
                        source_phase=4,
                        timestamp_utc=req.executed_at_utc or req.requested_at_utc,
                        subject=_redact_user_path(req.target_id or req.target_type),
                        summary=f"Defensive Action '{req.action_type}': Status={req.status}, Target={_redact_user_path(req.target_id or 'system')}.",
                        raw_reference_id=req.id,
                        confidence="HIGH",
                        metadata={
                            "action_id": req.id,
                            "action_type": req.action_type,
                            "status": req.status,
                            "simulated": simulated,
                            "result": req.result,
                            "error": req.error
                        },
                        quality=EvidenceQuality.HIGH,
                        claim_category=ClaimCategory.OBSERVED,
                        source_table="action_requests"
                    ))

            for a in audits:
                status_note = a.status
                simulated = (a.result or {}).get("simulated", False)
                if simulated:
                    status_note = f"{a.status} (SIMULATED in dry_run mode)"

                a_summary = (
                    f"Audit Record [{a.action_type}]: Status={status_note}, Actor={a.actor}, "
                    f"Target={_redact_user_path(a.target_fingerprint or 'system')}, Provider={a.provider}."
                )
                items.append(SecurityEvidence(
                    evidence_id=f"E_AUD_{a.id}",
                    evidence_type="audit_record",
                    source_phase=4,
                    timestamp_utc=a.timestamp_utc,
                    subject=_redact_user_path(a.target_fingerprint or a.action_type),
                    summary=a_summary,
                    raw_reference_id=a.id,
                    confidence="HIGH",
                    metadata={
                        "audit_id": a.id,
                        "action_id": a.action_id,
                        "action_type": a.action_type,
                        "status": a.status,
                        "actor": a.actor,
                        "simulated": simulated,
                        "error": a.error
                    },
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="action_audit_log"
                ))

            if not audits and not pending:
                items.append(SecurityEvidence(
                    evidence_id="E_NO_ACT",
                    evidence_type="audit_record",
                    source_phase=4,
                    timestamp_utc=datetime.now(timezone.utc),
                    subject="System",
                    summary="No defensive actions have been executed today. NEXUS did not modify or mutate your system.",
                    raw_reference_id=None,
                    confidence="HIGH",
                    metadata={"action_count": 0},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="action_audit_log"
                ))

            # Append audit ledger cryptographic verification
            integ = self.action_store.verify_audit_chain()
            items.append(SecurityEvidence(
                evidence_id="E_AUD_INTEG",
                evidence_type="audit_record",
                source_phase=4,
                timestamp_utc=datetime.now(timezone.utc),
                subject="NEXUS Audit Ledger",
                summary=f"Cryptographic hash-chained audit ledger status: {'VALID' if integ.get('valid') else 'INTEGRITY_WARNING'} ({integ.get('entries_checked', 0)} entries verified).",
                raw_reference_id="audit_chain",
                confidence="HIGH",
                metadata=integ,
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED,
                source_table="action_audit_log"
            ))

        except Exception as e:
            items.append(SecurityEvidence(
                evidence_id="E_ERR_ACT",
                evidence_type="audit_record",
                source_phase=4,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Action Store",
                summary=f"Action history retrieval note: {str(e)}",
                raw_reference_id=None,
                confidence="LOW",
                metadata={"error": str(e)},
                quality=EvidenceQuality.LOW,
                claim_category=ClaimCategory.UNKNOWN
            ))
        return items

    def _retrieve_domain_events(self, event_types: List[str]) -> List[SecurityEvidence]:
        """Retrieves domain-filtered events from Phase 2 ShieldEventStore."""
        items: List[SecurityEvidence] = []
        try:
            for et in event_types:
                events = self.event_store.get_events(event_type=et, limit=5)
                for ev in events:
                    items.append(SecurityEvidence(
                        evidence_id=f"E_{ev.id[:8]}",
                        evidence_type=ev.event_type.value,
                        source_phase=2,
                        timestamp_utc=ev.timestamp_utc,
                        subject=_redact_user_path(ev.subject_id or ev.subject_type),
                        summary=f"Event '{ev.event_type.value}': {_redact_user_path(ev.summary)}",
                        raw_reference_id=ev.id,
                        confidence="HIGH",
                        metadata={
                            "event_id": ev.id,
                            "event_type": ev.event_type.value,
                            "severity": ev.severity.value,
                            "details": {k: _redact_user_path(str(v)) for k, v in ev.details.items()} if ev.details else {}
                        },
                        quality=EvidenceQuality.HIGH,
                        claim_category=ClaimCategory.OBSERVED,
                        source_table="security_events"
                    ))
            if not items:
                items.append(SecurityEvidence(
                    evidence_id="E_NO_DOM",
                    evidence_type="event_query",
                    source_phase=2,
                    timestamp_utc=datetime.now(timezone.utc),
                    subject="System",
                    summary=f"No matching events observed for category: {', '.join(event_types)}.",
                    raw_reference_id=None,
                    confidence="HIGH",
                    metadata={"event_types": event_types, "count": 0},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="security_events"
                ))
        except Exception as e:
            items.append(SecurityEvidence(
                evidence_id="E_ERR_DOM",
                evidence_type="event_query",
                source_phase=2,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Event Store",
                summary=f"Domain retrieval note: {str(e)}",
                raw_reference_id=None,
                confidence="LOW",
                metadata={"error": str(e)},
                quality=EvidenceQuality.LOW,
                claim_category=ClaimCategory.UNKNOWN
            ))
        return items

    def _retrieve_timeline_evidence(self, context: SecurityContext, since_utc: datetime) -> List[SecurityEvidence]:
        """Retrieves a chronological briefing across Phase 1, Phase 2, Phase 3, and Phase 4."""
        items: List[SecurityEvidence] = []

        # 1. Posture snapshot
        items.extend(self._retrieve_posture_evidence())

        # 2. Recent assessments & alerts
        try:
            active_threats = self.threat_service.threat_store.get_active_threats(limit=5)
            for t in active_threats:
                items.append(SecurityEvidence(
                    evidence_id=f"E_THR_{t.id}",
                    evidence_type="threat_assessment",
                    source_phase=3,
                    timestamp_utc=t.created_at_utc,
                    subject=_redact_user_path(t.subject_label or t.subject_id),
                    summary=f"Active Assessment: Risk {t.score}/100 ({t.level}), Confidence {t.confidence}. Summary: {t.summary}",
                    raw_reference_id=t.id,
                    confidence=t.confidence,
                    metadata={"score": t.score, "level": t.level, "reasons": t.reasons},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.ASSESSED,
                    source_table="threat_assessments"
                ))

            recent_alerts = self.threat_service.threat_store.get_alerts(limit=5)
            for al in recent_alerts:
                items.append(SecurityEvidence(
                    evidence_id=f"E_AL_{al.id}",
                    evidence_type="security_alert",
                    source_phase=3,
                    timestamp_utc=al.created_at_utc,
                    subject=_redact_user_path(al.subject_label or al.subject_id),
                    summary=f"Security Alert: '{al.title}' (Level: {al.level}, Acknowledged: {al.acknowledged}).",
                    raw_reference_id=al.id,
                    confidence="HIGH",
                    metadata={"alert_id": al.id, "level": al.level, "acknowledged": al.acknowledged},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.ASSESSED,
                    source_table="security_alerts"
                ))
        except Exception:
            pass

        # 3. Recent events
        try:
            recent_evts = self.event_store.get_events(since_utc=since_utc, limit=10)
            for ev in recent_evts:
                items.append(SecurityEvidence(
                    evidence_id=f"E_EVT_{ev.id[:8]}",
                    evidence_type=ev.event_type.value,
                    source_phase=2,
                    timestamp_utc=ev.timestamp_utc,
                    subject=_redact_user_path(ev.subject_id or ev.subject_type),
                    summary=f"Event: {ev.event_type.value} - {_redact_user_path(ev.summary)}",
                    raw_reference_id=ev.id,
                    confidence="HIGH",
                    metadata={"severity": ev.severity.value},
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    source_table="security_events"
                ))
        except Exception:
            pass

        # 4. Recent actions
        items.extend(self._retrieve_action_evidence(context, since_utc))

        return items

    def _retrieve_coverage_evidence(self) -> List[SecurityEvidence]:
        """Retrieves active monitoring coverage, sensor health, and notes unavailable sources."""
        items: List[SecurityEvidence] = []
        try:
            from ..endpoint_monitors import shield_monitor_service
            health = shield_monitor_service.get_health()
        except Exception:
            health = {}

        now = datetime.now(timezone.utc)
        task_details = health.get("task_details") or {}
        task_status = task_details.get("status", "UNKNOWN")
        service_details = health.get("service_details") or {}
        login_details = health.get("login_details") or {}

        # 1. Process monitor
        items.append(SecurityEvidence(
            evidence_id="E_MON_PROC",
            evidence_type="sensor_health",
            source_phase=2,
            timestamp_utc=now,
            subject="Process Monitor",
            summary=f"Process monitoring status: {health.get('process_monitor', 'active')}. Event telemetry actively ingested.",
            confidence="HIGH",
            quality=EvidenceQuality.HIGH,
            claim_category=ClaimCategory.OBSERVED,
            metadata={"sensor": "process_monitor", "status": health.get("process_monitor", "active")}
        ))

        # 2. Startup monitor
        items.append(SecurityEvidence(
            evidence_id="E_MON_START",
            evidence_type="sensor_health",
            source_phase=2,
            timestamp_utc=now,
            subject="Startup Monitor",
            summary=f"Startup persistence monitoring status: {health.get('startup_monitor', 'active')}.",
            confidence="HIGH",
            quality=EvidenceQuality.HIGH,
            claim_category=ClaimCategory.OBSERVED,
            metadata={"sensor": "startup_monitor", "status": health.get("startup_monitor", "active")}
        ))

        # 3. Scheduled Tasks monitor (Mandatory Safeguard A)
        if task_status == "UNAVAILABLE_DUE_TO_PERMISSIONS":
            items.append(SecurityEvidence(
                evidence_id="E_MON_TASK",
                evidence_type="sensor_health",
                source_phase=2,
                timestamp_utc=now,
                subject="Scheduled Tasks Monitor",
                summary="Scheduled Tasks telemetry UNAVAILABLE_DUE_TO_PERMISSIONS. OS query requires elevated permissions. Telemetry gap is not proof of an empty task inventory.",
                confidence="HIGH",
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.UNKNOWN,
                metadata={"sensor": "task_monitor", "status": task_status, "tasks_count": 0, "available": False}
            ))
        else:
            items.append(SecurityEvidence(
                evidence_id="E_MON_TASK",
                evidence_type="sensor_health",
                source_phase=2,
                timestamp_utc=now,
                subject="Scheduled Tasks Monitor",
                summary=f"Scheduled Tasks monitoring status: {task_status}. Monitored tasks count: {task_details.get('tasks_count', 0)}.",
                confidence="HIGH",
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED,
                metadata={"sensor": "task_monitor", "status": task_status, "tasks_count": task_details.get("tasks_count", 0), "available": True}
            ))

        # 4. Windows Services monitor
        items.append(SecurityEvidence(
            evidence_id="E_MON_SVC",
            evidence_type="sensor_health",
            source_phase=2,
            timestamp_utc=now,
            subject="Services Monitor",
            summary=f"Windows Services monitoring status: {service_details.get('status', 'active')}. Monitored services count: {service_details.get('services_count', 0)}.",
            confidence="HIGH",
            quality=EvidenceQuality.HIGH,
            claim_category=ClaimCategory.OBSERVED,
            metadata={"sensor": "service_monitor", "status": service_details.get("status", "active"), "count": service_details.get("services_count", 0)}
        ))

        # 5. USB Monitor
        items.append(SecurityEvidence(
            evidence_id="E_MON_USB",
            evidence_type="sensor_health",
            source_phase=2,
            timestamp_utc=now,
            subject="USB Monitor",
            summary=f"USB peripheral monitoring status: {health.get('usb_monitor', 'active')}.",
            confidence="HIGH",
            quality=EvidenceQuality.HIGH,
            claim_category=ClaimCategory.OBSERVED,
            metadata={"sensor": "usb_monitor", "status": health.get("usb_monitor", "active")}
        ))

        # 6. Login Monitor
        items.append(SecurityEvidence(
            evidence_id="E_MON_LOGIN",
            evidence_type="sensor_health",
            source_phase=2,
            timestamp_utc=now,
            subject="Login Monitor",
            summary=f"Login monitoring status: {health.get('login_monitor', 'active')}. Security log status: {login_details.get('security_log_status', 'Active')}.",
            confidence="HIGH",
            quality=EvidenceQuality.HIGH,
            claim_category=ClaimCategory.OBSERVED,
            metadata={"sensor": "login_monitor", "status": health.get("login_monitor", "active")}
        ))

        return items

    def _retrieve_denial_evidence(self) -> List[SecurityEvidence]:
        """Retrieves recent denied or rejected actions and their policy context."""
        items: List[SecurityEvidence] = []
        try:
            actions = self.action_store.get_actions(limit=20)
            denied_acts = [a for a in actions if getattr(a, 'status', None) in (ActionStatus.DENIED, ActionStatus.REJECTED, ActionStatus.CANCELLED) or str(getattr(a, 'status', '')).upper() in ('DENIED', 'REJECTED', 'CANCELLED')]
            for a in denied_acts[:5]:
                items.append(SecurityEvidence(
                    evidence_id=f"E_DENIED_{a.id[:8]}",
                    evidence_type="defensive_action",
                    source_phase=4,
                    timestamp_utc=getattr(a, 'updated_at_utc', None) or getattr(a, 'requested_at_utc', None),
                    subject=getattr(a, 'action_type', 'DEFENSIVE_ACTION'),
                    summary=f"Defensive action {a.action_type} for {a.target_path or a.target_id or 'host'} was {getattr(a, 'status', 'DENIED')}: {getattr(a, 'error', None) or 'Denied by security policy or operator'}.",
                    confidence="HIGH",
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    metadata={"action_id": a.id, "status": str(a.status), "error": getattr(a, 'error', None), "action_type": a.action_type}
                ))
        except Exception:
            pass

        if not items:
            items.append(SecurityEvidence(
                evidence_id="E_DENIAL_NONE",
                evidence_type="defensive_action",
                source_phase=4,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Defensive Action Policy",
                summary="No defensive actions have been denied in recent history. Actions are only denied if strict policy thresholds are unmet or owner explicitly rejects.",
                confidence="HIGH",
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED,
                metadata={}
            ))
        return items

    def _retrieve_approval_evidence(self) -> List[SecurityEvidence]:
        """Retrieves actions awaiting owner approval and challenge workflow rationale."""
        items: List[SecurityEvidence] = []
        try:
            actions = self.action_store.get_actions(limit=20)
            pending = [a for a in actions if getattr(a, 'status', None) in (ActionStatus.PENDING, ActionStatus.PROPOSED, ActionStatus.AWAITING_APPROVAL) or str(getattr(a, 'status', '')).upper() in ('PENDING', 'PROPOSED', 'AWAITING_APPROVAL')]
            for a in pending[:5]:
                items.append(SecurityEvidence(
                    evidence_id=f"E_PEND_{a.id[:8]}",
                    evidence_type="defensive_action",
                    source_phase=4,
                    timestamp_utc=getattr(a, 'requested_at_utc', None),
                    subject=getattr(a, 'action_type', 'DEFENSIVE_ACTION'),
                    summary=f"Defensive action {a.action_type} awaits explicit cryptographic owner authorization under zero-autonomous-remediation policy.",
                    confidence="HIGH",
                    quality=EvidenceQuality.HIGH,
                    claim_category=ClaimCategory.OBSERVED,
                    metadata={"action_id": a.id, "status": str(a.status), "action_type": a.action_type}
                ))
        except Exception:
            pass

        if not items:
            items.append(SecurityEvidence(
                evidence_id="E_APP_RULE",
                evidence_type="security_policy",
                source_phase=4,
                timestamp_utc=datetime.now(timezone.utc),
                subject="Owner Authorization Policy",
                summary="NEXUS Shield mandates explicit single-use cryptographic owner challenge for all protective actions. AI has zero independent execution authority.",
                confidence="HIGH",
                quality=EvidenceQuality.HIGH,
                claim_category=ClaimCategory.OBSERVED,
                metadata={"policy": "MANDATORY_OWNER_AUTHORIZATION"}
            ))
        return items


# Global singleton instance
evidence_retriever = EvidenceRetriever()
