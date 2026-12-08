"""
NEXUS Shield — Windows Firewall Monitor (Phase 2.2 Hardened)
Collects read-only firewall profile states (Domain, Private, Public)
via safe PowerShell cmdlets (Get-NetFirewallProfile) with resilient
sub-millisecond Windows Registry fallback.
"""

from __future__ import annotations
import json
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from .models import (
    FirewallProfileStatus,
    FirewallStatus,
    ProtectionTelemetryStatus,
    TelemetryEvidenceLevel,
    _format_iso_utc,
)

logger = logging.getLogger("nexus.shield.firewall")

DEFAULT_FIREWALL_TIMEOUT_SEC = 8.0
DEFAULT_CIM_BACKOFF_SEC = 60.0

FIREWALL_PS_COMMAND = (
    "Get-NetFirewallProfile | Select-Object -Property "
    "Name, Enabled, DefaultInboundAction, DefaultOutboundAction | ConvertTo-Json -Compress"
)

PROFILE_NAME_MAP = {
    1: "Domain",
    2: "Private",
    4: "Public",
    "1": "Domain",
    "2": "Private",
    "4": "Public",
    "domain": "Domain",
    "standard": "Private",
    "private": "Private",
    "public": "Public",
}

ACTION_MAP = {
    0: "Block",
    1: "Allow",
    2: "Block",
    "0": "Block",
    "1": "Allow",
    "2": "Block",
    "block": "Block",
    "allow": "Allow",
    "notconfigured": "Block",
}


class FirewallMonitor:
    """Safe read-only Windows Firewall status collector with resilient registry fallback."""

    def __init__(
        self,
        timeout_sec: float = DEFAULT_FIREWALL_TIMEOUT_SEC,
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
        mock_output: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None,
        fallback_to_registry: Optional[bool] = None,
        prefer_registry: Optional[bool] = None,
        force_live: bool = False
    ) -> FirewallStatus:
        """
        Gathers Windows Firewall status across profiles.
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

        if sys.platform != "win32" and mock_output is None:
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                source="platform_check",
                error="NEXUS Shield Firewall monitoring supports Windows systems.",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                collected_at=now_iso
            )

        if mock_output is not None:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return self._parse_json_result(mock_output, duration_ms, source="mock")

        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", FIREWALL_PS_COMMAND],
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
                logger.warning(f"Windows Firewall query non-zero exit: {err_msg}")
                if use_fallback and sys.platform == "win32":
                    logger.info("Falling back to Windows Registry for Firewall telemetry.")
                    return self._collect_from_registry(t0, ps_error=err_msg)
                return FirewallStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                    source="Get-NetFirewallProfile",
                    error=f"Firewall query failed: {err_msg}",
                    duration_ms=duration_ms,
                    collected_at=now_iso,
                    evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                    confidence_score=0.0,
                    effective_state_verified=False,
                )

            stdout_text = proc.stdout.lstrip("\ufeff").strip()
            if not stdout_text:
                if use_fallback and sys.platform == "win32":
                    logger.info("Firewall cmdlet returned empty output, falling back to registry.")
                    return self._collect_from_registry(t0, ps_error="Cmdlet returned empty output")
                return FirewallStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    source="Get-NetFirewallProfile",
                    error="Firewall cmdlet returned empty output.",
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

            return self._parse_json_result(data, duration_ms, source="Get-NetFirewallProfile")

        except subprocess.TimeoutExpired:
            self._last_cim_error_ts = time.time()
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.warning(f"Windows Firewall query timed out after {self.timeout_sec}s")
            if use_fallback and sys.platform == "win32":
                logger.info("Firewall query timed out, falling back to registry.")
                return self._collect_from_registry(t0, ps_error=f"Query timed out after {self.timeout_sec:.1f}s")
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-NetFirewallProfile",
                error=f"Firewall query timed out after {self.timeout_sec:.1f}s",
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                confidence_score=0.0,
                effective_state_verified=False,
            )
        except Exception as e:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.error(f"Error querying Windows Firewall: {e}", exc_info=True)
            if use_fallback and sys.platform == "win32":
                logger.info("Exception during Firewall query, falling back to registry.")
                return self._collect_from_registry(t0, ps_error=str(e))
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-NetFirewallProfile",
                error=f"Firewall error: {str(e)}",
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.COLLECTION_ERROR.value,
                confidence_score=0.0,
                effective_state_verified=False,
            )

    def _collect_from_registry(self, t0: float, ps_error: Optional[str] = None) -> FirewallStatus:
        """Fallback read-only telemetry collector via Windows Registry."""
        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc)

        if sys.platform != "win32":
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.UNKNOWN.value,
                source="platform_check",
                error="Windows Registry is only available on Win32.",
                duration_ms=duration_ms,
                collected_at=now_iso
            )

        try:
            import winreg

            profile_configs = [
                ("DomainProfile", "Domain"),
                ("StandardProfile", "Private"),
                ("PublicProfile", "Public"),
            ]

            profiles: List[FirewallProfileStatus] = []
            domain_en: Optional[bool] = None
            private_en: Optional[bool] = None
            public_en: Optional[bool] = None

            base_path = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"

            for reg_sub, prof_name in profile_configs:
                try:
                    k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{base_path}\{reg_sub}")
                    
                    # EnableFirewall
                    try:
                        en_raw = winreg.QueryValueEx(k, "EnableFirewall")[0]
                        en_bool = bool(en_raw == 1)
                    except OSError:
                        en_bool = None

                    # Inbound action
                    inbound_action = "Block"
                    try:
                        in_raw = winreg.QueryValueEx(k, "DefaultInboundAction")[0]
                        inbound_action = "Allow" if in_raw == 1 else "Block"
                    except OSError:
                        pass

                    # Outbound action
                    outbound_action = "Allow"
                    try:
                        out_raw = winreg.QueryValueEx(k, "DefaultOutboundAction")[0]
                        outbound_action = "Block" if out_raw == 1 else "Allow"
                    except OSError:
                        pass

                    prof_raw = {
                        "EnableFirewall": en_raw if 'en_raw' in locals() else None,
                        "DefaultInboundAction": in_raw if 'in_raw' in locals() else None,
                        "DefaultOutboundAction": out_raw if 'out_raw' in locals() else None,
                    }
                    prof = FirewallProfileStatus(
                        profile=prof_name,
                        enabled=en_bool,
                        default_inbound_action=inbound_action,
                        default_outbound_action=outbound_action,
                        evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                        raw_configuration=prof_raw,
                        effective_state_verified=False,
                    )
                    profiles.append(prof)

                    if prof_name == "Domain":
                        domain_en = en_bool
                    elif prof_name == "Private":
                        private_en = en_bool
                    elif prof_name == "Public":
                        public_en = en_bool

                except OSError as key_err:
                    logger.debug(f"Could not open firewall profile key {reg_sub}: {key_err}")
                    profiles.append(FirewallProfileStatus(
                        profile=prof_name,
                        enabled=None,
                        default_inbound_action="Block",
                        default_outbound_action="Allow",
                        evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                        raw_configuration=None,
                        effective_state_verified=False,
                    ))

            # Determine aggregate status for registry configuration
            all_disabled = (domain_en is False and private_en is False and public_en is False)
            any_disabled = (domain_en is False or private_en is False or public_en is False)
            all_configured_enabled = (domain_en is True and private_en is True and public_en is True)

            conflict_details = None
            if all_disabled:
                status_val = ProtectionTelemetryStatus.DISABLED.value
            elif any_disabled:
                status_val = ProtectionTelemetryStatus.PARTIAL.value
                conflict_details = "One or more firewall profiles configured disabled in local registry"
            elif all_configured_enabled:
                # All profiles configured enabled in local registry, but effective policy
                # cannot be verified without authoritative NetSecurity provider or Group Policy inspection
                status_val = ProtectionTelemetryStatus.UNKNOWN.value
                conflict_details = "Local registry configuration indicates enabled, but effective network filtering policy is unverified"
            else:
                status_val = ProtectionTelemetryStatus.UNKNOWN.value

            duration_ms = round((time.perf_counter() - t0) * 1000, 2)

            return FirewallStatus(
                available=True,
                status=status_val,
                profiles=profiles,
                domain_enabled=domain_en,
                private_enabled=private_en,
                public_enabled=public_en,
                source="windows_registry",
                error=None,
                duration_ms=duration_ms,
                collected_at=now_iso,
                evidence_level=TelemetryEvidenceLevel.CONFIGURATION_ONLY.value,
                confidence_score=0.4,
                effective_state_verified=False,
                raw_configuration={p.profile: p.raw_configuration for p in profiles},
                conflict_detected=bool(any_disabled),
                conflict_details=conflict_details,
            )
        except Exception as reg_err:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            err_details = f"PowerShell query failed: {ps_error}; Registry fallback failed: {reg_err}"
            logger.warning(f"Windows Firewall collection failed: {err_details}")
            return FirewallStatus(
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

    def _parse_json_result(self, data: Union[List[Dict[str, Any]], Dict[str, Any]], duration_ms: float, source: str) -> FirewallStatus:
        """Normalizes list or dict of firewall profiles."""
        now_utc = datetime.now(timezone.utc)
        now_iso = _format_iso_utc(now_utc)
        raw_list = data if isinstance(data, list) else [data]
        profiles: List[FirewallProfileStatus] = []

        domain_en: Optional[bool] = None
        private_en: Optional[bool] = None
        public_en: Optional[bool] = None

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

        def _action_str(val: Any, default_val: str) -> str:
            if val is None:
                return default_val
            if isinstance(val, int) and val in ACTION_MAP:
                return ACTION_MAP[val]
            s = str(val).strip().lower()
            return ACTION_MAP.get(s, default_val)

        ev_level = (
            TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value
            if source in ("Get-NetFirewallProfile", "mock", "authoritative")
            else TelemetryEvidenceLevel.CONFIGURATION_ONLY.value
        )
        conf_score = 1.0 if ev_level == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value else 0.4
        verified = (ev_level == TelemetryEvidenceLevel.AUTHORITATIVE_EFFECTIVE_STATE.value)

        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            raw_name = entry.get("Name")
            if isinstance(raw_name, int) and raw_name in PROFILE_NAME_MAP:
                name = PROFILE_NAME_MAP[raw_name]
            elif str(raw_name).strip().lower() in PROFILE_NAME_MAP:
                name = PROFILE_NAME_MAP[str(raw_name).strip().lower()]
            else:
                name = str(raw_name or "Unknown").capitalize()

            enabled = _to_bool(entry.get("Enabled"))
            inbound = _action_str(entry.get("DefaultInboundAction"), "Block")
            outbound = _action_str(entry.get("DefaultOutboundAction"), "Allow")

            prof = FirewallProfileStatus(
                profile=name,
                enabled=enabled,
                default_inbound_action=inbound,
                default_outbound_action=outbound,
                evidence_level=ev_level,
                raw_configuration=None,
                effective_state_verified=verified,
            )
            profiles.append(prof)

            lower_name = name.lower()
            if "domain" in lower_name:
                domain_en = enabled
            elif "private" in lower_name:
                private_en = enabled
            elif "public" in lower_name:
                public_en = enabled

        # Determine status
        all_active = (domain_en is True and private_en is True and public_en is True)
        all_disabled = (domain_en is False and private_en is False and public_en is False)
        any_active = (domain_en is True or private_en is True or public_en is True)

        if all_active:
            status_val = ProtectionTelemetryStatus.ENABLED.value
        elif all_disabled:
            status_val = ProtectionTelemetryStatus.DISABLED.value
        elif any_active:
            status_val = ProtectionTelemetryStatus.PARTIAL.value
        else:
            status_val = ProtectionTelemetryStatus.UNKNOWN.value

        return FirewallStatus(
            available=True,
            status=status_val,
            profiles=profiles,
            domain_enabled=domain_en,
            private_enabled=private_en,
            public_enabled=public_en,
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
