"""
NEXUS Shield Phase 5: Recommendation Engine.

Produces structured, safe, non-executable recommendations grounded in Phase 4 policies.
Enforces that recommendations never directly mutate the system or execute actions.
"""

from __future__ import annotations
import os
from typing import Any, Dict, List, Optional

from .evidence_models import SecurityEvidence
from ..threat_models import ThreatLevel


class SafeRecommendationId:
    REVIEW_EVIDENCE = "REVIEW_EVIDENCE"
    ACKNOWLEDGE_ALERT = "ACKNOWLEDGE_ALERT"
    REQUEST_DEFENDER_QUICK_SCAN = "REQUEST_DEFENDER_QUICK_SCAN"
    REQUEST_DEFENDER_CUSTOM_SCAN = "REQUEST_DEFENDER_CUSTOM_SCAN"
    OPEN_WINDOWS_SECURITY = "OPEN_WINDOWS_SECURITY"
    REVIEW_STARTUP_ENTRY = "REVIEW_STARTUP_ENTRY"
    REVIEW_DEVICE_TRUST = "REVIEW_DEVICE_TRUST"

    ALL = [
        REVIEW_EVIDENCE,
        ACKNOWLEDGE_ALERT,
        REQUEST_DEFENDER_QUICK_SCAN,
        REQUEST_DEFENDER_CUSTOM_SCAN,
        OPEN_WINDOWS_SECURITY,
        REVIEW_STARTUP_ENTRY,
        REVIEW_DEVICE_TRUST
    ]


class RecommendationEngine:
    """
    Evaluates evidence pack and generates safe, predefined Phase 4 action proposals.
    Never invents arbitrary control actions. Execution must flow through Phase 4 approval.
    """

    def evaluate(
        self,
        intent: str,
        evidence_pack: List[SecurityEvidence]
    ) -> List[Dict[str, Any]]:
        recommendations: List[Dict[str, Any]] = []

        # Find threat assessment evidence if present
        assessments = [e for e in evidence_pack if e.evidence_type == "threat_assessment" and e.metadata.get("score", 0) > 0]
        alerts = [e for e in evidence_pack if e.evidence_type == "security_alert" and not e.metadata.get("acknowledged", False)]
        actions = [e for e in evidence_pack if e.evidence_type == "defensive_action"]
        threat_detections = [e for e in evidence_pack if e.evidence_type == "threat_detection"]
        startup_events = [e for e in evidence_pack if e.evidence_type == "startup_entry_added"]

        # 1. If active unacknowledged alert exists
        if alerts:
            al = alerts[0]
            recommendations.append({
                "id": SafeRecommendationId.ACKNOWLEDGE_ALERT,
                "title": "Acknowledge Security Alert",
                "description": f"Acknowledge the alert for '{al.subject}' once reviewed.",
                "action_type": "ACKNOWLEDGE_THREAT",
                "target_id": al.raw_reference_id,
                "requires_approval": False,
                "eligibility_verified": True
            })

        # 2. Elevated assessment with local file target -> Defender Custom Scan
        if assessments:
            top = assessments[0]
            score = top.metadata.get("score", 0)
            subject_id = top.metadata.get("subject_id") or ""
            target_file = None
            if os.path.exists(subject_id) and os.path.isfile(subject_id):
                target_file = subject_id

            if score >= 40 and target_file:
                recommendations.append({
                    "id": SafeRecommendationId.REQUEST_DEFENDER_CUSTOM_SCAN,
                    "title": "Request Microsoft Defender Custom Scan",
                    "description": f"Ask Windows Defender to run a dedicated custom scan on '{os.path.basename(target_file)}'.",
                    "action_type": "REQUEST_DEFENDER_CUSTOM_SCAN",
                    "target_id": target_file,
                    "target_type": "file",
                    "requires_approval": True,
                    "eligibility_verified": True
                })
            elif score >= 60:
                recommendations.append({
                    "id": SafeRecommendationId.REQUEST_DEFENDER_QUICK_SCAN,
                    "title": "Request Microsoft Defender Quick Scan",
                    "description": "Perform an authorized Microsoft Defender system quick scan.",
                    "action_type": "REQUEST_DEFENDER_QUICK_SCAN",
                    "target_id": "local_pc",
                    "target_type": "system",
                    "requires_approval": True,
                    "eligibility_verified": True
                })

            # False-positive trust option
            if subject_id:
                recommendations.append({
                    "id": SafeRecommendationId.REVIEW_DEVICE_TRUST,
                    "title": "Mark as Trusted (If Known-Safe)",
                    "description": f"Suppress alerts for '{top.subject}' if this application is legitimate internal tooling.",
                    "action_type": "SUPPRESS_FALSE_POSITIVE",
                    "target_id": subject_id,
                    "target_type": "identifier",
                    "requires_approval": True,
                    "eligibility_verified": True
                })

        # 3. Defender confirmed threat -> Guide to Windows Security
        if threat_detections:
            td = threat_detections[0]
            recommendations.append({
                "id": SafeRecommendationId.OPEN_WINDOWS_SECURITY,
                "title": "Review in Windows Security",
                "description": f"Open Windows Security center to review confirmed detection '{td.subject}'.",
                "action_type": "OPEN_WINDOWS_SECURITY",
                "target_id": td.raw_reference_id,
                "requires_approval": False,
                "eligibility_verified": True
            })

        # 4. Startup changes
        if startup_events:
            recommendations.append({
                "id": SafeRecommendationId.REVIEW_STARTUP_ENTRY,
                "title": "Review Startup Entry",
                "description": "Inspect newly added persistence entry in Windows Task Manager or Settings.",
                "action_type": "REVIEW_STARTUP_ENTRY",
                "target_id": startup_events[0].subject,
                "requires_approval": False,
                "eligibility_verified": True
            })

        # 5. Baseline: Always offer evidence drill-down
        if not recommendations:
            recommendations.append({
                "id": SafeRecommendationId.REVIEW_EVIDENCE,
                "title": "Review Detailed Telemetry",
                "description": "Inspect chronological sensor observations in the NEXUS Shield panel.",
                "action_type": "OBSERVE_ONLY",
                "target_id": None,
                "requires_approval": False,
                "eligibility_verified": True
            })

        return recommendations


# Global singleton instance
recommendation_engine = RecommendationEngine()
