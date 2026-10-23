"""
NEXUS Shield — Windows Firewall Monitor (Phase 1: Read-Only)
Collects read-only firewall profile states (Domain, Private, Public)
via safe PowerShell cmdlets (Get-NetFirewallProfile).
"""

from __future__ import annotations
import json
import logging
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Union

from .models import FirewallProfileStatus, FirewallStatus, ProtectionTelemetryStatus

logger = logging.getLogger("nexus.shield.firewall")

DEFAULT_FIREWALL_TIMEOUT_SEC = 15.0

FIREWALL_PS_COMMAND = (
    "Get-NetFirewallProfile | Select-Object -Property "
    "Name, Enabled, DefaultInboundAction, DefaultOutboundAction | ConvertTo-Json -Compress"
)


class FirewallMonitor:
    """Safe read-only Windows Firewall status collector."""

    def __init__(self, timeout_sec: float = DEFAULT_FIREWALL_TIMEOUT_SEC):
        self.timeout_sec = timeout_sec

    def collect(self, mock_output: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None) -> FirewallStatus:
        """
        Gathers Windows Firewall status across profiles.
        If mock_output is provided, parses it directly without invoking subprocess.
        """
        t0 = time.perf_counter()

        if sys.platform != "win32" and mock_output is None:
            return FirewallStatus(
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
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", FIREWALL_PS_COMMAND],
                capture_output=True,
                text=True,
                timeout=self.timeout_sec
            )
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)

            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"PowerShell exited with code {proc.returncode}"
                logger.warning(f"Windows Firewall query non-zero exit: {err_msg}")
                return FirewallStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                    source="Get-NetFirewallProfile",
                    error=f"Firewall query failed: {err_msg}",
                    duration_ms=duration_ms
                )

            stdout_text = proc.stdout.strip()
            if not stdout_text:
                return FirewallStatus(
                    available=False,
                    status=ProtectionTelemetryStatus.UNKNOWN.value,
                    source="Get-NetFirewallProfile",
                    error="Firewall cmdlet returned empty output.",
                    duration_ms=duration_ms
                )

            data = json.loads(stdout_text)
            return self._parse_json_result(data, duration_ms, source="Get-NetFirewallProfile")

        except subprocess.TimeoutExpired:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.warning(f"Windows Firewall query timed out after {self.timeout_sec}s")
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-NetFirewallProfile",
                error=f"Firewall query timed out after {self.timeout_sec:.1f}s",
                duration_ms=duration_ms
            )
        except Exception as e:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.error(f"Error querying Windows Firewall: {e}", exc_info=True)
            return FirewallStatus(
                available=False,
                status=ProtectionTelemetryStatus.COLLECTION_ERROR.value,
                source="Get-NetFirewallProfile",
                error=f"Firewall error: {str(e)}",
                duration_ms=duration_ms
            )

    def _parse_json_result(self, data: Union[List[Dict[str, Any]], Dict[str, Any]], duration_ms: float, source: str) -> FirewallStatus:
        """Normalizes list or dict of firewall profiles."""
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
            s = str(val).strip()
            if s == "0":
                return "Block" if default_val == "Block" else "Allow"
            if s == "1":
                return "Allow" if default_val == "Block" else "Block"
            return s

        for entry in raw_list:
            name = str(entry.get("Name") or "Unknown").capitalize()
            enabled = _to_bool(entry.get("Enabled"))
            inbound = _action_str(entry.get("DefaultInboundAction"), "Block")
            outbound = _action_str(entry.get("DefaultOutboundAction"), "Allow")

            prof = FirewallProfileStatus(
                profile=name,
                enabled=enabled,
                default_inbound_action=inbound,
                default_outbound_action=outbound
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
            duration_ms=duration_ms
        )
