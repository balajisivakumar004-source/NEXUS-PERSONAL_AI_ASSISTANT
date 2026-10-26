"""
NEXUS Shield Phase 5: Security Intent Classifier.

Provides deterministic, evidence-directed intent classification for security queries.
Categorizes 17 canonical security intents and rejects non-security queries with zero false hijacking.
"""

from __future__ import annotations
import re
from typing import Any, Dict, List, Optional, Tuple


class SecurityIntentType:
    WHAT_HAPPENED = "WHAT_HAPPENED"
    WHY_ALERT = "WHY_ALERT"
    WHY_RISK_SCORE = "WHY_RISK_SCORE"
    IS_THIS_DANGEROUS = "IS_THIS_DANGEROUS"
    CURRENT_SECURITY_STATUS = "CURRENT_SECURITY_STATUS"
    WHAT_NEXUS_DID = "WHAT_NEXUS_DID"
    WHAT_CHANGED = "WHAT_CHANGED"
    RECENT_ACTIVITY = "RECENT_ACTIVITY"
    EXPLAIN_PROCESS = "EXPLAIN_PROCESS"
    EXPLAIN_USB = "EXPLAIN_USB"
    EXPLAIN_LOGIN = "EXPLAIN_LOGIN"
    EXPLAIN_STARTUP = "EXPLAIN_STARTUP"
    EXPLAIN_DEFENDER = "EXPLAIN_DEFENDER"
    EXPLAIN_FIREWALL = "EXPLAIN_FIREWALL"
    EXPLAIN_ACTION = "EXPLAIN_ACTION"
    EXPLAIN_COVERAGE = "EXPLAIN_COVERAGE"
    EXPLAIN_DENIAL = "EXPLAIN_DENIAL"
    EXPLAIN_APPROVAL_REQUIRED = "EXPLAIN_APPROVAL_REQUIRED"
    EXPLAIN_UNAVAILABLE_TELEMETRY = "EXPLAIN_UNAVAILABLE_TELEMETRY"
    WHAT_SHOULD_I_DO = "WHAT_SHOULD_I_DO"
    SECURITY_SUMMARY = "SECURITY_SUMMARY"
    NOT_SECURITY = "NOT_SECURITY"

    ALL = [
        WHAT_HAPPENED, WHY_ALERT, WHY_RISK_SCORE, IS_THIS_DANGEROUS,
        CURRENT_SECURITY_STATUS, WHAT_NEXUS_DID, WHAT_CHANGED, RECENT_ACTIVITY,
        EXPLAIN_PROCESS, EXPLAIN_USB, EXPLAIN_LOGIN, EXPLAIN_STARTUP,
        EXPLAIN_DEFENDER, EXPLAIN_FIREWALL, EXPLAIN_ACTION,
        EXPLAIN_COVERAGE, EXPLAIN_DENIAL, EXPLAIN_APPROVAL_REQUIRED,
        EXPLAIN_UNAVAILABLE_TELEMETRY,
        WHAT_SHOULD_I_DO, SECURITY_SUMMARY
    ]


class SecurityIntentClassifier:
    """
    Deterministic first-pass intent classifier for NEXUS Shield queries.
    Uses regex rules, keyword extraction, and target entity recognition.
    """

    def __init__(self):
        self._compile_patterns()

    def _compile_patterns(self):
        # 1. Deterministic status / posture patterns
        self.p_status = re.compile(
            r"\b(is (my )?(pc|computer|system) (protected|safe)|am i protected|security status|defense score|shield score|is (my )?(windows )?defender (on|active|enabled)|is (my )?(windows )?firewall (on|active|enabled)|how protected am i)\b",
            re.IGNORECASE
        )
        self.p_defender = re.compile(
            r"\b(windows defender|defender antivirus|real-time protection|rtp|defender scan|antivirus status)\b",
            re.IGNORECASE
        )
        self.p_firewall = re.compile(
            r"\b(firewall( status)?|domain profile|private profile|public profile|inbound connections)\b",
            re.IGNORECASE
        )

        # 2. Score breakdown patterns
        self.p_score = re.compile(
            r"\b(why (is (the )?)?(risk|threat|security)? ?score (\d+|high|elevated)|explain (the )?(risk |threat )?score|what caused the (threat|risk) score|score breakdown|how was the score calculated)\b",
            re.IGNORECASE
        )

        # 3. Danger / malware query patterns
        self.p_dangerous = re.compile(
            r"\b(is\s+([^\s?]+)\s+(dangerous|malware|a virus|safe|trojan|malicious|harmful|bad|infected)|is\s+(this|that|it|the)\s+([^\s?]+\s+)?(dangerous|malware|a virus|safe|trojan|malicious|harmful|bad|infected)|was i hacked|am i infected|is this (file|process) dangerous)\b",
            re.IGNORECASE
        )

        # 4. Action / "What did NEXUS do?" patterns
        self.p_did_nexus_do = re.compile(
            r"\b(what did nexus do|did nexus change (anything|something)|did nexus modify|what action(s)? (happened|were taken|did nexus take)|has anything been deleted|was (this|the) action approved|did nexus run a (defender )?scan|why was (my |the )?(pc|workstation|screen) locked)\b",
            re.IGNORECASE
        )

        # 5. Alert query patterns
        self.p_alert = re.compile(
            r"\b(why did nexus alert( me)?|why was i alerted|explain (the |this )?alert|what is this alert|why the alert)\b",
            re.IGNORECASE
        )

        # 6. Recommendation / "What should I do?"
        self.p_recommendation = re.compile(
            r"\b(what should i do( next)?|what do you recommend|recommended action(s)?|how should i respond|should i scan|should i block)\b",
            re.IGNORECASE
        )

        # 7. Recent activity / timeline patterns
        self.p_recent = re.compile(
            r"\b(what happened( in the)?|recent activity|recent events|security briefing|give me a security briefing|what happened (in the last|today|past)|event log|security history)\b",
            re.IGNORECASE
        )

        # 8. Specific domain explainers
        self.p_usb = re.compile(r"\b(usb|flash drive|thumb drive|removable device|removable media)\b", re.IGNORECASE)
        self.p_startup = re.compile(r"\b(startup( entry| item| change)?|persistence|run key|runonce)\b", re.IGNORECASE)
        self.p_login = re.compile(r"\b(login(s)?|failed login|logon|session unlock|brute force|auth(entication)? failure)\b", re.IGNORECASE)
        self.p_process = re.compile(r"\b(process(es)?|executable|binary|\.exe|\.dll|\.bat|\.ps1|unsigned process|temp execution)\b", re.IGNORECASE)
        self.p_action = re.compile(r"\b(action(s)?|audit ledger|audit log|audit chain|tamper|remediation|quarantine)\b", re.IGNORECASE)
        self.p_coverage = re.compile(r"\b(monitoring coverage|coverage|active monitors|sensor health|sensors active|monitor status|what is monitored|is task monitoring active|is process monitor running|sensor status)\b", re.IGNORECASE)
        self.p_denial = re.compile(r"\b(why was (the )?action (denied|rejected|blocked|cancelled)|why was it denied|why denied|why did (the )?action fail|why was it rejected)\b", re.IGNORECASE)
        self.p_approval = re.compile(r"\b(why (is )?(an? )?(owner |operator )?approval required|why (do you|nexus) need approval|why (is an? )?(owner )?challenge required|why do i have to approve|require(s)? (owner )?approval|owner approval)\b", re.IGNORECASE)
        self.p_unavailable = re.compile(r"\b(why (is )?telemetry unavailable|missing telemetry|why (is )?scheduled task(s)?( monitoring)? unavailable|unavailable due to permissions|missing data|sensor unavailable)\b", re.IGNORECASE)

        # Time window extraction regex
        self.p_time_15m = re.compile(r"\b(last 15 (min|minutes|mins)|past 15 (min|minutes|mins))\b", re.IGNORECASE)
        self.p_time_1h = re.compile(r"\b(last hour|past hour|last 60 (min|minutes|mins)|in the last hour)\b", re.IGNORECASE)
        self.p_time_today = re.compile(r"\b(today|last 24 hours|past 24 hours|past day)\b", re.IGNORECASE)
        self.p_time_startup = re.compile(r"\b(since startup|since boot|since reboot)\b", re.IGNORECASE)

    def extract_time_window(self, text: str) -> Optional[int]:
        """Returns time window in minutes if specified in text."""
        if self.p_time_15m.search(text):
            return 15
        if self.p_time_1h.search(text):
            return 60
        if self.p_time_today.search(text):
            return 1440
        if self.p_time_startup.search(text):
            return 10080
        # Generic "last X minutes/hours"
        m_mins = re.search(r"\b(last|past)\s+(\d+)\s+min(ute)?s?\b", text, re.IGNORECASE)
        if m_mins:
            return int(m_mins.group(2))
        m_hrs = re.search(r"\b(last|past)\s+(\d+)\s+hour(s)?\b", text, re.IGNORECASE)
        if m_hrs:
            return int(m_hrs.group(2)) * 60
        return None

    def extract_target_subject(self, text: str) -> Optional[str]:
        """Extracts named target file, process, threat ID, or device from user prompt."""
        # Check for explicit filename e.g. update.exe, svchost.exe
        m_exe = re.search(r"\b([a-zA-Z0-9_\-\.]+\.(exe|dll|bat|ps1|vbs|sys))\b", text, re.IGNORECASE)
        if m_exe:
            return m_exe.group(1).lower()

        # Check for threat assessment ID e.g. threat_12345
        m_threat = re.search(r"\b(threat_[a-zA-Z0-9_\-]+)\b", text, re.IGNORECASE)
        if m_threat:
            return m_threat.group(1)

        # Check for alert ID e.g. alert_12345
        m_alert = re.search(r"\b(alert_[a-zA-Z0-9_\-]+)\b", text, re.IGNORECASE)
        if m_alert:
            return m_alert.group(1)

        # Check for action ID e.g. act_12345
        m_act = re.search(r"\b(act_[a-zA-Z0-9_\-]+)\b", text, re.IGNORECASE)
        if m_act:
            return m_act.group(1)

        return None

    def is_security_query(self, text: str) -> bool:
        """
        Determines whether a user prompt is a NEXUS Shield security query
        vs. general AI conversation, research, coding, or device control.
        """
        if not text or len(text.strip()) == 0:
            return False

        intent, conf, _ = self.classify(text)
        return intent != SecurityIntentType.NOT_SECURITY and conf >= 0.65

    def classify(self, text: str) -> Tuple[str, float, Dict[str, Any]]:
        """
        Classifies user prompt into a canonical SecurityIntentType.
        Returns: (intent, confidence, metadata)
        """
        raw = text.strip()
        lower = raw.lower()

        time_window = self.extract_time_window(raw)
        subject = self.extract_target_subject(raw)

        meta = {
            "time_window_minutes": time_window,
            "target_subject": subject,
            "raw_text": raw
        }

        # 1. Negative filters for general non-security requests
        non_sec_starters = [
            "explain quantum", "what is the weather", "how to code", "write a python",
            "calculate ", "translate ", "tell me a joke", "who was ", "recipe for",
            "search the web for", "remind me to", "schedule a meeting", "how do plants"
        ]
        if any(lower.startswith(ns) for ns in non_sec_starters):
            return SecurityIntentType.NOT_SECURITY, 0.0, meta

        # 2. Risk score explanation
        if self.p_score.search(lower):
            m_num = re.search(r"\b(score|risk)\s+(\d+)\b", lower)
            if m_num:
                meta["target_score"] = int(m_num.group(2))
            return SecurityIntentType.WHY_RISK_SCORE, 0.95, meta

        # 3. Danger / malware questions
        if self.p_dangerous.search(lower):
            return SecurityIntentType.IS_THIS_DANGEROUS, 0.95, meta

        # 4. What did NEXUS do / did NEXUS change anything? / Why was PC locked?
        if self.p_did_nexus_do.search(lower):
            if "locked" in lower:
                return SecurityIntentType.EXPLAIN_ACTION, 0.95, meta
            if "change" in lower or "modify" in lower:
                return SecurityIntentType.WHAT_CHANGED, 0.95, meta
            return SecurityIntentType.WHAT_NEXUS_DID, 0.95, meta

        # 5. Alert explanation
        if self.p_alert.search(lower):
            return SecurityIntentType.WHY_ALERT, 0.95, meta

        # 6. Recommendations / next steps
        if self.p_recommendation.search(lower):
            return SecurityIntentType.WHAT_SHOULD_I_DO, 0.90, meta

        # 6b. Coverage / Sensor Health query
        if self.p_coverage.search(lower):
            return SecurityIntentType.EXPLAIN_COVERAGE, 0.95, meta

        # 6c. Denial query
        if self.p_denial.search(lower):
            return SecurityIntentType.EXPLAIN_DENIAL, 0.95, meta

        # 6d. Approval required query
        if self.p_approval.search(lower):
            return SecurityIntentType.EXPLAIN_APPROVAL_REQUIRED, 0.95, meta

        # 6e. Unavailable telemetry query
        if self.p_unavailable.search(lower):
            return SecurityIntentType.EXPLAIN_UNAVAILABLE_TELEMETRY, 0.95, meta

        # 7. Posture & Status questions
        if self.p_status.search(lower):
            if "defender" in lower:
                return SecurityIntentType.EXPLAIN_DEFENDER, 0.95, meta
            if "firewall" in lower:
                return SecurityIntentType.EXPLAIN_FIREWALL, 0.95, meta
            return SecurityIntentType.CURRENT_SECURITY_STATUS, 0.95, meta

        # 8. Action & Remediation explanations
        if "remediation" in lower or ("action" in lower and any(w in lower for w in ["status", "result", "taken", "performed", "executed", "why"])):
            return SecurityIntentType.EXPLAIN_ACTION, 0.95, meta

        # 9. Component-specific explanations
        if "defender" in lower and any(w in lower for w in ["explain", "status", "scan", "antivirus", "active", "enabled"]):
            return SecurityIntentType.EXPLAIN_DEFENDER, 0.90, meta

        if "firewall" in lower and any(w in lower for w in ["explain", "status", "profile", "active", "enabled"]):
            return SecurityIntentType.EXPLAIN_FIREWALL, 0.90, meta

        if self.p_usb.search(lower) and any(w in lower for w in ["why", "flag", "detect", "alert", "dangerous", "untrusted", "explain"]):
            return SecurityIntentType.EXPLAIN_USB, 0.90, meta

        if self.p_startup.search(lower) and any(w in lower for w in ["why", "flag", "persistence", "added", "explain", "new"]):
            return SecurityIntentType.EXPLAIN_STARTUP, 0.90, meta

        if self.p_login.search(lower) and any(w in lower for w in ["failed", "burst", "unlock", "suspicious", "explain", "why"]):
            return SecurityIntentType.EXPLAIN_LOGIN, 0.90, meta

        if subject and any(w in lower for w in ["why", "flag", "notice", "alert", "catch", "suspicious", "explain"]):
            return SecurityIntentType.EXPLAIN_PROCESS, 0.90, meta

        # 9. Recent activity / what happened / timeline
        if self.p_recent.search(lower) or (lower.startswith("what happened") and not subject):
            if "briefing" in lower or "summary" in lower:
                return SecurityIntentType.SECURITY_SUMMARY, 0.90, meta
            return SecurityIntentType.RECENT_ACTIVITY, 0.90, meta

        if lower.startswith("what happened") and subject:
            return SecurityIntentType.WHAT_HAPPENED, 0.90, meta

        if "audit" in lower and any(w in lower for w in ["log", "ledger", "chain", "tamper", "intact", "valid"]):
            return SecurityIntentType.EXPLAIN_ACTION, 0.90, meta

        # 10. Fallback: if query mentions "shield" or "nexus security"
        if any(w in lower for w in ["shield", "nexus protection", "security posture"]):
            return SecurityIntentType.SECURITY_SUMMARY, 0.70, meta

        return SecurityIntentType.NOT_SECURITY, 0.0, meta


# Global singleton instance
security_intent_classifier = SecurityIntentClassifier()


def is_security_query(text: str) -> bool:
    """
    Convenience helper to check if a query belongs to NEXUS Shield security domain.
    Returns False for general chat, coding, math, weather, etc.
    """
    intent, conf, _ = security_intent_classifier.classify(text)
    return intent != SecurityIntentType.NOT_SECURITY and conf >= 0.5

