"""
NEXUS Shield Phase 3: Signal Correlation Engine.

Correlates incoming SecuritySignal instances across:
- Subject entities (Processes, Persistence Entries, USB Peripherals, Accounts)
- Cross-domain relationships (e.g., Temp process matching Startup persistence, USB followed by execution)
- Strict temporal relevance windows (10m for process/startup, 10m for USB/execution, 5m for login bursts)

Ensures evidence-based grouping with zero black-box heuristics or double-counting.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
import logging
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .threat_models import SecuritySignal, SignalType

logger = logging.getLogger("nexus.shield.correlation")


@dataclass
class SignalCluster:
    """Group of correlated security signals tied to a common subject entity."""
    cluster_id: str
    subject_type: str
    subject_id: Optional[str]
    subject_label: str
    created_at_utc: datetime
    updated_at_utc: datetime
    signals: List[SecuritySignal] = field(default_factory=list)

    def add_signal(self, signal: SecuritySignal) -> None:
        # Check if already present by signal.id or identical content to prevent double-counting
        for s in self.signals:
            if s.id == signal.id:
                return
            if s.signal_type == signal.signal_type and s.subject_id == signal.subject_id:
                # If they share identical evidence events, it's a replayed event
                if s.evidence_event_ids and set(s.evidence_event_ids) == set(signal.evidence_event_ids):
                    return

        self.signals.append(signal)
        if signal.timestamp_utc > self.updated_at_utc:
            self.updated_at_utc = signal.timestamp_utc
        if signal.timestamp_utc < self.created_at_utc:
            self.created_at_utc = signal.timestamp_utc


class CorrelationEngine:
    """Correlates security signals into unified entity clusters using subject and temporal matching."""

    # Time windows (in seconds)
    WINDOW_PROCESS_STARTUP = 600.0   # 10 minutes
    WINDOW_USB_PROCESS = 600.0       # 10 minutes
    WINDOW_LOGIN_BURST = 300.0       # 5 minutes
    WINDOW_POSTURE = 1800.0          # 30 minutes

    def __init__(self):
        # In-memory working clusters: cluster_key -> SignalCluster
        self._clusters: Dict[str, SignalCluster] = {}
        # Recent USB insertions: (timestamp, device_name, is_storage)
        self._recent_usb_insertions: List[Tuple[float, str, bool, str]] = []
        # Recent login failure bursts: (timestamp, account_name)
        self._recent_login_bursts: List[Tuple[float, str]] = []

    def ingest_signals(
        self,
        signals: List[SecuritySignal],
        current_time: Optional[datetime] = None
    ) -> List[SignalCluster]:
        """
        Ingests a list of new SecuritySignal objects, updates active clusters,
        and returns all currently active correlated clusters.
        """
        now = current_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now_ts = now.timestamp()

        for sig in signals:
            self._route_signal(sig, now_ts)

        # Expire old clusters that have no activity past their relevance windows
        self._prune_expired_clusters(now)

        return list(self._clusters.values())

    def _route_signal(self, sig: SecuritySignal, now_ts: float) -> None:
        """Associates a signal with an existing cluster or establishes a new cluster."""
        # 1. Track environmental context
        if sig.signal_type in (SignalType.UNKNOWN_USB_INSERTED, SignalType.REVOKED_USB_CONNECTED):
            is_storage = sig.metadata.get("is_storage", False)
            dev_name = sig.metadata.get("device_name", "USB Device")
            self._recent_usb_insertions.append((sig.timestamp_utc.timestamp(), dev_name, is_storage, sig.id))

        elif sig.signal_type in (SignalType.REPEATED_LOGIN_FAILURES, SignalType.ACCOUNT_LOCKED_OUT):
            acct = sig.subject_id or "User"
            self._recent_login_bursts.append((sig.timestamp_utc.timestamp(), acct.lower()))

        # 2. Determine cluster key
        cluster_key, subject_type, subject_id, subject_label = self._resolve_cluster_identity(sig)

        # Check cross-subject links (e.g., matching a process to a startup, task, or service cluster)
        matched_key = self._find_matching_cluster(sig, cluster_key)
        if matched_key and matched_key in self._clusters:
            target_cluster = self._clusters[matched_key]
            target_cluster.add_signal(sig)
            return

        # Create or update direct cluster
        if cluster_key not in self._clusters:
            self._clusters[cluster_key] = SignalCluster(
                cluster_id=f"cluster_{cluster_key}",
                subject_type=subject_type,
                subject_id=subject_id,
                subject_label=subject_label,
                created_at_utc=sig.timestamp_utc,
                updated_at_utc=sig.timestamp_utc,
                signals=[sig]
            )
        else:
            self._clusters[cluster_key].add_signal(sig)

        # 3. Check cross-correlation: Did this process start within 10 min of an external USB insertion?
        if sig.subject_type == "process" and sig.signal_type in (
            SignalType.TEMP_PATH_EXECUTION,
            SignalType.REMOVABLE_MEDIA_EXECUTION,
            SignalType.UNSIGNED_PROCESS
        ):
            sig_ts = sig.timestamp_utc.timestamp()
            matching_usb = [
                usb for usb in self._recent_usb_insertions
                if 0 <= abs(sig_ts - usb[0]) <= self.WINDOW_USB_PROCESS
            ]
            if matching_usb:
                # Add cross-correlation metadata to the cluster
                usb_ts, usb_name, is_storage, usb_sig_id = matching_usb[-1]
                # Synthesize correlated USB-execution signal if not already present
                if not any(s.signal_type == "USB_LINKED_EXECUTION" for s in self._clusters[cluster_key].signals):
                    usb_corr_sig = SecuritySignal.create(
                        signal_type="USB_LINKED_EXECUTION",
                        severity="MEDIUM",
                        weight=10,
                        subject_type="process",
                        subject_id=subject_id,
                        description=f"Process executed within 10 minutes of connecting external device: '{usb_name}'.",
                        evidence_event_ids=[usb_sig_id],
                        metadata={"usb_device": usb_name, "is_storage": is_storage},
                        timestamp_utc=sig.timestamp_utc
                    )
                    self._clusters[cluster_key].add_signal(usb_corr_sig)

    def _resolve_cluster_identity(self, sig: SecuritySignal) -> Tuple[str, str, Optional[str], str]:
        """Normalizes and extracts a stable subject identifier and label."""
        sub_type = sig.subject_type or "system"
        sub_id = sig.subject_id

        if sub_type == "process":
            # Normalize path or filename
            norm_id = self._normalize_path(sub_id) if sub_id else "unknown_process"
            label = os.path.basename(norm_id) if "\\" in norm_id or "/" in norm_id else norm_id
            return f"proc_{norm_id}", "process", norm_id, label

        elif sub_type == "startup":
            norm_id = self._normalize_path(sub_id) if sub_id else "unknown_startup"
            name = sig.metadata.get("name") or os.path.basename(norm_id)
            return f"startup_{norm_id}", "startup", norm_id, name

        elif sub_type == "task":
            norm_id = self._normalize_path(sub_id) if sub_id else "unknown_task"
            name = sig.metadata.get("name") or sig.metadata.get("task_name") or os.path.basename(norm_id)
            return f"task_{norm_id}", "task", norm_id, name

        elif sub_type == "service":
            norm_id = (sub_id or "unknown_service").lower()
            name = sig.metadata.get("name") or sig.metadata.get("service_name") or os.path.basename(norm_id)
            return f"service_{norm_id}", "service", norm_id, name

        elif sub_type == "device":
            norm_id = sub_id or "unknown_usb"
            label = sig.metadata.get("device_name") or norm_id
            return f"usb_{norm_id}", "device", norm_id, label

        elif sub_type == "account":
            norm_id = (sub_id or "unknown_user").lower()
            return f"account_{norm_id}", "account", norm_id, norm_id

        else:
            return f"sys_{sub_id or 'global'}", "system", sub_id or "system", "Host Security Posture"

    def _find_matching_cluster(self, sig: SecuritySignal, current_key: str) -> Optional[str]:
        """Finds cross-domain matches (e.g., Process binary matching Startup/Task/Service target)."""
        sub_id = sig.subject_id
        if not sub_id:
            return None

        norm_target = self._normalize_path(sub_id).lower()
        target_basename = os.path.basename(norm_target)

        # Check existing clusters
        for key, cluster in self._clusters.items():
            if key == current_key:
                continue

            types = {sig.subject_type, cluster.subject_type}
            if types in [
                {"process", "startup"},
                {"process", "task"},
                {"process", "service"},
                {"startup", "task"},
                {"startup", "service"},
            ]:
                c_id = self._normalize_path(cluster.subject_id or "").lower()
                c_basename = os.path.basename(c_id)

                # Direct path match or target executable match
                if norm_target == c_id or (target_basename and target_basename == c_basename):
                    # Check temporal window (must be within 10 minutes)
                    diff_sec = abs((sig.timestamp_utc - cluster.updated_at_utc).total_seconds())
                    if diff_sec <= self.WINDOW_PROCESS_STARTUP:
                        return key

        return None

    def _normalize_path(self, path: Optional[str]) -> str:
        """Normalizes file and executable paths for cross-signal comparison."""
        if not path:
            return ""
        # Strip quotes and leading/trailing whitespace
        cleaned = path.strip().strip('"').strip("'")
        # Extract first executable component if contains arguments
        m = re.match(r"^([a-zA-Z]:\\[^ \t\r\n]+\.exe)", cleaned, re.IGNORECASE)
        if m:
            cleaned = m.group(1)
        return cleaned.lower()

    def _prune_expired_clusters(self, now: datetime) -> None:
        """Removes clusters whose signals have aged out past maximum correlation window."""
        max_retention_sec = 86400.0  # Keep active in-memory clusters up to 24h
        now_ts = now.timestamp()

        expired_keys = []
        for key, cluster in self._clusters.items():
            if (now - cluster.updated_at_utc).total_seconds() > max_retention_sec:
                expired_keys.append(key)

        for k in expired_keys:
            del self._clusters[k]

        # Prune context lists
        self._recent_usb_insertions = [
            usb for usb in self._recent_usb_insertions
            if (now_ts - usb[0]) <= self.WINDOW_USB_PROCESS * 2
        ]
        self._recent_login_bursts = [
            lb for lb in self._recent_login_bursts
            if (now_ts - lb[0]) <= self.WINDOW_LOGIN_BURST * 2
        ]
