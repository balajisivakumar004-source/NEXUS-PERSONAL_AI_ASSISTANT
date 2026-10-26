# NEXUS Shield Sub-Phase 2.5: Residual Risks & Architectural Mitigations

## 1. Residual Risk Assessment

| Risk Description | Threat Vector | Inherent Risk | Mitigations Implemented in Sub-Phase 2.5 | Residual Risk |
|---|---|---|---|---|
| Challenge Token Brute-Force | Adversary attempts to guess 32-byte URL-safe challenge token | High | 256-bit CSPRNG entropy (`secrets.token_urlsafe`); constant-time verification (`hmac.compare_digest`); max 3 failed attempts before revocation; 300s TTL. | Negligible |
| Replay / Double-Execution | Attacker intercepts challenge token and attempts repeated execution | High | Atomic consumption on approval (`consumed_at_utc`); forward state transition to `APPROVED` / `DRY_RUN_COMPLETED`; terminal state immutability. | Negligible |
| TOCTOU Target Swapping | Attacker modifies or replaces targeted binary between detection and approval | High | Pre-execution `_verify_toctou()` computing SHA-256 hash immediately prior to dispatch; fails closed with `TARGET_CHANGED`. | Low |
| Rogue Remediation Escalation | False indicator triggers automated removal of critical OS binaries | Critical | Privileged remediation policy is default disabled; strictly requires `CONFIRMED_INCIDENT` evidence semantic; dry-run mode strictly enforced; live execution disarmed. | Negligible |
| Unauthorized AI Action Trigger | LLM prompt injection attempts to approve or invoke system actions | Critical | AI service completely decoupled from action pipeline; zero approval/execution methods on intelligence service; owner session required. | Negligible |
| Cross-Session Leakage | Multi-user or CSRF session confusion leads to approving another session's action | High | Challenges bound to `session_id`, `owner_username`, `action_id`, and `evidence_hash`; CSRF `X-CSRF-Token` validation enforced on all mutating routes. | Negligible |

## 2. Recommendations for Future Sub-Phases
1. **Sub-Phase 2.6 Posture Alignment**: When automated remediation policies are evaluated in future phases, ensure Windows Defender tamper protection status is queried prior to dispatching any remediation requests.
2. **Encrypted Challenge Storage**: Currently token hashes are stored using SHA-256; consider adding an HMAC key or database-level salt for additional defense-in-depth against offline hash inversion.
3. **Hardware Key Integration**: In future enterprise deployments, challenge confirmation can optionally support FIDO2/WebAuthn hardware tokens alongside session-bound challenges.
