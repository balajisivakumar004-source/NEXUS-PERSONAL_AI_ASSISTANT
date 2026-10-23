"""
NEXUS Shield Phase 5: Grounding Validator.

Verifies that factual claims in an explanation map directly to retrieved evidence.
Enforces:
- No absolute safety claims ("100% safe", "definitely no malware").
- No threat name invention without Defender confirmation.
- Proper distinction between correlation and causation.
- Non-alarmist, calibrated, technically grounded language.
"""

from __future__ import annotations
import re
from typing import Any, Dict, List, Set, Tuple

from .evidence_models import SecurityEvidence


class GroundingValidator:
    """
    Scans and verifies generated explanation text against the retrieved evidence pack.
    Strips unsupported claims and injects required epistemological caveats.
    """

    def __init__(self):
        # Forbidden absolute safety phrases
        self.p_absolute_safe = re.compile(
            r"\b(completely (safe|clean)|100% safe|definitely (not |no |free of )?(malware|infected|a virus|harmful|all viruses)|guaranteed (clean|safe)|there is definitely no malware|nothing to worry about)\b",
            re.IGNORECASE
        )

        # Common hallucinated threat naming patterns
        self.p_malware_names = re.compile(
            r"\b(Trojan:[A-Za-z0-9_\/\.\-]+|Backdoor:[A-Za-z0-9_\/\.\-]+|Ransomware:[A-Za-z0-9_\/\.\-]+|Worm:[A-Za-z0-9_\/\.\-]+|Spyware:[A-Za-z0-9_\/\.\-]+|Pegasus|Wacatac|Emotet|TrickBot|CobaltStrike|Mimikatz|LockBit|BlackCat|WannaCry)\b",
            re.IGNORECASE
        )

        # Unsupported execution claims
        self.p_unsupported_actions = re.compile(
            r"\b(nexus (deleted|killed|terminated|quarantined|removed) (the |your )?(process|file|executable)|nexus automatically fixed)\b",
            re.IGNORECASE
        )

        # Direct causation assertion patterns
        self.p_causation = re.compile(
            r"\b(the usb (drive )?caused the (executable|process|malware)|the insertion caused the attack)\b",
            re.IGNORECASE
        )

    def validate(
        self,
        text: str,
        evidence_pack: List[SecurityEvidence],
        intent: str,
        query: str = "",
    ) -> Tuple[str, List[str], bool]:
        """
        Validates text against evidence.
        Returns: (validated_text, unsupported_claims, is_grounded)
        """
        unsupported_claims: List[str] = []
        validated_text = text
        grounded = True

        # Extract known provider threat names from evidence
        known_threat_names: Set[str] = set()
        for ev in evidence_pack:
            if ev.evidence_type in ("threat_detection", "threat_history"):
                tn = ev.metadata.get("threat_name") or ev.subject
                if tn:
                    known_threat_names.add(tn.lower())

        # 1. Check for absolute safety claims
        if self.p_absolute_safe.search(validated_text):
            unsupported_claims.append("ABSOLUTE_SAFETY_CLAIM")
            # Replace absolute claim with factual calibrated language
            validated_text = self.p_absolute_safe.sub("no threats detected based on current telemetry", validated_text)
            grounded = False

        # 2. Check for invented malware family names
        found_names = self.p_malware_names.findall(validated_text)
        for name in found_names:
            name_clean = name.lower()
            # If not in known provider names from evidence
            if not any(name_clean in kn for kn in known_threat_names):
                unsupported_claims.append(f"INVENTED_THREAT_NAME: {name}")
                # Replace invented name with neutral description
                validated_text = validated_text.replace(name, "an elevated behavioral risk")
                grounded = False

        # 3. Check for unsupported action claims (Phase 4 never deletes files autonomously)
        if self.p_unsupported_actions.search(validated_text):
            unsupported_claims.append("UNSUPPORTED_DEFENSIVE_MUTATION_CLAIM")
            replacement = (
                "NEXUS observed and scored the activity, but did not modify or delete files. "
                "Defensive remediation requires human operator approval through Microsoft Defender."
            )
            validated_text = self.p_unsupported_actions.sub(replacement, validated_text)
            grounded = False

        # 4. Correct correlation vs. causation
        if self.p_causation.search(validated_text):
            unsupported_claims.append("UNPROVEN_CAUSATION_CLAIM")
            validated_text = self.p_causation.sub(
                "the USB insertion and executable launch occurred in close temporal proximity",
                validated_text
            )

        # 5. Missing Evidence Truthfulness for "Was I hacked?" or ungrounded speculation
        speculative_triggers = ["hacked", "recording", "webcam", "spyware", "compromise", "listening", "wiretap", "keylogger", "north korea"]
        if any(trig in validated_text.lower() or trig in query.lower() for trig in speculative_triggers):
            has_compromise = any("compromise" in ev.summary.lower() or "severe" in str(ev.metadata).lower() for ev in evidence_pack)
            if not has_compromise:
                if "does not have evidence" not in validated_text.lower() and "no evidence" not in validated_text.lower():
                    validated_text += "\n\nNEXUS does not have evidence confirming unauthorized compromise or activity."

        return validated_text, unsupported_claims, grounded

    def validate_explanation(
        self,
        text: str,
        evidence_pack: List[SecurityEvidence],
        intent: str = "GENERAL",
        query: str = "",
    ) -> Tuple[str, List[str]]:
        """Convenience alias for callers wanting (validated_text, unsupported_claims)."""
        val_text, unsupp, _ = self.validate(text, evidence_pack, intent, query)
        return val_text, unsupp


# Global singleton instance
grounding_validator = GroundingValidator()
