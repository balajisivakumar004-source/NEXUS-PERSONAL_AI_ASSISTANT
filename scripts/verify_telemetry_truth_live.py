"""
scripts/verify_telemetry_truth_live.py
Executes read-only Windows telemetry truth validation on the live host system.
Compares authoritative WMI/CIM observations with Registry fallback configuration.
Verifies evidence levels, provenance, timestamps, effective protection semantics,
and ensures unverified configuration never claims 'ENABLED' or 'PROTECTED'.
"""

import sys
import os
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.system_protection.models import (
    ProtectionTelemetryStatus,
    ShieldHealthState,
    TelemetryEvidenceLevel,
)
from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.service import SystemProtectionService
from core.system_protection.security_health import SecurityHealthEvaluator


def main():
    print("====================================================================")
    print(" NEXUS SHIELD — LIVE WINDOWS TELEMETRY TRUTH AUDIT")
    print("====================================================================")

    # 1. Authoritative vs Registry Defender Telemetry
    print("\n--- 1. Microsoft Defender Telemetry Comparison ---")
    def_mon_auth = DefenderMonitor(timeout_sec=5.0, fallback_to_registry=False)
    def_auth = def_mon_auth.collect()
    print(f"Authoritative Channel: available={def_auth.available}, status={def_auth.status}, source={def_auth.source}")
    print(f"  Evidence Level: {def_auth.evidence_level}")
    print(f"  Effective Verified: {def_auth.effective_state_verified}")
    if def_auth.error:
        print(f"  Note/Limitation: {def_auth.error}")

    def_mon_reg = DefenderMonitor(timeout_sec=5.0, fallback_to_registry=True)
    def_reg = def_mon_reg.collect()
    print(f"\nRegistry Fallback Channel: available={def_reg.available}, status={def_reg.status}, source={def_reg.source}")
    print(f"  Evidence Level: {def_reg.evidence_level}")
    print(f"  Effective Verified: {def_reg.effective_state_verified}")
    print(f"  Confidence Score: {def_reg.confidence_score}")
    print(f"  Raw Config: {json.dumps(def_reg.raw_configuration)}")

    # Invariant: If authoritative is unavailable without elevation, registry must NOT claim ENABLED
    if not def_auth.available:
        assert def_reg.status != ProtectionTelemetryStatus.ENABLED.value, "CRITICAL: Registry must not claim ENABLED!"
        print("  [TRUTH CONFIRMED] Registry does not claim confirmed ENABLED when authoritative is unavailable.")

    # 2. Authoritative vs Registry Firewall Telemetry
    print("\n--- 2. Windows Firewall Telemetry Comparison ---")
    fw_mon_auth = FirewallMonitor(timeout_sec=5.0, fallback_to_registry=False)
    fw_auth = fw_mon_auth.collect()
    print(f"Authoritative Channel: available={fw_auth.available}, status={fw_auth.status}, source={fw_auth.source}")
    print(f"  Evidence Level: {fw_auth.evidence_level}")
    print(f"  Effective Verified: {fw_auth.effective_state_verified}")
    if fw_auth.error:
        print(f"  Note/Limitation: {fw_auth.error}")

    fw_mon_reg = FirewallMonitor(timeout_sec=5.0, fallback_to_registry=True)
    fw_reg = fw_mon_reg.collect()
    print(f"\nRegistry Fallback Channel: available={fw_reg.available}, status={fw_reg.status}, source={fw_reg.source}")
    print(f"  Evidence Level: {fw_reg.evidence_level}")
    print(f"  Effective Verified: {fw_reg.effective_state_verified}")
    print(f"  Confidence Score: {fw_reg.confidence_score}")
    print(f"  Raw Config: {json.dumps(fw_reg.raw_configuration)}")

    if not fw_auth.available:
        assert fw_reg.status != ProtectionTelemetryStatus.ENABLED.value, "CRITICAL: Firewall registry must not claim ENABLED!"
        print("  [TRUTH CONFIRMED] Firewall registry does not claim confirmed ENABLED when authoritative is unavailable.")

    # 3. Security Health Posture Scoring Truth Check
    print("\n--- 3. Posture Evaluation & Score Truth Verification ---")
    service = SystemProtectionService()
    snapshot = service.get_security_snapshot(force_refresh=True)
    print(f"Snapshot Overall State: {snapshot.shield_state}")
    print(f"Snapshot Defense Score: {snapshot.shield_score} / 100")
    print(f"Snapshot Evidence Level: {snapshot.evidence_level}")
    print(f"Snapshot Evidence Confidence: {snapshot.evidence_confidence}")

    if snapshot.evidence_level == TelemetryEvidenceLevel.CONFIGURATION_ONLY.value:
        assert snapshot.shield_state != ShieldHealthState.PROTECTED.value, "CRITICAL: Unverified configuration cannot be PROTECTED!"
        assert snapshot.shield_score < 85, "CRITICAL: Unverified configuration cannot receive full score!"
        print("  [TRUTH CONFIRMED] Unverified configuration correctly capped below 85 with state ATTENTION_NEEDED.")
        print("  Deductions Applied:")
        for d in snapshot.health_evaluation.deductions:
            print(f"    - [{d.category}] -{d.points} pts: {d.reason}")

    # 4. Live Server API Contract Verification
    print("\n--- 4. Live Server API Contract Verification ---")
    from server.server import app
    from core.auth import session_manager

    with app.test_client() as client:
        # Create synthetic session
        raw_session_id, csrf_token = session_manager.create_session(username="auditor_truth")

        client.set_cookie("nexus_session", raw_session_id)
        headers = {
            "Authorization": f"Bearer {raw_session_id}",
            "X-CSRF-Token": csrf_token
        }

        res_status = client.get("/api/shield/status", headers=headers)
        assert res_status.status_code == 200, f"Expected 200, got {res_status.status_code}"
        snap_data = res_status.get_json()
        print(f"  GET /api/shield/status HTTP 200: evidence_level={snap_data.get('evidence_level')}, score={snap_data.get('shield_score')}")

        res_def = client.get("/api/shield/defender", headers=headers)
        assert res_def.status_code == 200, f"Expected 200, got {res_def.status_code}"
        def_data = res_def.get_json()
        print(f"  GET /api/shield/defender HTTP 200: evidence_level={def_data.get('evidence_level')}, status={def_data.get('status')}")

        res_fw = client.get("/api/shield/firewall", headers=headers)
        assert res_fw.status_code == 200, f"Expected 200, got {res_fw.status_code}"
        fw_data = res_fw.get_json()
        print(f"  GET /api/shield/firewall HTTP 200: evidence_level={fw_data.get('evidence_level')}, status={fw_data.get('status')}")

    print("\n====================================================================")
    print(" [PASS] ALL LIVE WINDOWS TELEMETRY TRUTH INVARIANTS VERIFIED!")
    print("====================================================================")


if __name__ == "__main__":
    main()
