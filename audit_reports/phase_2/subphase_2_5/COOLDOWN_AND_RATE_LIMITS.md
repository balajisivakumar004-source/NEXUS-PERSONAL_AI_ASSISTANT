# NEXUS Shield Sub-Phase 2.5: Cooldown and Rate Limits Audit

## 1. Rate Limiting Architecture
To prevent denial-of-service, alert storms, system degradation, or brute-force challenge generation, rate limiting and cooldown rules are enforced at multiple levels:
1. **Challenge Issuance Rate Limit**:
   - `MAX_CHALLENGES_PER_MINUTE_PER_SESSION = 5`: A single session cannot request more than 5 challenge tokens in any 60-second window.
   - `MAX_ACTIVE_CHALLENGES_PER_ACTION = 3`: An individual action request cannot have more than 3 active, unconsumed challenge tokens simultaneously.
2. **Policy Cooldown Window**:
   - Every `SecurityPolicy` specifies `cooldown_seconds` (e.g. 600s for Defender scans, 900s for remediation).
   - If an action of the same `action_type` was requested within the cooldown window, subsequent actions are blocked immediately during policy evaluation (`_check_rate_limits`).
3. **Hourly Action Throttling**:
   - Every `SecurityPolicy` specifies `max_actions_per_hour` (e.g. 2 scans per hour).
   - `ShieldActionStore.count_recent_actions(action_type, since_utc)` counts all actions in states `PENDING`, `PROPOSED`, `AWAITING_APPROVAL`, `APPROVED`, `EXECUTING`, `SUCCEEDED`, and `DRY_RUN_COMPLETED`.

## 2. Implementation Verification
In `core/system_protection/action_store.py`:
```python
counted_statuses = (
    ActionStatus.PENDING,
    ActionStatus.PROPOSED,
    ActionStatus.AWAITING_APPROVAL,
    ActionStatus.APPROVED,
    ActionStatus.EXECUTING,
    ActionStatus.SUCCEEDED,
    ActionStatus.DRY_RUN_COMPLETED,
)
```
Simulated dry-run actions count towards cooldown and rate limits, ensuring simulation testing faithfully replicates production throttling without bypasses.

## 3. Test Evidence & Results
- `test_19_cooldown_enforced`: Verified that policy cooldown rejects repeated executions within the cooldown window (PASS).
- Challenge token rate limiting: Verified that exceeding 5 challenges per minute is blocked with `RATE_LIMIT_EXCEEDED` (PASS).
