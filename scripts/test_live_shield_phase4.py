"""
Live test suite for NEXUS Shield Phase 4 API endpoints against the running Flask server.
Verifies all defensive protection, policy, action approval/rejection, audit, and trust APIs.
"""
import sys
import os
import time
import requests

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

BASE_URL = "http://127.0.0.1:3000"

def log(msg):
    print(f"[LIVE P4 TEST] {msg}")

def run_tests():
    log("Waiting for server to be responsive on http://127.0.0.1:3000...")
    for _ in range(10):
        try:
            r = requests.get(f"{BASE_URL}/api/shield/mode", timeout=3)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(1)
    else:
        print("ERROR: Server not responding after 10s")
        sys.exit(1)

    log("Server is online! Starting live Phase 4 endpoint checks...")

    # 1. Mode test
    r = requests.get(f"{BASE_URL}/api/shield/mode")
    assert r.status_code == 200, f"Status: {r.status_code}"
    data = r.json()
    assert "mode" in data
    log(f"Initial mode check: {data}")

    # Set mode to live without confirmation must be rejected (Requirements 14, 16)
    r = requests.post(f"{BASE_URL}/api/shield/mode", json={"mode": "live"})
    assert r.status_code in (400, 403), f"Expected 400 when confirming live without flag, got {r.status_code}"
    log("Verified live mode requires confirm_live_protection: true.")

    # Set mode to live WITH explicit confirmation
    r = requests.post(f"{BASE_URL}/api/shield/mode", json={"mode": "live", "confirm_live_protection": True})
    assert r.status_code == 200
    assert r.json().get("mode") == "live"
    log("Verified live mode enabled with explicit confirmation.")

    # Return mode to dry_run for remaining tests
    r = requests.post(f"{BASE_URL}/api/shield/mode", json={"mode": "dry_run"})
    assert r.status_code == 200
    assert r.json().get("mode") == "dry_run"
    log("Mode restored to dry_run.")

    # 2. Policies listing
    r = requests.get(f"{BASE_URL}/api/shield/policies")
    assert r.status_code == 200
    pols = r.json().get("policies", [])
    assert len(pols) >= 3, f"Expected at least 3 default policies, got {len(pols)}"
    policy_ids = [p["id"] for p in pols]
    assert "policy_defender_scan" in policy_ids
    assert "policy_unauthorized_access" in policy_ids
    assert "policy_defender_remediation" in policy_ids
    log(f"Retrieved {len(pols)} policies: {policy_ids}")

    # Test policy enable / disable toggle
    r = requests.post(f"{BASE_URL}/api/shield/policies/policy_defender_scan/enable")
    assert r.status_code == 200 and r.json().get("enabled") is True
    r = requests.post(f"{BASE_URL}/api/shield/policies/policy_defender_scan/disable")
    assert r.status_code == 200 and r.json().get("enabled") is False
    log("Policy enable/disable toggle verified.")

    # 3. Actions querying
    r = requests.get(f"{BASE_URL}/api/shield/actions")
    assert r.status_code == 200
    actions = r.json().get("actions", [])
    log(f"Retrieved actions count: {len(actions)}")

    r = requests.get(f"{BASE_URL}/api/shield/actions/pending")
    assert r.status_code == 200
    pending = r.json().get("pending", [])
    log(f"Retrieved pending actions count: {len(pending)}")

    # 4. Request manual Defender Quick Scan
    r = requests.post(f"{BASE_URL}/api/shield/actions/request-quick-scan", json={"reason": "Manual operator routine test"})
    assert r.status_code == 200, f"Status {r.status_code}: {r.text}"
    req_data = r.json().get("action", {})
    action_id = req_data.get("id")
    assert action_id, "Expected action_id"
    assert req_data.get("status") == "SUCCEEDED"  # In dry-run mode, executed directly
    assert req_data.get("result", {}).get("simulated") is True
    log(f"Manual scan executed in dry-run mode: {action_id}")

    # Verify action details endpoint
    r = requests.get(f"{BASE_URL}/api/shield/actions/{action_id}")
    assert r.status_code == 200
    assert r.json().get("action", {}).get("id") == action_id

    # 5. Create a PENDING action directly via threat_monitoring_service to test approve & reject endpoints
    from core.system_protection import (
        threat_monitoring_service,
        DefensiveActionRequest,
        DefensiveActionType,
        ActionStatus
    )
    import uuid

    from datetime import datetime, timezone

    pending_test_id = f"act_test_pending_{uuid.uuid4().hex[:8]}"
    pending_req = DefensiveActionRequest(
        id=pending_test_id,
        assessment_id="test_assessment_1",
        policy_id="policy_defender_scan",
        action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
        target_type="system",
        target_id="local_pc",
        requested_at_utc=datetime.now(timezone.utc),
        status=ActionStatus.PENDING,
        requires_approval=True,
        action_key=f"test_pending_key_{pending_test_id}",
        evidence={"reason": "Test pending action"}
    )
    threat_monitoring_service.action_store.create_action_request(pending_req)

    # Verify appears in pending API
    r = requests.get(f"{BASE_URL}/api/shield/actions/pending")
    assert r.status_code == 200
    pending_items = r.json().get("actions", [])
    pending_ids = [p["id"] for p in pending_items]
    assert pending_test_id in pending_ids, f"{pending_test_id} should be pending"
    log(f"Verified pending action {pending_test_id} appears in /api/shield/actions/pending")

    # Approve action via API
    r = requests.post(f"{BASE_URL}/api/shield/actions/{pending_test_id}/approve", json={"approver": "live_test"})
    assert r.status_code == 200, f"Status {r.status_code}: {r.text}"
    app_data = r.json().get("action", {})
    assert app_data.get("status") == "SUCCEEDED"
    assert app_data.get("result", {}).get("simulated") is True
    log(f"Action {pending_test_id} approved and executed successfully.")

    # Verify no longer in pending
    r = requests.get(f"{BASE_URL}/api/shield/actions/pending")
    pending_ids = [p["id"] for p in r.json().get("actions", [])]
    assert pending_test_id not in pending_ids

    # 6. Test action rejection via API
    reject_test_id = f"act_test_reject_{uuid.uuid4().hex[:8]}"
    reject_req = DefensiveActionRequest(
        id=reject_test_id,
        assessment_id="test_assessment_2",
        policy_id="policy_defender_scan",
        action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
        target_type="system",
        target_id="local_pc",
        requested_at_utc=datetime.now(timezone.utc),
        status=ActionStatus.PENDING,
        requires_approval=True,
        action_key=f"test_reject_key_{reject_test_id}",
        evidence={"reason": "Test reject action"}
    )
    threat_monitoring_service.action_store.create_action_request(reject_req)

    r = requests.post(f"{BASE_URL}/api/shield/actions/{reject_test_id}/reject", json={"reason": "Operator rejected", "actor": "live_test"})
    assert r.status_code == 200
    rej_data = r.json().get("action", {})
    assert rej_data.get("status") == "REJECTED"
    log(f"Action {reject_test_id} rejected cleanly.")

    # 7. Audit log verification
    r = requests.get(f"{BASE_URL}/api/shield/actions/audit")
    assert r.status_code == 200
    audit_entries = r.json().get("audit", [])
    assert len(audit_entries) >= 2, f"Expected at least 2 audit entries, got {len(audit_entries)}"
    audit_actions = [a["action_type"] for a in audit_entries]
    assert "REQUEST_DEFENDER_QUICK_SCAN" in audit_actions
    # Verify hash chaining fields exist
    for entry in audit_entries:
        assert "previous_hash" in entry, "previous_hash missing from audit entry"
        assert "entry_hash" in entry, "entry_hash missing from audit entry"
    log(f"Audit log verified with {len(audit_entries)} entries containing valid hash chain fields.")

    # 7.1 Verify Audit Ledger Cryptographic Integrity Endpoint (Requirements 8-12)
    r = requests.get(f"{BASE_URL}/api/shield/actions/audit/integrity")
    assert r.status_code == 200, f"Integrity endpoint failed: {r.status_code}"
    integ = r.json()
    assert integ.get("valid") is True, f"Audit chain invalid: {integ}"
    assert integ.get("entries_checked", 0) >= 2
    assert integ.get("first_invalid_entry") is None
    log(f"Cryptographic hash-chained audit integrity verified: {integ['entries_checked']} records verified.")

    # 8. Trust & false positive suppression
    test_hash = f"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852{uuid.uuid4().hex[:6]}"
    r = requests.post(f"{BASE_URL}/api/shield/trust/suppress", json={
        "item_type": "file_hash",
        "identifier": test_hash,
        "label": "Test benign hash",
        "scope": "LOCAL_MACHINE",
        "metadata": {"source": "unit_test"}
    })
    assert r.status_code == 200, f"Status: {r.status_code}: {r.text}"
    assert r.json().get("success") is True
    log(f"Created trust suppression item for hash {test_hash[:16]}...")

    # List trust items
    r = requests.get(f"{BASE_URL}/api/shield/trust/items")
    assert r.status_code == 200
    items = r.json().get("trusted_items", [])
    matching_items = [i for i in items if i["identifier"] == test_hash]
    assert len(matching_items) > 0, "Expected matching trust item"
    trust_id = matching_items[0]["id"]
    log(f"Found trusted item with ID: {trust_id}")

    # Delete trust item
    r = requests.post(f"{BASE_URL}/api/shield/trust/items/{trust_id}/delete")
    assert r.status_code == 200
    r = requests.get(f"{BASE_URL}/api/shield/trust/items")
    items_after = r.json().get("trusted_items", [])
    assert not any(i["id"] == trust_id for i in items_after)
    log(f"Verified deletion of trust item {trust_id}.")

    log("ALL LIVE PHASE 4 ENDPOINT TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    run_tests()
