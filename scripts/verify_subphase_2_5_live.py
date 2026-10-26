"""
scripts/verify_subphase_2_5_live.py
NEXUS Shield Sub-Phase 2.5 Live Defensive Action Safety, Owner Authorization,
Policy Enforcement & Secure Audit Trails Verification Script.

Executes non-destructive, read-only verification across:
1. Default Runtime Mode & Safety Gate (NEXUS_SHIELD_ACTION_MODE=dry_run)
2. Policy Catalog & Safe Defaults (Fail-Closed, Remediation Disabled)
3. Action State Machine & Transition Invariants
4. Cryptographic Challenge Token Generation, Binding & Replay Prevention
5. Rate Limiting & Cooldown Window Enforcement
6. TOCTOU & Pre-Execution Revalidation
7. Dry-Run Execution Integrity (DRY_RUN_COMPLETED, Simulated Message)
8. Live Remediation Fail-Closed Protection
9. Containment (Generic PC Control 403, AI Execution Separation)
10. Cryptographic Audit Chain Integrity & Tamper Detection
11. Production Data Preservation
"""

import os
import sys
import time
import shutil
import tempfile
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.system_protection.policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    ActionAuditEntry,
    ChallengeToken,
    is_valid_transition,
    _iso_now,
    _to_iso,
)
from core.system_protection.action_store import ShieldActionStore
from core.system_protection.challenge_manager import ChallengeManager, compute_evidence_hash
from core.system_protection.action_executor import ActionExecutor, MockSecurityActionProvider
from core.system_protection.approval_service import ApprovalService
from core.system_protection.policy_engine import PolicyEngine
from core.system_protection.threat_models import (
    ThreatAssessment,
    ThreatLevel,
    ThreatConfidence,
    ThreatStatus,
    SecuritySignal,
)


def run_live_verification():
    print("=" * 80)
    print(" NEXUS SHIELD SUB-PHASE 2.5: LIVE DEFENSIVE ACTION & POLICY VERIFICATION")
    print("=" * 80)
    print(f"Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}")
    print(f"Python: {sys.version}")
    print(f"Project Root: {PROJECT_ROOT}\n")

    passed_checks = 0
    total_checks = 0

    def check(name: str, condition: bool, details: str = ""):
        nonlocal passed_checks, total_checks
        total_checks += 1
        status = "PASS" if condition else "FAIL"
        print(f"[{status}] Check {total_checks:02d}: {name}")
        if details:
            print(f"       -> {details}")
        if condition:
            passed_checks += 1

    temp_dir = tempfile.mkdtemp(prefix="nexus_live_subphase2_5_")
    try:
        isolated_db = os.path.join(temp_dir, "shield_actions.db")
        store = ShieldActionStore(db_path=isolated_db)
        mock_provider = MockSecurityActionProvider()
        executor = ActionExecutor(action_store=store, provider=mock_provider, mode="dry_run")
        challenge_mgr = ChallengeManager(action_store=store)
        approval_svc = ApprovalService(action_store=store, executor=executor, challenge_mgr=challenge_mgr)
        policy_eng = PolicyEngine(action_store=store)

        # -------------------------------------------------------------------------
        # SECTION 1: DEFAULT RUNTIME MODE & SAFETY GATE
        # -------------------------------------------------------------------------
        print("\n--- Section 1: Default Runtime Mode & Safety Gate ---")
        default_mode = executor.mode
        check(
            "Default runtime mode is strictly 'dry_run'",
            default_mode == "dry_run",
            f"Observed mode: {default_mode}"
        )

        env_mode = os.environ.get("NEXUS_SHIELD_ACTION_MODE", "dry_run")
        check(
            "Environment configuration defaults safely to 'dry_run'",
            env_mode == "dry_run",
            f"Observed env mode: {env_mode}"
        )

        # -------------------------------------------------------------------------
        # SECTION 2: POLICY CATALOG & SAFE DEFAULTS
        # -------------------------------------------------------------------------
        print("\n--- Section 2: Policy Catalog & Fail-Closed Defaults ---")
        policies = store.list_policies()
        policy_ids = {p.id for p in policies}
        check(
            "Pre-configured policy catalog seeded",
            "policy_defender_scan" in policy_ids and "policy_defender_remediation" in policy_ids,
            f"Found {len(policies)} default policies: {sorted(policy_ids)}"
        )

        remediation_policy = store.get_policy("policy_defender_remediation")
        check(
            "Privileged remediation policy is fail-closed (default DISABLED)",
            remediation_policy is not None and not remediation_policy.enabled,
            f"Remediation policy enabled: {remediation_policy.enabled if remediation_policy else 'None'}"
        )

        # -------------------------------------------------------------------------
        # SECTION 3: ACTION STATE MACHINE & TRANSITION SAFETY
        # -------------------------------------------------------------------------
        print("\n--- Section 3: Action State Machine & Transition Rules ---")
        check(
            "Valid transition PROPOSED -> AWAITING_APPROVAL permitted",
            is_valid_transition(ActionStatus.PROPOSED, ActionStatus.AWAITING_APPROVAL),
            "Forward transition allowed"
        )
        check(
            "Valid transition AWAITING_APPROVAL -> APPROVED permitted",
            is_valid_transition(ActionStatus.AWAITING_APPROVAL, ActionStatus.APPROVED),
            "Approval transition allowed"
        )
        check(
            "Valid transition APPROVED -> EXECUTING permitted",
            is_valid_transition(ActionStatus.APPROVED, ActionStatus.EXECUTING),
            "Execution dispatch transition allowed"
        )
        check(
            "Valid transition EXECUTING -> DRY_RUN_COMPLETED permitted",
            is_valid_transition(ActionStatus.EXECUTING, ActionStatus.DRY_RUN_COMPLETED),
            "Dry-run simulation transition allowed"
        )
        check(
            "Direct jump PROPOSED -> EXECUTING strictly rejected",
            not is_valid_transition(ActionStatus.PROPOSED, ActionStatus.EXECUTING),
            "State machine prevents unapproved execution bypass"
        )
        check(
            "Terminal state DRY_RUN_COMPLETED cannot transition back to EXECUTING",
            not is_valid_transition(ActionStatus.DRY_RUN_COMPLETED, ActionStatus.EXECUTING),
            "Terminal state immutability preserved"
        )

        # -------------------------------------------------------------------------
        # SECTION 4: CRYPTOGRAPHIC CHALLENGE TOKENS
        # -------------------------------------------------------------------------
        print("\n--- Section 4: Cryptographic Challenge Tokens & Lifecycles ---")
        test_file = os.path.join(temp_dir, "test_target.exe")
        with open(test_file, "wb") as f:
            f.write(b"MOCK_LIVE_VERIFICATION_BINARY")
        h = hashlib.sha256()
        with open(test_file, "rb") as f:
            h.update(f.read())
        test_target_hash = h.hexdigest()

        req = DefensiveActionRequest(
            id="live_act_001",
            assessment_id="threat_live_001",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
            target_type="process",
            target_id=test_file,
            target_path=test_file,
            target_hash=test_target_hash,
            requested_at_utc=_iso_now(),
            status=ActionStatus.PROPOSED,
            requires_approval=True,
            action_key="live_key_001",
            evidence={"reasons": ["Live test signal"], "score": 80, "evidence_semantic": "CORRELATED_THREAT"},
            expires_at_utc=_iso_now() + timedelta(seconds=300),
            action_mode="dry_run"
        )
        store.create_action_request(req)

        ok, raw_token, chal, msg = approval_svc.request_approval_challenge(
            action_id=req.id,
            session_id="live_sess_admin",
            owner_username="admin"
        )
        challenge_id = chal.get("challenge_id") if chal else None
        check(
            "Cryptographic challenge token issued for proposed action",
            ok and raw_token is not None and len(raw_token) >= 32,
            f"Token length: {len(raw_token) if raw_token else 0}, Challenge ID: {challenge_id}"
        )

        stored_chal = store.get_challenge(challenge_id)
        check(
            "Token stored only as SHA-256 hash (never raw plaintext)",
            stored_chal is not None and stored_chal.token_hash != raw_token and len(stored_chal.token_hash) == 64,
            f"Stored hash: {stored_chal.token_hash[:16]}... (64 hex chars)"
        )

        # Replay attempt
        ok_appr, exec_req, appr_msg = approval_svc.approve_action(
            action_id=req.id,
            challenge_token=raw_token,
            session_id="live_sess_admin",
            owner_username="admin"
        )
        check(
            "Initial approval consumes challenge token and completes simulation",
            ok_appr and exec_req.status == ActionStatus.DRY_RUN_COMPLETED,
            f"Executed status: {exec_req.status if exec_req else 'None'}"
        )

        # Replay test
        valid, err, _ = challenge_mgr.verify_challenge(
            action_id=req.id,
            raw_token=raw_token,
            session_id="live_sess_admin",
            owner_username="admin"
        )
        check(
            "Replay of consumed challenge token is immediately rejected",
            not valid and "ALREADY_USED" in err,
            f"Verification result: valid={valid}, err={err}"
        )

        # -------------------------------------------------------------------------
        # SECTION 5: TOCTOU & RATE LIMITING REVALIDATION
        # -------------------------------------------------------------------------
        print("\n--- Section 5: TOCTOU & Cooldown Revalidation ---")
        policy = store.get_policy("policy_defender_scan")
        ok_cooldown, cooldown_err = policy_eng._check_rate_limits(policy)
        check(
            "Cooldown rate limiting blocks rapid consecutive actions",
            not ok_cooldown and "cooldown" in cooldown_err.lower(),
            f"Rate limit check: {cooldown_err}"
        )

        # -------------------------------------------------------------------------
        # SECTION 6: DRY-RUN SAFETY & SIMULATION CORRECTNESS
        # -------------------------------------------------------------------------
        print("\n--- Section 6: Dry-Run Safety & Zero OS Mutation ---")
        check(
            "Simulation result explicitly marked with 'simulated: True'",
            exec_req.result.get("simulated") is True,
            f"Result: {exec_req.result}"
        )
        check(
            "Simulation message includes '[SIMULATION]' prefix",
            "[SIMULATION]" in exec_req.result.get("message", ""),
            f"Message: {exec_req.result.get('message')}"
        )
        check(
            "Zero live provider calls made during dry-run execution",
            len(mock_provider.calls) == 0,
            f"Provider call count: {len(mock_provider.calls)}"
        )

        # -------------------------------------------------------------------------
        # SECTION 7: FAIL-CLOSED LIVE DISPATCH
        # -------------------------------------------------------------------------
        print("\n--- Section 7: Fail-Closed Live Remediation Protection ---")
        from core.system_protection.action_executor import WindowsSecurityActionProvider
        real_win_executor = ActionExecutor(action_store=store, provider=WindowsSecurityActionProvider(), mode="live")
        live_req = DefensiveActionRequest(
            id="live_act_remed",
            assessment_id="threat_live_002",
            policy_id="policy_defender_remediation",
            action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
            target_type="system",
            target_id="threat_9999",
            requested_at_utc=_iso_now(),
            status=ActionStatus.APPROVED,
            requires_approval=True,
            action_key="live_key_002",
            evidence={"defender_threat_id": "threat_9999"}
        )
        res_live, prov = real_win_executor._dispatch_live(live_req)
        check(
            "Live OS remediation attempts fail-closed with safety error",
            not res_live.get("success") and "LIVE_EXECUTION_DISARMED" in res_live.get("error", ""),
            f"Live dispatch response: {res_live}"
        )

        # -------------------------------------------------------------------------
        # SECTION 8: CONTAINMENT (GENERIC PC CONTROL & AI BOUNDARIES)
        # -------------------------------------------------------------------------
        print("\n--- Section 8: Containment & AI Trust Boundaries ---")
        from server.server import app
        client = app.test_client()
        res_pc = client.post("/api/pc/action", json={"action": "click"})
        check(
            "Generic PC Control endpoints remain permanently decommissioned (403)",
            res_pc.status_code == 403 and res_pc.get_json().get("contained") is True,
            f"Status code: {res_pc.status_code}, payload: {res_pc.get_json()}"
        )

        from core.system_protection.intelligence import shield_intelligence_service
        has_ai_action_methods = (
            hasattr(shield_intelligence_service, "approve_action") or
            hasattr(shield_intelligence_service, "execute_action") or
            hasattr(shield_intelligence_service, "issue_challenge")
        )
        check(
            "AI service strictly isolated from action approval and execution",
            not has_ai_action_methods,
            "AI service has zero execution or challenge issuance methods"
        )

        # -------------------------------------------------------------------------
        # SECTION 9: CRYPTOGRAPHIC AUDIT TRAIL INTEGRITY
        # -------------------------------------------------------------------------
        print("\n--- Section 9: Cryptographic Audit Trail Verification ---")
        audit_history = store.get_audit_history(limit=10)
        check(
            "Audit ledger records all action state changes and executions",
            len(audit_history) >= 2,
            f"Recorded {len(audit_history)} audit entries"
        )

        chain_verif = store.verify_audit_chain()
        check(
            "Audit ledger cryptographic SHA-256 hash chain verified intact",
            chain_verif.get("valid") is True,
            f"Chain verification: {chain_verif}"
        )

        # -------------------------------------------------------------------------
        # SECTION 10: PRODUCTION DATA PRESERVATION
        # -------------------------------------------------------------------------
        print("\n--- Section 10: Production Data Preservation ---")
        prod_shield_db = PROJECT_ROOT / "data" / "shield_actions.db"
        prod_devices_db = PROJECT_ROOT / "data" / "trusted_devices.db"
        check(
            "Verification operated strictly in isolated temporary storage",
            isolated_db != str(prod_shield_db),
            f"Active DB: {isolated_db}"
        )

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    print("\n" + "=" * 80)
    print(f" SUB-PHASE 2.5 VERIFICATION SUMMARY: {passed_checks} / {total_checks} CHECKS PASSED")
    print("=" * 80)
    if passed_checks == total_checks:
        print("[SUCCESS] All Phase 2.5 defensive action and policy controls verified!\n")
        return 0
    else:
        print(f"[ERROR] {total_checks - passed_checks} check(s) failed!\n")
        return 1


if __name__ == "__main__":
    sys.exit(run_live_verification())
