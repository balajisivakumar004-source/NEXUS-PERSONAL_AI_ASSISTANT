# NEXUS Shield Sub-Phase 2.5: Action State Machine Audit

## 1. State Machine Definition
The lifecycle of every defensive action request is strictly governed by a deterministic, forward-progress finite state machine (`ActionStatus`).

```
                    ┌────────────────────────┐
                    │        PROPOSED        │
                    └───────────┬────────────┘
                                │
                    ┌───────────▼────────────┐
                    │   AWAITING_APPROVAL    │
                    └─────┬────────────┬─────┘
           Approved with  │            │ Owner Denial /
         Valid Challenge  │            │ Expiration / Policy Disabled
                          │            ▼
                          │     ┌──────────────┐
                          │     │    DENIED    │ (Terminal)
                          │     │   REJECTED   │ (Terminal)
                          │     │   EXPIRED    │ (Terminal)
                          │     │  CANCELLED   │ (Terminal)
                          │     └──────────────┘
                          ▼
                    ┌───────────┐
                    │ APPROVED  │
                    └─────┬─────┘
                          │ Pre-execution TOCTOU check passed
                          ▼
                    ┌───────────┐
                    │ EXECUTING │
                    └─────┬─────┘
         Dry-Run Simulation │ Live OS Execution (Disarmed)
                          │
         ┌────────────────┴────────────────┐
         ▼                                 ▼
┌──────────────────┐              ┌────────────────┐
│ DRY_RUN_COMPLETED│ (Terminal)   │   SUCCEEDED    │ (Terminal)
└──────────────────┘              └────────────────┘
                                  ┌────────────────┐
                                  │     FAILED     │ (Terminal)
                                  └────────────────┘
```

## 2. Invariants & Transition Enforcement
1. **No Execution Without Approval**: Directly jumping from `PROPOSED` or `AWAITING_APPROVAL` to `EXECUTING` or `SUCCEEDED` is strictly rejected by `is_valid_transition()`.
2. **Terminal State Immutability**: States `DENIED`, `REJECTED`, `SUCCEEDED`, `DRY_RUN_COMPLETED`, `FAILED`, `EXPIRED`, and `CANCELLED` have zero permitted forward transitions (`VALID_TRANSITIONS[state] == set()`). Any transition attempt from a terminal state fails closed.
3. **Database Enforcement**: Every call to `ShieldActionStore.update_action_status(action_id, new_status)` queries the current status and enforces `is_valid_transition(curr_status, new_status)` under database lock. Invalid attempts log a warning and return `False`.

## 3. Transition Matrix Verification
- `PROPOSED` -> `AWAITING_APPROVAL`: Permitted (PASS)
- `AWAITING_APPROVAL` -> `APPROVED`: Permitted (PASS)
- `APPROVED` -> `EXECUTING`: Permitted (PASS)
- `EXECUTING` -> `DRY_RUN_COMPLETED`: Permitted (PASS)
- `PROPOSED` -> `EXECUTING`: Blocked (PASS)
- `DRY_RUN_COMPLETED` -> `EXECUTING`: Blocked (PASS)
- `DENIED` -> `APPROVED`: Blocked (PASS)
