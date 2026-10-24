"""
NEXUS Authentication: Sanitized Security Audit Logger.
Persists structured authentication and authorization events to data/auth/auth_audit.log
and emits canonical events to NEXUS Shield event store when available.
Redacts all passwords, session tokens, CSRF tokens, and secret identifiers.
"""

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any


MAX_LOG_ENTRIES = 2000


class AuthAuditLogger:
    def __init__(self, log_path: Optional[Path] = None):
        self._lock = threading.Lock()
        self.reconfigure(log_path)

    def reconfigure(self, log_path: Optional[Path] = None):
        """Reconfigures the log path in-place."""
        with self._lock:
            if log_path is None:
                auth_dir_env = os.environ.get("NEXUS_AUTH_DIR")
                if auth_dir_env:
                    self.log_path = Path(auth_dir_env) / "auth_audit.log"
                elif os.environ.get("NEXUS_TEST_MODE") == "1":
                    raise RuntimeError(
                        "NEXUS_TEST_MODE is active but NEXUS_AUTH_DIR is not configured. "
                        "Failing closed to protect owner audit ledger."
                    )
                else:
                    self.log_path = Path(__file__).resolve().parent.parent.parent / "data" / "auth" / "auth_audit.log"
            else:
                self.log_path = Path(log_path)
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log_event(
        self,
        event_type: str,
        subject: str,
        client_ip: str,
        success: bool,
        details: Optional[Dict[str, Any]] = None,
    ):
        """
        Record a sanitized audit entry.
        Never includes sensitive tokens, credentials, or passwords.
        """
        now = datetime.now(timezone.utc).isoformat()
        
        # Sanitize details
        safe_details = {}
        if details:
            for k, v in details.items():
                if any(sec in k.lower() for sec in ["pass", "token", "secret", "cookie", "auth", "key"]):
                    safe_details[k] = "[REDACTED]"
                else:
                    safe_details[k] = str(v)[:200]

        entry = {
            "timestamp": now,
            "event_type": event_type,
            "subject": subject[:50] if subject else "anonymous",
            "client_ip": client_ip,
            "success": success,
            "details": safe_details,
        }

        with self._lock:
            try:
                line = json.dumps(entry) + "\n"
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line)
            except Exception as e:
                print(f"[AUTH AUDIT ERROR] Failed to write audit log: {e}")

        # Also emit to Shield EventStore if Shield is initialized
        try:
            from core.system_protection.event_store import ShieldEventStore
            from core.system_protection.events import SecurityEvent, EventType, EventSeverity
            
            # Map auth event to appropriate severity
            severity = EventSeverity.INFO if success else EventSeverity.MEDIUM
            if event_type in ["CSRF_VIOLATION", "AUTH_RATE_LIMITED"]:
                severity = EventSeverity.HIGH

            event = SecurityEvent(
                id=f"auth-{int(datetime.now().timestamp() * 1000)}",
                event_type=EventType.LOGIN_SUCCESS if success else EventType.LOGIN_FAILURE,
                timestamp_utc=datetime.now(timezone.utc),
                source="auth_manager",
                severity=severity,
                title=f"Authentication Event: {event_type}",
                description=f"Auth event {event_type} for subject '{subject}' from {client_ip} (success={success})",
                subject=subject or "system",
                metadata={"event_type": event_type, "client_ip": client_ip, **safe_details}
            )
            store = ShieldEventStore()
            store.record_event(event)
            store.close()
        except Exception:
            # Shield store is optional during early bootstrap or unit tests
            pass
