"""
NEXUS Shield — Windows Defender Monitor (Phase 2.2 Hardened)
Collects read-only antivirus, real-time protection, signature version, and scan status
from Windows Security via safe PowerShell cmdlets (Get-MpComputerStatus) with resilient
sub-millisecond Windows Registry fallback.
"""

from __future__ import annotations
import json
import logging
import os
import re
import struct
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .models import DefenderStatus, ProtectionTelemetryStatus, TelemetryEvidenceLevel, _format_iso_utc

logger = logging.getLogger("nexus.shield.defender")

DEFAULT_DEFENDER_TIMEOUT_SEC = 8.0
DEFAULT_CIM_BACKOFF_SEC = 60.0

DEFENDER_PS_COMMAND = (
    "Get-MpComputerStatus | Select-Object -Property "
    "AntivirusEnabled, RealTimeProtectionEnabled, AntispywareEnabled, "
    "BehaviorMonitorEnabled, IoavProtectionEnabled, IsTamperProtected, "
    "AMServiceEnabled, AntispywareSignatureVersion, AntivirusSignatureVersion, "
    "AntispywareSignatureLastUpdated, AntivirusSignatureLastUpdated, "
    "AMEngineVersion, QuickScanEndTime, FullScanEndTime | ConvertTo-Json -Compress"
)


def _filetime_to_datetime(raw: Any) -> Optional[datetime]:
    """Converts 8-byte Windows FILETIME binary bytes into UTC datetime."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 8:
        return None
    try:
        ft = struct.unpack('<Q', raw[:8])[0]
        if ft <= 116444736000000000:
            return None
        ts = (ft - 116444736000000000) / 10000000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except Exception:
        return None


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
    """Safe read-only Windows Defender status collector with resilient registry fallback."""

    def __init__(
        self,
        timeout_sec: float = DEFAULT_DEFENDER_TIMEOUT_SEC,
        fallback_to_registry: bool = False,
        prefer_registry: bool = False,
        cim_backoff_sec: float = DEFAULT_CIM_BACKOFF_SEC
    ):
        self.timeout_sec = timeout_sec
        self.fallback_to_registry = fallback_to_registry
        env_pref = os.environ.get("NEXUS_SHIELD_PREFER_REGISTRY", "").lower() in ("true", "1")
        self.prefer_registry = prefer_registry or env_pref
        self.cim_backoff_sec = cim_backoff_sec
        self._last_cim_error_ts: float = 0.0

    def reset_backoff(self) -> None:
        """Resets the adaptive CIM error backoff timer."""
        self._last_cim_error_ts = 0.0

    def collect(
        self,
        mock_output: Optional[Dict[str, Any]] = None,
        fallback_to_registry: Optional[bool] = None,
        prefer_registry: Optional[bool] = None,
        force_live: bool = False
    ) -> DefenderStatus:
        """
        Gathers Defender status.
        If mock_output is provided, parses it directly without invoking subprocess.
        If PowerShell fails and fallback_to_registry is True, falls back to Windows Registry.
        """
        t0 = time.perf_counter()
        use_fallback = self.fallback_to_registry if fallback_to_registry is None else fallback_to_registry
        use_prefer = self.prefer_registry if prefer_registry is None else prefer_registry
        now_iso = _format_iso_utc(datetime.now(timezone.utc))

        if mock_output is not None:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return self._parse_json_result(mock_output, duration_ms, source="mock")

        # Fast path if registry is preferred
        if use_prefer and sys.platform == "win32":
            return self._collect_from_registry(t0, ps_error="Direct registry mode configured")

        # Fast path if adaptive CIM error backoff is active
        now_ts = time.time()
        in_backoff = (now_ts - self._last_cim_error_ts) < self.cim_backoff_sec
        if not force_live and in_backoff and use_fallback and sys.platform == "win32":
            logger.info("WMI/CIM access denied backoff active; bypassing doomed PowerShell invocation and using registry fallback.")
            return self._collect_from_registry(t0, ps_error="WMI/CIM access denied (adaptive backoff active)")

        # Non-Windows environment check
        if sys.platform != "win32" and mock_output is None:
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                source="platform_check",
                error="NEXUS Shield Defender monitoring supports Windows systems.",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                collected_at=now_iso
            )

        if mock_output is not None:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return self._parse_json_result(mock_output, duration_ms, source="mock")

        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", DEFENDER_PS_COMMAND],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_sec
            )
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)

            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"PowerShell exited with code {proc.returncode}"
                if any(term in err_msg.lower() for term in ("access to a cim resource", "access is denied", "cimexception", "0x80070005")):
                    self._last_cim_error_ts = time.time()
                logger.warning(f"Windows Defender query non-zero exit: {err_msg}")
                if use_fallback and sys.platform == "win32":
                    logger.info("Falling back to Windows Registry for Defender telemetry.")
                    return self._collect_from_registry(t0, ps_error=err_msg)
                return DefenderStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                    source="Get-MpComputerStatus",
                    error=f"Defender query failed: {err_msg}",
                    duration_ms=duration_ms,
                    collected_at=now_iso,
                    evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                    confidence_score=0.0,
                    effective_state_verified=False,
                )

            stdout_text = proc.stdout.lstrip("\ufeff").strip()
            if not stdout_text:
                if use_fallback and sys.platform == "win32":
                    logger.info("Defender cmdlet returned empty output, falling back to registry.")
                    return self._collect_from_registry(t0, ps_error="Cmdlet returned empty output")
                return DefenderStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    source="Get-MpComputerStatus",
                    error="Defender cmdlet returned empty output.",
                    duration_ms=duration_ms,
                    collected_at=now_iso,
                    evidence_level=TelemetryEvidenceLevel.UNAVAILABLE.value,
                    confidence_score=0.0,
                    effective_state_verified=False,
                )

            try:
                data = json.loads(stdout_text)
            except json.JSONDecodeError:
                match = re.search(r'(\{.*\}|\[.*\])', stdout_text, re.DOTALL)
                if match:
                    data = json.loads(match.group(1))
                else:
                    raise

            return self._parse_json_result(data, duration_ms, source="Get-MpComputerStatus")

        except subprocess.TimeoutExpired:
            self._last_cim_error_ts = time.time()
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.warning(f"Windows Defender query timed out after {self.timeout_sec}s")
            if use_fallback and sys.platform == "win32":
                logger.info("Defender query timed out, falling back to registry.")
                return self._collect_from_registry(t0, ps_error=f"Query timed out after {self.timeout_sec:.1f}s")
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-MpComputerStatus",
                error=f"Defender query timed out after {self.timeout_sec:.1f}s",
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                confidence_score=0.0,
                effective_state_verified=False,
            )
        except Exception as e:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.error(f"Error querying Windows Defender: {e}", exc_info=True)
            if use_fallback and sys.platform == "win32":
                logger.info("Exception during Defender query, falling back to registry.")
                return self._collect_from_registry(t0, ps_error=str(e))
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-MpComputerStatus",
                error=f"Defender error: {str(e)}",
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                confidence_score=0.0,
                effective_state_verified=False,
            )

    def _collect_from_registry(self, t0: float, ps_error: Optional[str] = None) -> DefenderStatus:
        """Fallback read-only telemetry collector via Windows Registry."""
        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc)

        if sys.platform != "win32":
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                source="platform_check",
                error="Windows Registry is only available on Win32.",
                duration_ms=duration_ms,
                collected_at=now_iso
            )

        try:
            import winreg

            def _get_val(k, name, default=None):
                try:
                    return winreg.QueryValueEx(k, name)[0]
                except OSError:
                    return default

            # 1. Main Windows Defender key
            k_def = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Defender")
            dis_av = _get_val(k_def, "DisableAntiVirus", 0)
            dis_as = _get_val(k_def, "DisableAntiSpyware", 0)
            passive = _get_val(k_def, "PassiveMode", 0)

            av_en = bool(dis_av == 0 and passive == 0)
            as_en = bool(dis_as == 0)

            # 2. Real-Time Protection key
            rtp_en = None
            bm_en = None
            cloud_en = None
            try:
                k_rtp = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Defender\Real-Time Protection")
                dpa_dis = _get_val(k_rtp, "DpaDisabled", 0)
                rtp_en = bool(dpa_dis == 0 and av_en)
                bm_dis = _get_val(k_rtp, "DisableBehaviorMonitoring", 0)
                bm_en = bool(bm_dis == 0)
                ioav_dis = _get_val(k_rtp, "DisableIOAVProtection", 0)
                cloud_en = bool(ioav_dis == 0)
            except OSError:
                rtp_en = av_en

            # 3. Signature Updates key
            engine_ver = None
            sig_ver = None
            sig_dt = None
            sig_age_hours = None
            try:
                k_sig = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Defender\Signature Updates")
                engine_ver = _get_val(k_sig, "EngineVersion")
                sig_ver = _get_val(k_sig, "AVSignatureVersion") or _get_val(k_sig, "ASSignatureVersion")
                raw_sig_ts = _get_val(k_sig, "SignaturesLastUpdated")
                sig_dt = _filetime_to_datetime(raw_sig_ts)
                if sig_dt:
                    sig_age_hours = max(0.0, (now_utc - sig_dt).total_seconds() / 3600.0)
            except OSError:
                pass

            # 4. Scan key
            quick_scan_dt = None
            full_scan_dt = None
            try:
                k_scan = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Defender\Scan")
                scan_type = _get_val(k_scan, "LastScanType")
                raw_scan_ts = _get_val(k_scan, "LastScanRun")
                scan_dt = _filetime_to_datetime(raw_scan_ts)
                if scan_dt:
                    if scan_type == 1:
                        quick_scan_dt = scan_dt
                    elif scan_type == 2:
                        full_scan_dt = scan_dt
                    else:
                        quick_scan_dt = scan_dt
            except OSError:
                pass

            duration_ms = round((time.perf_counter() - t0) * 1000, 2)

            raw_config = {
                "DisableAntiVirus": dis_av,
                "DisableAntiSpyware": dis_as,
                "PassiveMode": passive,
                "DpaDisabled": dpa_dis,
                "DisableBehaviorMonitoring": bm_dis,
                "DisableIOAVProtection": ioav_dis,
                "EngineVersion": engine_ver,
                "AVSignatureVersion": sig_ver,
            }

            # Classify effective state vs configuration
            conflict_detected = False
            conflict_details = None

            if dis_av == 1:
                # Explicitly disabled in registry policy
                status_val = ProtectionTelemetryStatus.DISABLED.value
                av_effective = False
                rtp_effective = False
            elif passive == 1:
                # Passive mode alongside third-party antivirus
                status_val = ProtectionTelemetryStatus.PARTIAL.value
                av_effective = False
                rtp_effective = False
                conflict_detected = True
                conflict_details = "Defender in Passive Mode; third-party antivirus active"
            elif dpa_dis == 1:
                # Real-time protection disabled in registry
                status_val = ProtectionTelemetryStatus.DISABLED.value
                av_effective = True
                rtp_effective = False
            else:
                # Registry configuration indicates enabled, but effective runtime protection
                # cannot be verified from registry configuration alone.
                status_val = ProtectionTelemetryStatus.UNKNOWN.value
                av_effective = None
                rtp_effective = None
                raw_config["configured_antivirus_enabled"] = True
                raw_config["configured_real_time_protection"] = True
                conflict_details = "Configuration indicates enabled, but effective runtime state is unverified without authoritative WMI/CIM query"

            return DefenderStatus(
                available=True,
                status=status_val,
                antivirus_enabled=av_effective,
                antispyware_enabled=as_en,
                real_time_protection_enabled=rtp_effective,
                behavior_monitor_enabled=bm_en,
                cloud_protection_enabled=cloud_en,
                tamper_protection_enabled=None,
                engine_version=engine_ver,
                signature_version=sig_ver,
                signature_updated_at=sig_dt,
                signature_age_hours=sig_age_hours,
                last_quick_scan_at=quick_scan_dt,
                last_full_scan_at=full_scan_dt,
                source="windows_registry",
                error=None,
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                confidence_score=0.4,
                effective_state_verified=False,
                raw_configuration=raw_config,
                conflict_detected=conflict_detected,
                conflict_details=conflict_details,
            )
        except Exception as reg_err:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            err_details = f"PowerShell query failed: {ps_error}; Registry fallback failed: {reg_err}"
            logger.warning(f"Windows Defender collection failed: {err_details}")
            return DefenderStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="platform_telemetry",
                error=err_details,
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                confidence_score=0.0,
                effective_state_verified=False,
            )

    def _parse_json_result(self, data: Any, duration_ms: float, source: str) -> DefenderStatus:
        """Normalizes parsed dictionary or collection into DefenderStatus model."""
        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc)

        if isinstance(data, list):
            data = data[0] if data else {}
        elif not isinstance(data, dict):
            data = {}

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

        ev_level = (
            TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
            if source in ("Get-MpComputerStatus", "mock", "authoritative")
            else TelemetryEvidenceLevel.CONFIGURATION_ONLY.value
        )
        conf_score = 1.0 if ev_level == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value else 0.4
        verified = (ev_level == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value)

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
            duration_ms=duration_ms,
            collected_at=now_iso,
            evidence_level=ev_level,
            confidence_score=conf_score,
            effective_state_verified=verified,
            raw_configuration=None,
            conflict_detected=False,
            conflict_details=None,
        )
