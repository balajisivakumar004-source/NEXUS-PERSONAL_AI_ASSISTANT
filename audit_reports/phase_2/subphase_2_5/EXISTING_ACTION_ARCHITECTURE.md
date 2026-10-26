# NEXUS Shield Sub-Phase 2.5: Existing Action Architecture Audit

## 1. Overview of Inspected Action Components
The NEXUS Shield system was audited across its defensive action and policy enforcement modules:
- `core/system_protection/policy_models.py`: Defines `DefensiveActionType`, `ActionStatus`, `SecurityPolicy`, `DefensiveActionRequest`, `ActionAuditEntry`, and the new `ChallengeToken` model.
- `core/system_protection/action_store.py`: Persistent SQLite storage (`action_requests`, `policies`, `trusted_items`, `action_audit_ledger`, and the newly created `approval_challenges` table).
- `core/system_protection/action_executor.py`: Pipeline executor implementing allowlist verification, TOCTOU revalidation, simulation vs live dispatch, and hash-chained audit logging.
- `core/system_protection/approval_service.py`: Orchestrates human-in-the-loop authorization, challenge generation, single-use token consumption, and TOCTOU revalidation prior to dispatch.
- `core/system_protection/challenge_manager.py`: Cryptographic token management, SHA-256 storage hashing, rate limiting, and expiration/attempt tracking.
- `core/system_protection/policy_engine.py`: Maps correlated threat assessments to defensive policies with cooldown and rate-limit evaluation.
- `server/server.py`: REST endpoints for policies, action requests, challenges, approvals, rejections, and HUD metrics with strict session and CSRF filters.

## 2. Gaps Identified Prior to Sub-Phase 2.5
1. **Absence of Cryptographic Approval Challenges**: Action approval was previously based on unverified action IDs without binding to an ephemeral single-use challenge token.
2. **Missing Challenge Storage Table**: SQLite schema lacked an `approval_challenges` table to track tokens, expiration timestamps, attempt counters, and consumption states.
3. **Incomplete Action Status State Machine**: `ActionStatus` did not formally separate `PROPOSED`, `AWAITING_APPROVAL`, `DENIED`, and `DRY_RUN_COMPLETED`, nor enforce state transition validation.
4. **Dry-Run Output Ambiguity**: Previous dry-run actions set `ActionStatus.SUCCEEDED`, which could mislead operators or UI displays into believing real OS remediation had occurred.
5. **Cooldown Status Filter**: `count_recent_actions` excluded `DRY_RUN_COMPLETED` and `EXECUTING`, creating potential race conditions in simulated rate limiting.

## 3. Architecture Upgrades Implemented in Sub-Phase 2.5
- **Cryptographic Challenge Subsystem**: Implemented `ChallengeToken` and `ChallengeManager` using `secrets.token_urlsafe(32)` tokens stored strictly as SHA-256 hashes.
- **Strict State Machine**: Formalized `VALID_TRANSITIONS` graph and `is_valid_transition()` validator in `policy_models.py`, enforced on every status mutation in `action_store.py`.
- **Dry-Run Integrity**: Enforced `ActionStatus.DRY_RUN_COMPLETED` on simulation, requiring `simulated: True` and explicit `[SIMULATION]` output prefixes.
- **Fail-Closed Remediation Guard**: Disarmed `_dispatch_live()` against live Windows targets to prevent unintended OS state modification during testing or evaluation.
- **CSRF & Actor Context Enforcement**: Secured action and policy REST routes in `server/server.py` with mandatory ADMIN role extraction and cookie-based CSRF checks.
