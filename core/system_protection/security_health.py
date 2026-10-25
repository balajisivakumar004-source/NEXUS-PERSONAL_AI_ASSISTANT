"""
NEXUS Shield — Deterministic Security Health Evaluator (Phase 1: Read-Only)
Evaluates Windows Defender, Firewall, and Threat telemetry using deterministic rules.
Produces explainable health states (PROTECTED, ATTENTION_NEEDED, AT_RISK, UNKNOWN)
and transparent score deductions without any LLM hallucination.
"""

from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .models import (
    DefenderStatus,
    FirewallStatus,
    HealthDeduction,
    ProtectionTelemetryStatus,
    ShieldHealthEvaluation,
    ShieldHealthState,
    TelemetryEvidenceLevel,
    ThreatRecord,
    _format_iso_utc,
)

logger = logging.getLogger("nexus.shield.health")


class SecurityHealthEvaluator:
    """Evaluates defensive security posture deterministically."""

    STALE_SIGNATURE_HOURS_THRESHOLD = 72.0  # 3 days
    CRITICAL_SIGNATURE_HOURS_THRESHOLD = 168.0  # 7 days

    @classmethod
    def evaluate(
        cls,
        defender: Optional[DefenderStatus],
        firewall: Optional[FirewallStatus],
        threats: Optional[List[ThreatRecord]]
    ) -> ShieldHealthEvaluation:
        """
        Calculates health state, 0-100 score, itemized deductions, and explainable warnings.
        """
        now_utc = datetime.now(timezone.utc)
        evaluated_at = _format_iso_utc(now_utc) or ""

        # Case 0: Telemetry completely unavailable
        if (defender is None or not defender.available) and (firewall is None or not firewall.available):
            return ShieldHealthEvaluation(
                state=ShieldHealthState.UNKNOWN.value,
                score=0,
                summary="NEXUS Shield is currently unable to query Windows Security telemetry.",
                deductions=[
                    HealthDeduction(
                        reason="Windows Security telemetry is unreachable",
                        points=100,
                        category="telemetry"
                    )
                ],
                warnings=[
                    {
                        "issue": "Security Telemetry Unavailable",
                        "severity": "HIGH",
                        "detected": "Neither Windows Defender nor Windows Firewall status could be retrieved.",
                        "why_it_matters": "NEXUS cannot verify whether system protection layers are functioning.",
                        "nexus_action": "None. Phase 1 is monitoring only.",
                        "nexus_non_action": "NEXUS Shield has not modified any system settings."
                    }
                ],
                evaluated_at=evaluated_at
            )

        score = 100
        deductions: List[HealthDeduction] = []
        warnings: List[Dict[str, Any]] = []

        is_at_risk = False
        is_attention_needed = False

        # -------------------------------------------------------------
        # 1. WINDOWS DEFENDER EVALUATION
        # -------------------------------------------------------------
        if defender and defender.available:
            # Evidence confidence and unverified effective state check
            if defender.evidence_level == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
                score -= 25
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason="Defender effective real-time protection is unverified (Registry configuration only)",
                    points=25,
                    category="telemetry_confidence"
                ))
                warnings.append({
                    "issue": "Unverified Defender Effective Protection",
                    "severity": "MEDIUM",
                    "detected": "Defender telemetry is derived from registry configuration; runtime service execution is unverified.",
                    "why_it_matters": "Registry values show configuration, but effective real-time scanning cannot be confirmed without authoritative access.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not alter your antivirus settings."
                })

            if defender.conflict_detected:
                score -= 10
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason=f"Defender telemetry conflict: {defender.conflict_details or 'Contradictory observations'}",
                    points=10,
                    category="telemetry_conflict"
                ))
                warnings.append({
                    "issue": "Defender Telemetry Conflict",
                    "severity": "MEDIUM",
                    "detected": defender.conflict_details or "Conflicting observations detected between telemetry channels.",
                    "why_it_matters": "Inconsistent telemetry sources may indicate passive mode or policy override.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not modify system settings."
                })

            # Real-time protection check (Critical)
            if defender.real_time_protection_enabled is False:
                score -= 25
                is_at_risk = True
                deductions.append(HealthDeduction(
                    reason="Real-time protection is disabled",
                    points=25,
                    category="antivirus"
                ))
                warnings.append({
                    "issue": "Real-Time Protection Disabled",
                    "severity": "CRITICAL",
                    "detected": "Windows Defender real-time scanning is currently turned OFF.",
                    "why_it_matters": "Files, scripts, and downloads are not inspected immediately upon execution.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not alter your antivirus settings."
                })

            # Antivirus enabled check (Critical)
            if defender.antivirus_enabled is False:
                score -= 20
                is_at_risk = True
                deductions.append(HealthDeduction(
                    reason="Antivirus engine is disabled",
                    points=20,
                    category="antivirus"
                ))
                warnings.append({
                    "issue": "Antivirus Engine Disabled",
                    "severity": "CRITICAL",
                    "detected": "Windows Defender core antivirus engine is disabled.",
                    "why_it_matters": "The host PC lacks active malicious software scanning.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield has not modified any antivirus settings."
                })

            # Security intelligence / signature freshness
            if defender.signature_age_hours is not None:
                if defender.signature_age_hours > cls.CRITICAL_SIGNATURE_HOURS_THRESHOLD:
                    score -= 15
                    is_attention_needed = True
                    deductions.append(HealthDeduction(
                        reason=f"Security intelligence is {int(defender.signature_age_hours // 24)} days old",
                        points=15,
                        category="signatures"
                    ))
                    warnings.append({
                        "issue": "Antivirus Definitions Stale",
                        "severity": "MEDIUM",
                        "detected": f"Virus definitions were last updated {int(defender.signature_age_hours // 24)} days ago.",
                        "why_it_matters": "Protection against recently discovered threats may be degraded.",
                        "nexus_action": "None. Phase 1 is monitoring only.",
                        "nexus_non_action": "NEXUS Shield does not initiate automatic updates."
                    })
                elif defender.signature_age_hours > cls.STALE_SIGNATURE_HOURS_THRESHOLD:
                    score -= 10
                    is_attention_needed = True
                    deductions.append(HealthDeduction(
                        reason=f"Security intelligence is {int(defender.signature_age_hours // 24)} days old",
                        points=10,
                        category="signatures"
                    ))
                    warnings.append({
                        "issue": "Security Intelligence Aging",
                        "severity": "LOW",
                        "detected": f"Security intelligence was updated {int(defender.signature_age_hours // 24)} days ago.",
                        "why_it_matters": "Daily definition updates provide optimal protection against zero-day variants.",
                        "nexus_action": "None. Phase 1 is monitoring only.",
                        "nexus_non_action": "NEXUS Shield does not initiate automatic updates."
                    })

            # Cloud protection check (Minor)
            if defender.cloud_protection_enabled is False:
                score -= 5
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason="Cloud-delivered protection is disabled",
                    points=5,
                    category="cloud"
                ))
                warnings.append({
                    "issue": "Cloud-Delivered Protection Disabled",
                    "severity": "LOW",
                    "detected": "Cloud-delivered heuristic intelligence is turned OFF.",
                    "why_it_matters": "Defender cannot leverage immediate cloud-based threat verification.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield has not altered your cloud settings."
                })
        else:
            # Defender telemetry unavailable (timeout, permission, or collection error)
            score -= 40
            is_attention_needed = True
            err_detail = defender.error if defender else "Service unavailable"
            deductions.append(HealthDeduction(
                reason=f"Windows Defender telemetry unavailable ({err_detail})",
                points=40,
                category="telemetry"
            ))
            warnings.append({
                "issue": "Defender Telemetry Unavailable",
                "severity": "MEDIUM",
                "detected": f"Unable to read Windows Defender status: {err_detail}",
                "why_it_matters": "Live antivirus and real-time protection status cannot be verified.",
                "nexus_action": "None. Phase 1 is monitoring only.",
                "nexus_non_action": "NEXUS Shield has not altered any system protection settings."
            })

        # -------------------------------------------------------------
        # 2. WINDOWS FIREWALL EVALUATION
        # -------------------------------------------------------------
        if firewall and firewall.available:
            # Evidence confidence and unverified effective policy check
            if firewall.evidence_level == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
                score -= 15
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason="Firewall effective policy is unverified (Registry configuration only)",
                    points=15,
                    category="telemetry_confidence"
                ))
                warnings.append({
                    "issue": "Unverified Firewall Effective Policy",
                    "severity": "LOW",
                    "detected": "Firewall status is derived from local registry; active network filtering policy is unverified.",
                    "why_it_matters": "Local registry values may be overridden by Group Policy or inactive service.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not modify firewall rules."
                })

            if firewall.conflict_detected:
                score -= 10
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason=f"Firewall telemetry conflict: {firewall.conflict_details or 'Contradictory observations'}",
                    points=10,
                    category="telemetry_conflict"
                ))
                warnings.append({
                    "issue": "Firewall Telemetry Conflict",
                    "severity": "MEDIUM",
                    "detected": firewall.conflict_details or "Conflicting firewall configuration observations detected.",
                    "why_it_matters": "One or more profiles conflict or are overridden by policy.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not modify firewall rules."
                })

            # Public profile disabled (Critical on untrusted networks)
            if firewall.public_enabled is False:
                score -= 10
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason="Public network firewall is disabled",
                    points=10,
                    category="firewall"
                ))
                warnings.append({
                    "issue": "Public Network Firewall Disabled",
                    "severity": "HIGH",
                    "detected": "Windows Firewall is disabled for Public network connections.",
                    "why_it_matters": "Exposes device ports when connected to public Wi-Fi or untrusted networks.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not modify firewall rules."
                })

            # Private profile disabled
            if firewall.private_enabled is False:
                score -= 10
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason="Private network firewall is disabled",
                    points=10,
                    category="firewall"
                ))
                warnings.append({
                    "issue": "Private Network Firewall Disabled",
                    "severity": "MEDIUM",
                    "detected": "Windows Firewall is disabled for Private (home/work) networks.",
                    "why_it_matters": "Internal network boundary protection is inactive.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not modify firewall rules."
                })

            # All profiles disabled check
            if firewall.public_enabled is False and firewall.private_enabled is False:
                is_at_risk = True
        else:
            # Firewall telemetry unavailable
            score -= 20
            is_attention_needed = True
            fw_err = firewall.error if firewall else "Service unavailable"
            deductions.append(HealthDeduction(
                reason=f"Windows Firewall telemetry unavailable ({fw_err})",
                points=20,
                category="telemetry"
            ))
            warnings.append({
                "issue": "Firewall Telemetry Unavailable",
                "severity": "LOW",
                "detected": f"Unable to read Windows Firewall profile status: {fw_err}",
                "why_it_matters": "Live network packet filtering status cannot be verified.",
                "nexus_action": "None. Phase 1 is monitoring only.",
                "nexus_non_action": "NEXUS Shield has not altered any firewall rules."
            })

        # -------------------------------------------------------------
        # 3. THREAT HISTORY EVALUATION
        # -------------------------------------------------------------
        if threats:
            active_threats = [
                t for t in threats
                if t.status.lower() in ("active", "detected") or "active" in t.status.lower()
            ]
            severe_active = [
                t for t in active_threats
                if t.severity.lower() in ("severe", "high", "critical")
            ]

            if severe_active:
                score -= 20
                is_at_risk = True
                deductions.append(HealthDeduction(
                    reason=f"{len(severe_active)} unresolved high/severe threat detection(s)",
                    points=20,
                    category="threats"
                ))
                warnings.append({
                    "issue": "Unresolved Severe Threat Detected",
                    "severity": "CRITICAL",
                    "detected": f"{len(severe_active)} threat(s) marked active: {severe_active[0].name}",
                    "why_it_matters": "Active malware or high-risk software has not been quarantined or removed.",
                    "nexus_action": "None. Phase 1 is monitoring only.",
                    "nexus_non_action": "NEXUS Shield does not delete or quarantine files automatically."
                })
            elif active_threats:
                score -= 10
                is_attention_needed = True
                deductions.append(HealthDeduction(
                    reason=f"{len(active_threats)} unresolved threat detection(s)",
                    points=10,
                    category="threats"
                ))

        # Clamp score between 0 and 100
        final_score = max(0, min(100, score))

        # Determine Health State deterministically
        if is_at_risk:
            state = ShieldHealthState.AT_RISK.value
            summary = "Critical protection alert: core defenses appear disabled or unresolved threats exist."
        elif is_attention_needed or final_score < 85:
            state = ShieldHealthState.ATTENTION_NEEDED.value
            summary = "Attention needed: one or more protective features require review."
        else:
            state = ShieldHealthState.PROTECTED.value
            summary = "NEXUS Shield reports that core Windows protections are active."

        return ShieldHealthEvaluation(
            state=state,
            score=final_score,
            summary=summary,
            deductions=deductions,
            warnings=warnings,
            evaluated_at=evaluated_at
        )
