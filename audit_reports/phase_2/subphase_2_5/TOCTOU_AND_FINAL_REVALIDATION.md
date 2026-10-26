# NEXUS Shield Sub-Phase 2.5: TOCTOU & Pre-Execution Revalidation Audit

## 1. Problem Definition: Time-of-Check to Time-of-Use (TOCTOU)
A critical vulnerability in endpoint security systems occurs when conditions change between the moment an action is proposed or approved and the moment it is dispatched. Sub-Phase 2.5 introduces mandatory two-stage revalidation:
1. **Pre-Approval Revalidation**: Executed by `ApprovalService.approve_action()` immediately after challenge verification.
2. **Pre-Execution TOCTOU Revalidation**: Executed by `ActionExecutor.execute_action()` immediately prior to dispatching simulation or provider calls.

## 2. Revalidation Checkpoints
- **Policy Active Verification**: Re-checks that `policy.enabled == True`. If the owner disabled the policy while approval was pending, execution is cancelled.
- **Cooldown Window Enforcement**: Re-evaluates `_check_rate_limits(policy)`. If another action executed within the cooldown window, the new action is blocked.
- **Evidence Validity & Freshness**: Re-checks that `expires_at_utc` has not passed. If the action request has expired, it is cancelled with `ACTION_EXPIRED`.
- **Target File Existence & Hash Binding**: For file-targeted actions (e.g. `REQUEST_DEFENDER_CUSTOM_SCAN`), `_verify_toctou()` verifies that:
  1. The target file path exists on disk (`TARGET_CHANGED: Target file no longer exists`).
  2. The SHA-256 hash matches the recorded `target_hash` (`TARGET_CHANGED: Hash mismatch`).
- **Detection Identity Binding**: For remediation actions (`REQUEST_DEFENDER_REMEDIATION`), `verify_detection_active(threat_id)` queries the provider to verify that the threat detection is still active and has not already been cleaned, quarantined, or removed (`DETECTION_STATE_CHANGED`).

## 3. Test Evidence & Results
- Target file disappearance: Cancelled with `TARGET_CHANGED` (PASS).
- Target hash modification: Cancelled with `TARGET_CHANGED: Hash mismatch` (PASS).
- Detection already resolved: Cancelled with `DETECTION_STATE_CHANGED` (PASS).
- Policy disabled before execution: Cancelled with `POLICY_DISABLED` (PASS).
