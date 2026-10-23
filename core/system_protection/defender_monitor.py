"""
NEXUS Shield — Windows Defender Monitor (Phase 1: Read-Only)
Collects read-only antivirus, real-time protection, signature version, and scan status
from Windows Security via safe PowerShell cmdlets (Get-MpComputerStatus).
"""

from __future__ import annotations
import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .models import DefenderStatus, ProtectionTelemetryStatus

logger = logging.getLogger("nexus.shield.defender")

DEFAULT_DEFENDER_TIMEOUT_SEC = 15.0

DEFENDER_PS_COMMAND = (
    "Get-MpComputerStatus | Select-Object -Property "
    "AntivirusEnabled, RealTimeProtectionEnabled, AntispywareEnabled, "
    "BehaviorMonitorEnabled, IoavProtectionEnabled, IsTamperProtected, "
    "AMServiceEnabled, AntispywareSignatureVersion, AntivirusSignatureVersion, "
    "AntispywareSignatureLastUpdated, AntivirusSignatureLastUpdated, "
    "AMEngineVersion, QuickScanEndTime, FullScanEndTime | ConvertTo-Json -Compress"
)


def _parse_ps_date(val: Any) -> Optional[datetime]:
    """Parses Microsoft /Date(ms)/ or ISO 8601 strings into timezone-aware UTC datetime."""
    if not val:
        return None
    if isinstance(val, (int, float)):
        return datetime.fromtimestamp(val / 1000.0 if val > 1e11 else val, tz=timezone.utc)
    
    val_str = str(val).strip()
    # Match /Date(1792135120000)/ or \/Date(1792135120000)\/
    m = re.search(r'/Date\((\d+)(?:[+-]\d+)?\)/', val_str)
    if m:
        try:
            ts_ms = int(m.group(1))
            return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        except Exception:
            return None

    try:
        clean_iso = val_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_iso)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


class DefenderMonitor:
    """Safe read-only Windows Defender status collector."""

    def __init__(self, timeout_sec: float = DEFAULT_DEFENDER_TIMEOUT_SEC):
        self.timeout_sec = timeout_sec

    def collect(self, mock_output: Optional[Dict[str, Any]] = None) -> DefenderStatus:
        """
        Gathers Defender status.
        If mock_output is provided, parses it directly without invoking subprocess.
        """
        t0 = time.perf_counter()

        # Non-Windows environment check (Section 39)
        if sys.platform != "win32" and mock_output is None:
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                source="platform_check",
                error="NEXUS Shield Phase 1 currently supports Windows security telemetry.",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2)
            )

        if mock_output is not None:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return self._parse_json_result(mock_output, duration_ms, source="mock")

        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", DEFENDER_PS_COMMAND],
                capture_output=True,
                text=True,
                timeout=self.timeout_sec
            )
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)

            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"PowerShell exited with code {proc.returncode}"
                logger.warning(f"Windows Defender query non-zero exit: {err_msg}")
                return DefenderStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                    source="Get-MpComputerStatus",
                    error=f"Defender query failed: {err_msg}",
                    duration_ms=duration_ms
                )

            stdout_text = proc.stdout.strip()
            if not stdout_text:
                return DefenderStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    source="Get-MpComputerStatus",
                    error="Defender cmdlet returned empty output.",
                    duration_ms=duration_ms
                )

            data = json.loads(stdout_text)
            return self._parse_json_result(data, duration_ms, source="Get-MpComputerStatus")

        except subprocess.TimeoutExpired:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.warning(f"Windows Defender query timed out after {self.timeout_sec}s")
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-MpComputerStatus",
                error=f"Defender query timed out after {self.timeout_sec:.1f}s",
                duration_ms=duration_ms
            )
        except Exception as e:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.error(f"Error querying Windows Defender: {e}", exc_info=True)
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-MpComputerStatus",
                error=f"Defender error: {str(e)}",
                duration_ms=duration_ms
            )

    def _parse_json_result(self, data: Dict[str, Any], duration_ms: float, source: str) -> DefenderStatus:
        """Normalizes parsed dictionary into DefenderStatus model."""
        now_utc = datetime.now(timezone.utc)

        # Parse signature update timestamps
        sig_dt = _parse_ps_date(data.get("AntivirusSignatureLastUpdated")) or _parse_ps_date(data.get("AntispywareSignatureLastUpdated"))
        sig_age_hours = None
        if sig_dt:
            sig_age_hours = max(0.0, (now_utc - sig_dt).total_seconds() / 3600.0)

        quick_scan_dt = _parse_ps_date(data.get("QuickScanEndTime"))
        full_scan_dt = _parse_ps_date(data.get("FullScanEndTime"))

        def _to_bool(val: Any) -> Optional[bool]:
            if val is None:
                return None
            if isinstance(val, bool):
                return val
            if isinstance(val, (int, float)):
                if val in (1, 1.0):
                    return True
                if val in (0, 0.0, 2, 2.0):
                    return False
                return None
            if isinstance(val, str):
                s = val.strip().lower()
                if s in ("true", "1", "yes", "enabled", "active"):
                    return True
                if s in ("false", "0", "2", "no", "disabled", "inactive"):
                    return False
                return None
            return bool(val)

        av_en = _to_bool(data.get("AntivirusEnabled"))
        rtp_en = _to_bool(data.get("RealTimeProtectionEnabled"))
        as_en = _to_bool(data.get("AntispywareEnabled"))
        bm_en = _to_bool(data.get("BehaviorMonitorEnabled"))
        cloud_en = _to_bool(data.get("IoavProtectionEnabled"))
        tamper_en = _to_bool(data.get("IsTamperProtected"))

        # Determine status
        if av_en is True and rtp_en is True:
            status_val = ProtectionTelemetryStatus.ENABLED.value
        elif av_en is False or rtp_en is False:
            status_val = ProtectionTelemetryStatus.DISABLED.value
        elif av_en is None and rtp_en is None:
            status_val = ProtectionTelemetryStatus.UNKNOWN.value
        else:
            status_val = ProtectionTelemetryStatus.PARTIAL.value

        return DefenderStatus(
            available=True,
            status=status_val,
            antivirus_enabled=av_en,
            antispyware_enabled=as_en,
            real_time_protection_enabled=rtp_en,
            behavior_monitor_enabled=bm_en,
            cloud_protection_enabled=cloud_en,
            tamper_protection_enabled=tamper_en,
            engine_version=data.get("AMEngineVersion"),
            signature_version=data.get("AntivirusSignatureVersion") or data.get("AntispywareSignatureVersion"),
            signature_updated_at=sig_dt,
            signature_age_hours=sig_age_hours,
            last_quick_scan_at=quick_scan_dt,
            last_full_scan_at=full_scan_dt,
            source=source,
            error=None,
            duration_ms=duration_ms
        )
