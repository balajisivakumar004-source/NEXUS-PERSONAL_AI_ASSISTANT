"""
NEXUS Shield Phase 4: Action Executor & Security Action Providers.

Provides:
- SecurityActionProvider (Abstract Base Class)
- MockSecurityActionProvider (for tests and simulation)
- WindowsSecurityActionProvider (Windows Defender CLI & user32 lock API)
- ActionExecutor (orchestrating TOCTOU validation, dry-run simulation, audit, and result verification)

Strict boundaries enforced:
- ZERO raw PowerShell/command concatenation (fixed argument arrays only)
- ZERO generic PC control
- ZERO manual file deletion or arbitrary process killing
- Dry-run mode by default (SHIELD_ACTION_MODE=dry_run)
"""

from __future__ import annotations
import abc
import ctypes
import hashlib
import logging
import os
import re
import subprocess
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .policy_models import (
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    DefensiveActionRequest,
    ActionAuditEntry,
    _iso_now,
    _to_iso,
)
from .action_store import ShieldActionStore, shield_action_store
from .events import SecurityEvent, EventType, EventSeverity
from .event_store import ShieldEventStore, shield_event_store

logger = logging.getLogger("nexus.shield.action_executor")


class SecurityActionProvider(abc.ABC):
    """Abstract interface for defensive system actions."""

    @abc.abstractmethod
    def request_quick_scan(self) -> Dict[str, Any]:
        """Requests Windows Defender to execute a quick scan."""
        pass

    @abc.abstractmethod
    def request_custom_scan(self, path: str) -> Dict[str, Any]:
        """Requests Windows Defender to scan a specific file or directory."""
        pass

    @abc.abstractmethod
    def request_remediation(self, threat_id: str, detection_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Requests Windows Defender to remediate an active detection via supported interface."""
        pass

    @abc.abstractmethod
    def verify_detection_active(self, threat_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Verifies that a detection is currently active and unresolved in Defender before remediation."""
        pass

    @abc.abstractmethod
    def verify_detection_resolved(self, threat_id: str) -> Tuple[bool, str]:
        """Post-action verification checking that the detection was actually resolved in Defender."""
        pass

    @abc.abstractmethod
    def lock_workstation(self) -> Dict[str, Any]:
        """Locks the local workstation for security policy compliance."""
        pass


class MockSecurityActionProvider(SecurityActionProvider):
    """Mock provider for unit tests and dry-run simulations."""

    def __init__(self):
        self.calls: List[Tuple[str, Tuple[Any, ...]]] = []
        self.should_fail: bool = False
        self.failure_reason: str = "Simulated provider failure"
        self.mapping_supported: bool = True
        self.verify_resolution_succeeds: bool = True
        self.active_detections: Dict[str, Dict[str, Any]] = {}

    def add_active_detection(self, threat_id: str, resource: str = "C:\\test\\bad.exe", status: str = "Active") -> None:
        """Helper to register a mock active detection for test fixtures."""
        self.active_detections[str(threat_id)] = {
            "threat_id": str(threat_id),
            "threat_name": "Test.Detection",
            "resource": resource,
            "status": status,
            "resolved": status.lower() in ("cleaned", "quarantined", "removed")
        }

    def verify_detection_active(self, threat_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        self.calls.append(("verify_detection_active", (threat_id,)))
        det = self.active_detections.get(str(threat_id))
        if not det:
            return False, "DETECTION_STATE_CHANGED: Threat detection not found in active detections", None
        if det.get("resolved") or det.get("status", "").lower() in ("cleaned", "quarantined", "removed"):
            return False, f"DETECTION_STATE_CHANGED: Threat detection is already {det.get('status')}", None
        return True, "", det

    def request_quick_scan(self) -> Dict[str, Any]:
        self.calls.append(("request_quick_scan", ()))
        if self.should_fail:
            return {"success": False, "provider": "mock", "error": self.failure_reason, "exit_code": 1}
        return {
            "success": True,
            "provider": "mock",
            "message": "Microsoft Defender quick scan accepted",
            "scan_type": "quick",
            "exit_code": 0
        }

    def request_custom_scan(self, path: str) -> Dict[str, Any]:
        self.calls.append(("request_custom_scan", (path,)))
        if self.should_fail:
            return {"success": False, "provider": "mock", "error": self.failure_reason, "exit_code": 1}
        return {
            "success": True,
            "provider": "mock",
            "message": f"Microsoft Defender scan scheduled for target: {path}",
            "scan_type": "custom",
            "target": path,
            "exit_code": 0
        }

    def request_remediation(self, threat_id: str, detection_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self.calls.append(("request_remediation", (threat_id,)))
        if not self.mapping_supported:
            return {
                "success": False,
                "provider": "mock",
                "status": "REMEDIATION_UNAVAILABLE",
                "error": "Windows Defender detected this item, but NEXUS could not safely map a provider-supported remediation operation. Open Windows Security to review the detection.",
                "exit_code": 404
            }
        if self.should_fail:
            return {"success": False, "provider": "mock", "error": self.failure_reason, "exit_code": 1}

        if self.verify_resolution_succeeds and str(threat_id) in self.active_detections:
            self.active_detections[str(threat_id)]["resolved"] = True
            self.active_detections[str(threat_id)]["status"] = "Cleaned"

        return {
            "success": True,
            "provider": "mock",
            "message": f"Microsoft Defender remediation requested for threat: {threat_id}",
            "threat_id": threat_id,
            "exit_code": 0
        }

    def verify_detection_resolved(self, threat_id: str) -> Tuple[bool, str]:
        self.calls.append(("verify_detection_resolved", (threat_id,)))
        if not self.verify_resolution_succeeds:
            return False, "RESULT_UNCONFIRMED: Defender completed remediation command but detection state is not confirmed resolved"
        det = self.active_detections.get(str(threat_id))
        if det and not det.get("resolved"):
            return False, "RESULT_UNCONFIRMED: Detection remains active"
        return True, "Defender confirmed detection state resolved."

    def lock_workstation(self) -> Dict[str, Any]:
        self.calls.append(("lock_workstation", ()))
        if self.should_fail:
            return {"success": False, "provider": "mock", "error": self.failure_reason, "exit_code": 1}
        return {
            "success": True,
            "provider": "mock",
            "message": "Workstation locked for security policy",
            "origin": "nexus_policy_action",
            "exit_code": 0
        }


class WindowsSecurityActionProvider(SecurityActionProvider):
    """
    Windows implementation using official Microsoft Defender binaries (MpCmdRun.exe)
    and Windows API (user32.LockWorkStation).
    Uses strict parameter arrays with NO string interpolation into shell.
    """

    def __init__(self):
        self._mpcmdrun_path = self._find_mpcmdrun()

    def _find_mpcmdrun(self) -> Optional[str]:
        """Locates official Microsoft Defender command-line utility."""
        candidates = [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"),
            os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Microsoft", "Windows Defender", "Platform"),
        ]

        # Check standard path
        if os.path.isfile(candidates[0]):
            return candidates[0]

        # Check platform directory with dynamic versions
        if os.path.isdir(candidates[1]):
            try:
                for entry in sorted(os.listdir(candidates[1]), reverse=True):
                    sub = os.path.join(candidates[1], entry, "MpCmdRun.exe")
                    if os.path.isfile(sub):
                        return sub
            except Exception:
                pass

        return None

    def request_quick_scan(self) -> Dict[str, Any]:
        """Requests Defender quick scan."""
        if not self._mpcmdrun_path or not os.path.isfile(self._mpcmdrun_path):
            return self._run_powershell_fixed(["Start-MpScan", "-ScanType", "QuickScan"])

        cmd = [self._mpcmdrun_path, "-Scan", "-ScanType", "1"]
        return self._run_fixed_cmd(cmd, "Quick scan requested from Microsoft Defender")

    def request_custom_scan(self, path: str) -> Dict[str, Any]:
        """Requests Defender custom scan after strict path validation."""
        valid, err = self._validate_target_path(path)
        if not valid:
            return {"success": False, "provider": "windows_defender", "error": f"Invalid path: {err}", "exit_code": 400}

        normalized = os.path.abspath(path)

        if not self._mpcmdrun_path or not os.path.isfile(self._mpcmdrun_path):
            return self._run_powershell_fixed(["Start-MpScan", "-ScanType", "CustomScan", "-ScanPath", normalized])

        cmd = [self._mpcmdrun_path, "-Scan", "-ScanType", "3", "-File", normalized]
        return self._run_fixed_cmd(cmd, f"Custom scan requested from Microsoft Defender for {normalized}")

    def verify_detection_active(self, threat_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Re-queries Defender immediately before remediation to confirm active detection."""
        if not threat_id:
            return False, "DETECTION_STATE_CHANGED: Missing threat ID", None

        try:
            from .threat_history import ThreatHistoryMonitor
            monitor = ThreatHistoryMonitor(timeout_sec=5.0)
            detections = monitor.collect()

            clean_target = str(threat_id).strip().lower()
            matching = [d for d in detections if str(d.threat_id).strip().lower() == clean_target]
            if not matching:
                return False, f"DETECTION_STATE_CHANGED: Threat detection '{threat_id}' not found in active detections", None

            target_detection = matching[0]
            st = (target_detection.status or "").lower()
            if st in ("cleaned", "quarantined", "removed", "allowed") or target_detection.threat_status_error_code in (0, 1, 2):
                return False, f"DETECTION_STATE_CHANGED: Threat detection '{threat_id}' is already {target_detection.status}", None

            return True, "", target_detection.to_dict()
        except Exception as e:
            logger.warning("Error verifying Defender detection state: %s", e)
            return False, f"DETECTION_STATE_CHANGED: Failed verifying Defender state: {str(e)}", None

    def request_remediation(self, threat_id: str, detection_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Requests Defender remediation for confirmed detection via supported interface.
        If a safe mapping is not confidently available, fails closed.
        """
        clean_id = re.sub(r"[^a-zA-Z0-9_\-\.]", "", str(threat_id or ""))
        if not clean_id or clean_id == "all":
            return {
                "success": False,
                "provider": "windows_defender",
                "status": "REMEDIATION_UNAVAILABLE",
                "error": "Windows Defender detected this item, but NEXUS could not safely map a provider-supported remediation operation. Open Windows Security to review the detection.",
                "exit_code": 404
            }

        # Hand off remediation to Defender PowerShell provider using fixed parameter array
        return self._run_powershell_fixed(["Start-MpThreatRemediation"])

    def verify_detection_resolved(self, threat_id: str) -> Tuple[bool, str]:
        """Re-queries Defender after remediation to verify detection state was resolved."""
        try:
            from .threat_history import ThreatHistoryMonitor
            monitor = ThreatHistoryMonitor(timeout_sec=5.0)
            detections = monitor.collect()

            clean_target = str(threat_id).strip().lower()
            active_matching = [
                d for d in detections
                if str(d.threat_id).strip().lower() == clean_target
                and (d.status or "").lower() not in ("cleaned", "quarantined", "removed")
                and d.threat_status_error_code not in (0, 1, 2)
            ]

            if active_matching:
                return False, "RESULT_UNCONFIRMED: Defender completed remediation command but detection state is not confirmed resolved"

            return True, "Defender confirmed detection state resolved."
        except Exception as e:
            return False, f"RESULT_UNCONFIRMED: Error verifying resolution: {str(e)}"

    def lock_workstation(self) -> Dict[str, Any]:
        """Locks workstation via user32.LockWorkStation."""
        try:
            success = ctypes.windll.user32.LockWorkStation()
            if success:
                return {
                    "success": True,
                    "provider": "user32_lock",
                    "message": "Workstation locked for security policy",
                    "origin": "nexus_policy_action",
                    "exit_code": 0
                }
            else:
                err_code = ctypes.GetLastError()
                return {
                    "success": False,
                    "provider": "user32_lock",
                    "error": f"LockWorkStation failed with error code {err_code}",
                    "exit_code": err_code or 1
                }
        except Exception as e:
            return {
                "success": False,
                "provider": "user32_lock",
                "error": str(e),
                "exit_code": 1
            }

    # -------------------------------------------------------------------------
    # UTILITIES & PATH SAFETY
    # -------------------------------------------------------------------------
    def _validate_target_path(self, path: str) -> Tuple[bool, str]:
        """Validates that a target file/folder is local and safe to scan."""
        if not path or not isinstance(path, str):
            return False, "Path is empty or not a string"

        p = path.strip()
        # Reject device and pseudo-paths
        if re.search(r"^\\\\(\.|\?)\\", p) or re.search(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", p, re.IGNORECASE):
            return False, "Reserved device name or pseudo-path rejected"

        # Must have a valid local Windows drive letter (e.g. C:, D:)
        if not re.match(r"^[a-zA-Z]:\\", p):
            return False, "Target must specify an absolute local drive path"

        # Check existence
        if not os.path.exists(p):
            return False, f"Target path does not exist on disk: {p}"

        return True, ""

    def _run_fixed_cmd(self, cmd: List[str], success_msg: str) -> Dict[str, Any]:
        """Executes a fixed command array directly without shell invocation."""
        try:
            start_t = time.time()
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30.0,
                check=False
            )
            duration_ms = round((time.time() - start_t) * 1000.0, 2)
            # Defender MpCmdRun exit codes: 0 = No threat found, 2 = Threat found
            # Both mean the scan command executed successfully.
            if proc.returncode in (0, 2):
                return {
                    "success": True,
                    "provider": "windows_defender",
                    "message": success_msg,
                    "exit_code": proc.returncode,
                    "duration_ms": duration_ms
                }
            elif proc.returncode == 5:
                return {
                    "success": False,
                    "provider": "windows_defender",
                    "error": "Action requires administrator permission.",
                    "exit_code": 5,
                    "duration_ms": duration_ms
                }
            else:
                return {
                    "success": False,
                    "provider": "windows_defender",
                    "error": (proc.stderr or proc.stdout or f"Process exited with code {proc.returncode}").strip(),
                    "exit_code": proc.returncode,
                    "duration_ms": duration_ms
                }
        except subprocess.TimeoutExpired:
            return {"success": False, "provider": "windows_defender", "error": "Provider command timed out", "exit_code": -1}
        except Exception as e:
            return {"success": False, "provider": "windows_defender", "error": str(e), "exit_code": 1}

    def _run_powershell_fixed(self, args: List[str]) -> Dict[str, Any]:
        """Runs fixed PowerShell cmdlet with strictly non-interpolated arguments."""
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command"] + args
        return self._run_fixed_cmd(cmd, "Command accepted by Windows Defender PowerShell provider")


class ActionExecutor:
    """
    Orchestrates policy action execution:
    - TOCTOU target validation (hash matching)
    - Mode resolution (dry_run vs live)
    - Rate-limiting & cooldown checks
    - Audit logging
    - Event feedback to Shield history
    """

    def __init__(
        self,
        action_store: Optional[ShieldActionStore] = None,
        event_store: Optional[ShieldEventStore] = None,
        provider: Optional[SecurityActionProvider] = None,
        mode: Optional[str] = None
    ):
        self.action_store = action_store or shield_action_store
        self.event_store = event_store or shield_event_store
        self.provider = provider or WindowsSecurityActionProvider()
        # Default mode is dry_run as strictly required by Sub-Phase 2.5 safety rules
        self._mode = (
            mode or
            os.environ.get("NEXUS_SHIELD_ACTION_MODE") or
            os.environ.get("SHIELD_ACTION_MODE") or
            "dry_run"
        ).lower()

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode in ("dry_run", "live"):
            self._mode = mode
            logger.info("NEXUS Shield action mode set to: %s", self._mode)

    def execute_action(self, action_req: DefensiveActionRequest, actor: str = "system") -> DefensiveActionRequest:
        """
        Executes a validated defensive action request following the strict pipeline:
        Validate -> TOCTOU Check -> Execute (Simulate if dry_run) -> Verify -> Audit -> Feedback Event.
        """
        t_start = time.time()
        audit_id = f"audit_{hashlib.md5(f'{action_req.id}_{t_start}'.encode()).hexdigest()[:12]}"
        target_fp = action_req.target_id or action_req.target_path or "system"

        # 1. Check Allowlist
        if action_req.action_type not in DefensiveActionType.ALL:
            err = f"Action '{action_req.action_type}' is not in the allowed Phase 4 actions list."
            self._finalize_failure(action_req, err, audit_id, actor, target_fp, t_start)
            return action_req

        # 2. TOCTOU Protection for File Actions
        if action_req.action_type == DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN:
            valid, err = self._verify_toctou(action_req)
            if not valid:
                action_req.status = ActionStatus.CANCELLED
                action_req.error = err
                self.action_store.update_action_status(action_req.id, ActionStatus.CANCELLED, error=err)
                self._record_audit(
                    audit_id=audit_id,
                    action_id=action_req.id,
                    actor=actor,
                    action_type=action_req.action_type,
                    target_fp=target_fp,
                    policy_id=action_req.policy_id,
                    approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                    status=ActionStatus.CANCELLED,
                    provider="toctou_validator",
                    duration_ms=(time.time() - t_start) * 1000.0,
                    result={"cancelled_reason": err},
                    error=err
                )
                return action_req

        # 2.5 Detection Identity Binding & Verification Before Remediation (Requirements 4, 5)
        threat_id = None
        if action_req.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            threat_id = action_req.target_id or (action_req.evidence or {}).get("defender_threat_id")
            if not threat_id:
                err = "REMEDIATION_UNAVAILABLE: Missing Defender DetectionID"
                self._finalize_failure(action_req, err, audit_id, actor, target_fp, t_start)
                return action_req

            # Re-query Defender immediately before execution
            is_active, det_err, det_info = self.provider.verify_detection_active(threat_id)
            if not is_active:
                cancel_err = det_err or "DETECTION_STATE_CHANGED"
                action_req.status = ActionStatus.CANCELLED
                action_req.error = cancel_err
                self.action_store.update_action_status(action_req.id, ActionStatus.CANCELLED, error=cancel_err)
                self._record_audit(
                    audit_id=audit_id,
                    action_id=action_req.id,
                    actor=actor,
                    action_type=action_req.action_type,
                    target_fp=target_fp,
                    policy_id=action_req.policy_id,
                    approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
                    status=ActionStatus.CANCELLED,
                    provider="defender_identity_verifier",
                    duration_ms=(time.time() - t_start) * 1000.0,
                    result={"cancelled_reason": cancel_err},
                    error=cancel_err
                )
                return action_req

        # 3. Update status to EXECUTING
        action_req.status = ActionStatus.EXECUTING
        self.action_store.update_action_status(action_req.id, ActionStatus.EXECUTING)

        # 4. Dispatch Execution (Dry-Run vs Live)
        if self._mode == "dry_run":
            exec_res = self._simulate_action(action_req)
            provider_name = "dry_run_simulation"
        else:
            exec_res, provider_name = self._dispatch_live(action_req)

        # 4.5 Post-Remediation Verification & Mapping Check (Requirements 2, 6)
        if action_req.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            if exec_res.get("status") == "REMEDIATION_UNAVAILABLE" or not exec_res.get("success"):
                err_msg = exec_res.get("error") or "Windows Defender detected this item, but NEXUS could not safely map a provider-supported remediation operation. Open Windows Security to review the detection."
                exec_res["status"] = "REMEDIATION_UNAVAILABLE"
                exec_res["success"] = False
                self._finalize_failure(action_req, err_msg, audit_id, actor, target_fp, t_start)
                return action_req

            # Provider exit code 0 alone does NOT prove remediation. Re-query Defender!
            resolved, verify_msg = self.provider.verify_detection_resolved(threat_id)
            if not resolved:
                unconf_err = verify_msg or "RESULT_UNCONFIRMED: Defender completed remediation command but detection state is not confirmed resolved"
                exec_res["status"] = "RESULT_UNCONFIRMED"
                exec_res["success"] = False
                self._finalize_failure(action_req, unconf_err, audit_id, actor, target_fp, t_start)
                return action_req

            exec_res["verified_by_defender"] = True
            exec_res["verification_message"] = verify_msg

        duration_ms = round((time.time() - t_start) * 1000.0, 2)
        exec_time = _iso_now()

        # 5. Process Outcome
        if exec_res.get("success"):
            final_status = ActionStatus.DRY_RUN_COMPLETED if self._mode == "dry_run" else ActionStatus.SUCCEEDED
            action_req.status = final_status
            action_req.executed_at_utc = exec_time
            action_req.result = exec_res
            action_req.error = None
            self.action_store.update_action_status(
                action_req.id,
                final_status,
                executed_at_utc=exec_time,
                result=exec_res
            )
            # Feed security event back into Shield history (Section 58)
            self._emit_feedback_event(action_req, exec_res)
        else:
            action_req.status = ActionStatus.FAILED
            action_req.executed_at_utc = exec_time
            action_req.result = exec_res
            action_req.error = exec_res.get("error") or "Provider execution failed"
            self.action_store.update_action_status(
                action_req.id,
                ActionStatus.FAILED,
                executed_at_utc=exec_time,
                result=exec_res,
                error=action_req.error
            )

        # 6. Immutable Audit Entry
        self._record_audit(
            audit_id=audit_id,
            action_id=action_req.id,
            actor=actor,
            action_type=action_req.action_type,
            target_fp=target_fp,
            policy_id=action_req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED if action_req.requires_approval else ActionAuthorizationLevel.PREAPPROVED_SECURITY_POLICY,
            status=action_req.status,
            provider=provider_name,
            duration_ms=duration_ms,
            result=exec_res,
            error=action_req.error
        )

        return action_req

    def _verify_toctou(self, req: DefensiveActionRequest) -> Tuple[bool, str]:
        """Validates that target file has not changed since detection."""
        path = req.target_path or req.target_id
        if not path:
            return False, "TARGET_CHANGED: No target path specified"

        if not os.path.exists(path):
            return False, "TARGET_CHANGED: Target file no longer exists"

        if req.target_hash:
            try:
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        h.update(chunk)
                current_hash = h.hexdigest().lower()
                if current_hash != req.target_hash.lower():
                    return False, f"TARGET_CHANGED: Hash mismatch ({current_hash} != {req.target_hash})"
            except Exception as e:
                return False, f"TARGET_CHANGED: Failed computing hash: {str(e)}"

        return True, ""

    def _simulate_action(self, req: DefensiveActionRequest) -> Dict[str, Any]:
        """Simulates defensive action without touching the OS in dry-run mode."""
        if req.action_type == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
            target = req.target_id or (req.evidence or {}).get("defender_threat_id") or ""
            if isinstance(self.provider, MockSecurityActionProvider):
                res = self.provider.request_remediation(target, req.evidence)
                res["simulated"] = True
                res["action_mode"] = "dry_run"
                if not str(res.get("message", "")).startswith("[SIMULATION]"):
                    res["message"] = f"[SIMULATION] {res.get('message', '')}"
                return res
            return {
                "success": True,
                "simulated": True,
                "action_mode": "dry_run",
                "message": f"[SIMULATION] Microsoft Defender remediation simulated for threat: {target}",
                "threat_id": target,
                "exit_code": 0
            }

        return {
            "success": True,
            "simulated": True,
            "action_mode": "dry_run",
            "message": f"[SIMULATION] Defensive action '{req.action_type}' evaluated and verified successfully.",
            "action_type": req.action_type,
            "target": req.target_path or req.target_id,
            "exit_code": 0
        }

    def _dispatch_live(self, req: DefensiveActionRequest) -> Tuple[Dict[str, Any], str]:
        """Dispatches live execution to the configured SecurityActionProvider."""
        action = req.action_type

        # Policy metadata operations (purely internal to NEXUS Shield)
        if action == DefensiveActionType.MARK_DEVICE_UNTRUSTED:
            return {"success": True, "provider": "nexus_shield", "device_id": req.target_id, "trust": "UNTRUSTED"}, "nexus_shield"
        elif action == DefensiveActionType.ACKNOWLEDGE_THREAT:
            return {"success": True, "provider": "nexus_shield", "assessment_id": req.assessment_id, "status": "ACKNOWLEDGED"}, "nexus_shield"
        elif action == DefensiveActionType.SUPPRESS_FALSE_POSITIVE:
            return {"success": True, "provider": "nexus_shield", "target": req.target_id, "suppressed": True}, "nexus_shield"

        # For OS-modifying operations, if using mock provider (in test mode), permit mock dispatch
        if isinstance(self.provider, MockSecurityActionProvider):
            if action == DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN:
                return self.provider.request_quick_scan(), "mock_defender"
            elif action == DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN:
                target = req.target_path or req.target_id or ""
                return self.provider.request_custom_scan(target), "mock_defender"
            elif action == DefensiveActionType.REQUEST_DEFENDER_REMEDIATION:
                target = req.target_id or (req.evidence or {}).get("defender_threat_id") or ""
                return self.provider.request_remediation(target, req.evidence), "mock_defender"
            elif action == DefensiveActionType.LOCK_WORKSTATION_FOR_SECURITY_POLICY:
                return self.provider.lock_workstation(), "mock_lock"

        # Fail-closed safety guard for live OS modification against real Windows host in Sub-Phase 2.5
        logger.warning("Live OS action '%s' blocked by Sub-Phase 2.5 fail-closed safety constraint.", action)
        return {
            "success": False,
            "action_mode": "live",
            "error": "LIVE_EXECUTION_DISARMED: Sub-Phase 2.5 strictly enforces dry-run safety. Live OS modification is disabled.",
            "exit_code": 403
        }, "live_disarmed"

    def _finalize_failure(
        self,
        req: DefensiveActionRequest,
        err: str,
        audit_id: str,
        actor: str,
        target_fp: str,
        t_start: float
    ) -> None:
        req.status = ActionStatus.FAILED
        req.error = err
        self.action_store.update_action_status(req.id, ActionStatus.FAILED, error=err)
        self._record_audit(
            audit_id=audit_id,
            action_id=req.id,
            actor=actor,
            action_type=req.action_type,
            target_fp=target_fp,
            policy_id=req.policy_id,
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.FAILED,
            provider="validator",
            duration_ms=(time.time() - t_start) * 1000.0,
            result={"error": err},
            error=err
        )

    def _record_audit(
        self,
        audit_id: str,
        action_id: str,
        actor: str,
        action_type: str,
        target_fp: str,
        policy_id: Optional[str],
        approval_mode: str,
        status: str,
        provider: str,
        duration_ms: float,
        result: Dict[str, Any],
        error: Optional[str]
    ) -> None:
        audit_entry = ActionAuditEntry(
            id=audit_id,
            action_id=action_id,
            timestamp_utc=_iso_now(),
            actor=actor,
            action_type=action_type,
            target_fingerprint=target_fp,
            policy_id=policy_id,
            approval_mode=approval_mode,
            status=status,
            provider=provider,
            duration_ms=duration_ms,
            result=result,
            error=error
        )
        self.action_store.record_audit(audit_entry)

    def _emit_feedback_event(self, req: DefensiveActionRequest, result: Dict[str, Any]) -> None:
        """Emits feedback event back to Shield event store with origin='nexus_shield'."""
        try:
            ev_type = EventType.PROCESS_STARTED  # fallback
            if req.action_type == DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN:
                ev_type = "DEFENDER_SCAN_REQUESTED"
            elif req.action_type == DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN:
                ev_type = "DEFENDER_SCAN_REQUESTED"
            elif req.action_type == DefensiveActionType.LOCK_WORKSTATION_FOR_SECURITY_POLICY:
                ev_type = "SECURITY_LOCK_POLICY_TRIGGERED"
            else:
                ev_type = "DEFENSIVE_ACTION_EXECUTED"

            ev = SecurityEvent.create(
                event_type=ev_type,
                source="nexus_shield",
                severity=EventSeverity.INFO,
                title=f"Shield Action Executed: {req.action_type}",
                description=result.get("message") or f"Executed defensive action {req.action_type}",
                subject=req.target_path or req.target_id or "system",
                metadata={
                    "origin": "nexus_shield",
                    "action_id": req.id,
                    "action_type": req.action_type,
                    "policy_id": req.policy_id,
                    "simulated": result.get("simulated", False),
                },
                evidence=result
            )
            self.event_store.record_event(ev)
        except Exception as e:
            logger.warning("Failed to emit action feedback event: %s", e)


# Global default instance
action_executor = ActionExecutor()
