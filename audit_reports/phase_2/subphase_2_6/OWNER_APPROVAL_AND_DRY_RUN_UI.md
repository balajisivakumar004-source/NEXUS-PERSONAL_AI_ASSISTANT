# NEXUS Shield Sub-Phase 2.6: Owner Approval & Dry-Run Execution UI

## 1. Cryptographic Challenge-Approval Architecture
NEXUS Shield mandates strict Human-In-The-Loop (HITL) approval for all defensive action proposals. Automated AI or backend scripts possess zero authorization to approve actions.

### Challenge Flow Mechanics
```
[User Clicks Approve in HUD]
            │
            ▼
[POST /api/shield/actions/:id/challenge]
  ├─ Verify Owner Authentication & Role
  ├─ Verify Action Status is PENDING / AWAITING_APPROVAL
  ├─ Pre-validate Policy is Enabled & Evidence Exists
  ├─ Generate Raw Token: secrets.token_urlsafe(32)
  ├─ Compute SHA-256 Hash of Token
  ├─ Bind Action, Target, Session, and Evidence Hash
  └─ Return Single-Use Token to Browser
            │
            ▼
[POST /api/shield/actions/:id/approve]
  ├─ Verify Token Matches SHA-256 Hash (hmac.compare_digest)
  ├─ Verify Session Binding (Session Matches Issuance Session)
  ├─ Verify Challenge has NOT Expired (300s TTL)
  ├─ Burn Challenge Immediately (Single-Use Semantics)
  ├─ TOCTOU Revalidation (Target File Exists & Hash Matches)
  ├─ Transition Action Status: APPROVED
  └─ Dispatch to ActionExecutor (dry_run simulation)
            │
            ▼
[Action Status Updated: DRY_RUN_COMPLETED]
  ├─ Record Tamper-Evident SHA-256 Audit Log Entry
  └─ UI Renders "DRY-RUN SIMULATION COMPLETED"
```

---

## 2. Truthful Status Display in the HUD
In `ultron_hud.html`, actions render with explicit status labels and distinct color codes:
- `PROPOSED` / `AWAITING_APPROVAL`: Amber (`#f59e0b`)
- `DRY_RUN_COMPLETED`: Cyan (`#06b6d4`) with explicit label `"DRY-RUN SIMULATION COMPLETED"` and badge `"[SIMULATED DRY-RUN]"`.
- `SUCCEEDED`: Emerald (`var(--neon-emerald)`) — Reserved strictly for verified live executions.
- `FAILED`: Red (`#ef4444`)
- `CANCELLED`: Red (`#ef4444`) (e.g. TOCTOU target hash mismatch)
- `DENIED` / `REJECTED`: Red (`#ef4444`)
- `EXPIRED`: Slate Grey (`#94a3b8`)

### Critical Security Truth Invariant
`DRY_RUN_COMPLETED` is NEVER represented as actual Windows OS remediation. The HUD badge clearly distinguishes simulation from live modification.

---

## 3. Automated & Browser Verification
- **Unit Test 12 (`test_12_owner_approval_authorization_and_challenge`)**: Confirms challenge generation and owner authorization enforcement.
- **Unit Test 14 (`test_14_single_use_challenge_flows`)**: Confirms single-use consumption; replay attempts are rejected.
- **Unit Test 15 (`test_15_approval_expiry_and_replay_rejection`)**: Confirms expired challenges fail closed.
- **Unit Test 16 (`test_16_dry_run_status_truthfulness`)**: Confirms dry-run status transitions to `DRY_RUN_COMPLETED`.
- **Playwright Test 4 (`test_04_owner_approval_workflow_dry_run_execution`)**: Performs live browser interaction: clicks Approve, handles challenge issuance, verifies `approve` API call, and verifies the DOM reflects `DRY-RUN SIMULATION COMPLETED`.
