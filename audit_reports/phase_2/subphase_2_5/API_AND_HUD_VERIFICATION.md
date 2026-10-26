# NEXUS Shield Sub-Phase 2.5: API & HUD Verification Audit

## 1. REST API Surface for Defensive Actions & Policies
The following endpoints were verified under full authentication, CSRF, and admin authorization:

### Policy Management Endpoints:
- `GET /api/shield/policies`: Returns list of all configured security policies with `id`, `name`, `enabled`, `mode`, `cooldown_seconds`, and `max_actions_per_hour`.
- `POST /api/shield/policies/<policy_id>/toggle`: Toggles policy `enabled` state. When disabled, automatically invalidates pending actions and revokes active challenges.
- `POST /api/shield/policies/<policy_id>/mode`: Updates authorization mode (`USER_APPROVAL_REQUIRED` vs `OBSERVE_ONLY`).

### Action Lifecycle Endpoints:
- `GET /api/shield/actions`: Lists recent action requests (filterable by `status`).
- `GET /api/shield/actions/pending`: Lists actions in `PROPOSED` or `AWAITING_APPROVAL`.
- `GET /api/shield/actions/<action_id>`: Returns full action detail with evidence provenance.
- `POST /api/shield/actions/<action_id>/challenge`: Requests cryptographic challenge token for owner approval. Returns ephemeral `challenge_token` and metadata.
- `POST /api/shield/actions/<action_id>/approve`: Accepts `challenge_token` in JSON payload, validates bindings, and triggers dry-run execution.
- `POST /api/shield/actions/<action_id>/reject` / `POST /api/shield/actions/<action_id>/deny`: Rejects proposed action and revokes challenges.

### Audit & Status Endpoints:
- `GET /api/shield/actions/audit`: Returns append-only audit ledger history.
- `GET /api/shield/actions/audit/verify`: Cryptographically verifies SHA-256 hash-chain integrity.
- `GET /api/shield/actions/mode`: Returns current execution mode (`dry_run`).

## 2. Security HUD Compatibility
- All responses use standard JSON envelope with `success`, `data`, and descriptive error strings.
- Action statuses strictly output documented enum strings (`PROPOSED`, `AWAITING_APPROVAL`, `APPROVED`, `DENIED`, `DRY_RUN_COMPLETED`, etc.).
- HUD action cards render challenge request workflows and single-use approval modals seamlessly without breaking existing frontend layouts.
