# NEXUS Shield Sub-Phase 2.5: Cryptographic Challenge Token Security Audit

## 1. Design & Security Specifications
To prevent automated execution bypasses, CSRF, clickjacking, and unauthorized replay attacks, every defensive action requiring approval must be bound to a cryptographically secure challenge token.

### Specifications:
- **Token Entropy**: Generated using `secrets.token_urlsafe(32)` (256 bits of CSPRNG entropy).
- **Zero Raw Token Storage**: The server stores only the SHA-256 hash (`hashlib.sha256(raw_token.encode('utf-8')).hexdigest()`) in SQLite table `approval_challenges`.
- **Constant-Time Comparison**: Token validation uses `hmac.compare_digest()` to eliminate timing attack vectors.
- **Single-Use Consumption**: Once verified for approval, `consumed_at_utc` is populated atomically. Subsequent submissions fail immediately with `CHALLENGE_ALREADY_USED`.
- **Time-to-Live (TTL)**: Default expiry is 300 seconds (5 minutes). Expired tokens fail with `CHALLENGE_EXPIRED`.
- **Attempt Bounding**: Each failed verification attempt increments `attempts`. Upon exceeding 3 attempts, the token is automatically revoked (`CHALLENGE_REVOKED`).
- **Contextual Bindings**: Each token is cryptographically bound to:
  1. `action_id`: Token issued for action A cannot approve action B (`CHALLENGE_ACTION_MISMATCH`).
  2. `session_id`: Token issued to session A cannot be verified by session B (`CHALLENGE_SESSION_MISMATCH`).
  3. `owner_username`: Approver username must match challenge recipient (`CHALLENGE_USER_MISMATCH`).
  4. `evidence_hash`: Deterministic SHA-256 hash of the underlying threat evidence payload. Any modification to evidence between challenge issuance and approval invalidates the challenge (`EVIDENCE_CHANGED`).
- **Issuance Rate Limiting**: Maximum 5 challenge requests per minute per session, and maximum 3 active (unconsumed) challenges per action request.

## 2. Test Verification Matrix
| Test Case | Scenario | Expected Result | Actual Result |
|---|---|---|---|
| `test_06` | Valid challenge issued & submitted | Accepted exactly once | PASS |
| `test_07` | Replay of consumed challenge | Rejected: ALREADY_USED | PASS |
| `test_08` | Expired challenge token | Rejected: EXPIRED | PASS |
| `test_09` | Tampered token (single-bit flip) | Rejected: INVALID | PASS |
| `test_10` | Cross-action token reuse | Rejected: ACTION_MISMATCH | PASS |
| `test_11` | Evidence payload modification | Rejected: EVIDENCE_CHANGED | PASS |
| `test_12` | Concurrent double-approval race | Accepted once, second rejected | PASS |
| `test_30` | Cross-session challenge leakage | Rejected: SESSION_MISMATCH | PASS |

## 3. Cryptographic Assurance
All challenge operations adhere to NIST SP 800-63B guidelines for out-of-band/in-session confirmation tokens.
