"""
NEXUS Shield Phase 5: Transient Security Context Manager.

Tracks conversation-scoped active security context (selected assessment, alert, event, action).
Provides pronoun resolution ("Why did you flag it?", "Did it get resolved?") without long-term leakage.
"""

from __future__ import annotations
import re
import threading
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Optional


@dataclass
class SecurityContext:
    session_id: Optional[str] = None
    selected_assessment_id: Optional[str] = None
    selected_event_id: Optional[str] = None
    selected_alert_id: Optional[str] = None
    selected_action_id: Optional[str] = None
    selected_subject: Optional[str] = None
    time_window_minutes: Optional[int] = None
    last_query: Optional[str] = None

    def update_from_query(self, query: str, explicit_context: Optional[Dict[str, Any]] = None):
        if explicit_context:
            if explicit_context.get("assessment_id"):
                self.selected_assessment_id = str(explicit_context["assessment_id"]).strip()
            if explicit_context.get("event_id"):
                self.selected_event_id = str(explicit_context["event_id"]).strip()
            if explicit_context.get("alert_id"):
                self.selected_alert_id = str(explicit_context["alert_id"]).strip()
            if explicit_context.get("action_id"):
                self.selected_action_id = str(explicit_context["action_id"]).strip()
            if explicit_context.get("subject"):
                self.selected_subject = str(explicit_context["subject"]).strip()
            if explicit_context.get("time_window_minutes"):
                self.time_window_minutes = int(explicit_context["time_window_minutes"])

        # Extract explicit IDs from query text if present
        m_threat = re.search(r"\b(threat_[a-zA-Z0-9_\-]+)\b", query, re.IGNORECASE)
        if m_threat:
            self.selected_assessment_id = m_threat.group(1)

        m_alert = re.search(r"\b(alert_[a-zA-Z0-9_\-]+)\b", query, re.IGNORECASE)
        if m_alert:
            self.selected_alert_id = m_alert.group(1)

        m_act = re.search(r"\b(act_[a-zA-Z0-9_\-]+)\b", query, re.IGNORECASE)
        if m_act:
            self.selected_action_id = m_act.group(1)

        m_exe = re.search(r"\b([a-zA-Z0-9_\-\.]+\.(exe|dll|bat|ps1|vbs|sys))\b", query, re.IGNORECASE)
        if m_exe:
            self.selected_subject = m_exe.group(1).lower()

        self.last_query = query

    def to_dict(self) -> Dict[str, Any]:
        return {
            "selected_assessment_id": self.selected_assessment_id,
            "selected_event_id": self.selected_event_id,
            "selected_alert_id": self.selected_alert_id,
            "selected_action_id": self.selected_action_id,
            "selected_subject": self.selected_subject,
            "time_window_minutes": self.time_window_minutes,
            "last_query": self.last_query
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> SecurityContext:
        return cls(
            selected_assessment_id=d.get("selected_assessment_id") or d.get("assessment_id"),
            selected_event_id=d.get("selected_event_id") or d.get("event_id"),
            selected_alert_id=d.get("selected_alert_id") or d.get("alert_id"),
            selected_action_id=d.get("selected_action_id") or d.get("action_id"),
            selected_subject=d.get("selected_subject") or d.get("subject"),
            time_window_minutes=d.get("time_window_minutes"),
            last_query=d.get("last_query")
        )


class SecurityConversationContextManager:
    """Manages active in-memory transient security context per conversation session."""

    def __init__(self):
        self._contexts: Dict[str, SecurityContext] = {}
        self._lock = threading.Lock()

    def get_context(self, session_id: str = "default") -> SecurityContext:
        with self._lock:
            if session_id not in self._contexts:
                self._contexts[session_id] = SecurityContext()
            return self._contexts[session_id]

    def update_context(
        self,
        session_id: str = "default",
        query: str = "",
        explicit_context: Optional[Dict[str, Any]] = None
    ) -> SecurityContext:
        with self._lock:
            if session_id not in self._contexts:
                self._contexts[session_id] = SecurityContext()
            ctx = self._contexts[session_id]
            ctx.update_from_query(query, explicit_context)
            return ctx

    def clear_context(self, session_id: str = "default"):
        with self._lock:
            if session_id in self._contexts:
                del self._contexts[session_id]


# Global singleton instance
security_context_manager = SecurityConversationContextManager()
