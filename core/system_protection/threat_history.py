"""
NEXUS Shield — Threat & Detection History Monitor (Phase 1: Read-Only)
Collects recent Windows Defender threat detections via read-only PowerShell cmdlets
(Get-MpThreatDetection / Get-MpThreat) with sensitive path redaction.
"""

from __future__ import annotations
import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from .models import ThreatRecord, _redact_user_path, _format_iso_utc
from .defender_monitor import _parse_ps_date

logger = logging.getLogger("nexus.shield.threats")

DEFAULT_THREAT_TIMEOUT_SEC = 8.0
DEFAULT_CIM_BACKOFF_SEC = 60.0

THREAT_PS_COMMAND = (
    "try { "
    "$dets = Get-MpThreatDetection -ErrorAction Stop | Select-Object -First 25 -Property "
    "ThreatID, ThreatName, InitialDetectionTime, Resources, ThreatStatusErrorCode; "
    "if ($dets) { $dets | ConvertTo-Json -Compress } else { '[]' } "
    "} catch { "
    "try { "
    "$thrs = Get-MpThreat -ErrorAction Stop | Select-Object -First 25 -Property "
    "ThreatID, ThreatName, SeverityID, RollupStatus, Resources; "
    "if ($thrs) { $thrs | ConvertTo-Json -Compress } else { '[]' } "
    "} catch { "
    "[Console]::Error.WriteLine($_.Exception.Message); exit 1 "
    "} "
    "}"
)

# Severity ID mapping from Windows Defender
SEVERITY_MAP = {
    1: "Low",
    2: "Moderate",
    3: "Moderate",
    4: "High",
    5: "Severe",
}

STATUS_CODE_MAP = {
    0: "Cleaned",
    1: "Quarantined",
    2: "Removed",
    3: "Allowed",
    102: "Active",
    103: "Active",
}


class ThreatHistoryMonitor:
    """Safe read-only Windows Defender threat history collector."""

    def __init__(
        self,
        timeout_sec: float = DEFAULT_THREAT_TIMEOUT_SEC,
        cim_backoff_sec: float = DEFAULT_CIM_BACKOFF_SEC
    ):
        self.timeout_sec = timeout_sec
        self.cim_backoff_sec = cim_backoff_sec
        self._last_cim_error_ts: float = 0.0

    def reset_backoff(self) -> None:
        """Resets the adaptive CIM error backoff timer."""
        self._last_cim_error_ts = 0.0

    def collect(
        self,
        mock_output: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None,
        force_live: bool = False
    ) -> List[ThreatRecord]:
        """
        Gathers recent threat detection records with path redaction.
        If mock_output is provided, parses it directly without invoking subprocess.
        """
        t0 = time.perf_counter()

        if sys.platform != "win32" and mock_output is None:
            return []

        if mock_output is not None:
            return self._parse_json_result(mock_output, source="mock")

        # Fast path if adaptive CIM error backoff is active
        now_ts = time.time()
        in_backoff = (now_ts - self._last_cim_error_ts) < self.cim_backoff_sec
        if not force_live and in_backoff and sys.platform == "win32":
            logger.info("Threat collection skipping PowerShell during CIM backoff window.")
            return []

        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", THREAT_PS_COMMAND],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_sec
            )

            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"PowerShell exited with code {proc.returncode}"
                if any(term in err_msg.lower() for term in ("access to a cim resource", "access is denied", "cimexception", "0x80070005")):
                    self._last_cim_error_ts = time.time()
                logger.warning(f"Threat query non-zero exit: {err_msg}")
                return []

            stdout_text = proc.stdout.lstrip("\ufeff").strip()
            if not stdout_text or stdout_text in ("[]", "null"):
                return []

            try:
                data = json.loads(stdout_text)
            except json.JSONDecodeError:
                match = re.search(r'(\{.*\}|\[.*\])', stdout_text, re.DOTALL)
                if match:
                    data = json.loads(match.group(1))
                else:
                    raise

            return self._parse_json_result(data, source="Get-MpThreatDetection")

        except subprocess.TimeoutExpired:
            self._last_cim_error_ts = time.time()
            logger.warning(f"Threat query timed out after {self.timeout_sec}s")
            return []
        except Exception as e:
            logger.error(f"Error querying threat history: {e}", exc_info=True)
            return []

    def _parse_json_result(self, data: Union[List[Dict[str, Any]], Dict[str, Any]], source: str) -> List[ThreatRecord]:
        raw_list = data if isinstance(data, list) else [data]
        records: List[ThreatRecord] = []

        for item in raw_list:
            if not isinstance(item, dict):
                continue

            threat_id = str(item.get("ThreatID") or "") or None
            name = str(item.get("ThreatName") or "Unknown Threat").strip()

            # Normalize Severity
            raw_sev = item.get("SeverityID")
            if isinstance(raw_sev, int) and raw_sev in SEVERITY_MAP:
                severity = SEVERITY_MAP[raw_sev]
            elif isinstance(raw_sev, str) and raw_sev.strip():
                severity = raw_sev.strip().capitalize()
            else:
                severity = "Moderate"

            # Normalize Status
            raw_code = item.get("ThreatStatusErrorCode")
            if raw_code is None:
                raw_code = item.get("RollupStatus")
            if isinstance(raw_code, int) and raw_code in STATUS_CODE_MAP:
                status = STATUS_CODE_MAP[raw_code]
            elif isinstance(raw_code, str) and raw_code.strip():
                status = raw_code.strip().capitalize()
            else:
                status = "Detected"

            det_dt = _parse_ps_date(item.get("InitialDetectionTime"))

            # Affected Resources (Paths / URLs) with sensitive path redaction (Section 12)
            raw_res = item.get("Resources")
            affected_items: List[str] = []
            if isinstance(raw_res, list):
                for r in raw_res:
                    if r:
                        affected_items.append(_redact_user_path(str(r)))
            elif isinstance(raw_res, str) and raw_res.strip():
                affected_items.append(_redact_user_path(raw_res.strip()))

            records.append(ThreatRecord(
                threat_id=threat_id,
                name=name,
                severity=severity,
                status=status,
                detected_at=det_dt,
                affected_items=affected_items,
                source=source
            ))

        return records
