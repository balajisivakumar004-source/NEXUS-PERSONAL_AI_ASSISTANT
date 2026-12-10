# NEXUS v1.0 — Final Owner Release GO Decision Record

## A. Release Identity

| Field | Value |
|---|---|
| **Product** | NEXUS Personal AI Assistant |
| **Release** | Windows Desktop-Local v1.0 |
| **Repository** | `C:\Users\balaj\Downloads\NEXUS_project` |
| **Branch** | `rc1-readiness-assessment` |
| **Source Commit (HEAD)** | `0dc353e82ba7e707d16649f779f5d33286e5a48f` |
| **Commit Message** | `fix(shield): harden monitor lifecycle concurrency` |
| **Runtime URL** | `https://localhost:3000` (loopback-only HTTPS, TLS 1.2 or later) |
| **Release Manifest** | `packaging/release_manifest.json` |
| **Manifest SHA-256** | `BF0712EEBD2BE1EDFD5E9B314FC3B951C47F9B2A8DB06EFA95C516E906A9C219` |
| **Manifest Inventory** | 283 paths |

---

## B. Explicit Owner Decision

**OWNER RELEASE DECISION: GO**

- **Decision Date:** `2026-12-08` (explicit owner decision supplied in the conversation)
- **Exact Authorization Statement:**

> `I approve NEXUS Windows Desktop-Local v1.0 with all documented and previously accepted limitations.`

*(No approval timestamp, signature, identity, or additional release operations are implied beyond this explicit statement.)*

---

## C. Corrected Test & Verification Ledger

| Test group | Passed | Blocked/failed | Total |
|---|---:|---:|---:|
| Shield lifecycle concurrency | 19 | 0 | 19 |
| Focused Shield regressions | 10 | 0 | 10 |
| HUD-01–12 | 12 | 0 | 12 |
| WIN-01–09 | 8 | 1 | 9 |
| **Combined WIN/HUD** | **20** | **1** | **21** |

### Ledger Qualifications

- **HUD-09:** Confirmed passed (`ok`) through primary execution evidence in `task-88237` (`TestPhase10HttpsHudSmoke.test_hud_09_tasks_interface_isolated`, `HUD_EXIT_CODE=0`).
- **WIN-03:** Remains blocked/failed because an existing trusted CA in `CurrentUser\Root` prevented the clean-profile `[N]` decline-consent scenario from being verified.
- **WIN-04 & WIN-05:** Executed using pre-provisioned, read-only `CurrentUser\Root` CA verification. They do not establish first-time interactive `certutil` installation.
- **Shield concurrency:** Concurrency and regression suites (`19/19`, `10/10`) do not reproduce genuine OS/C-level pre-bootstrap thread-creation ambiguity or forcible owner termination.

---

## D. Fresh ARC-01 Artifact Identity & Verification

- **Primary Approved Artifact:** `NEXUS_standalone.zip`
- **Preserved Path:** `C:\Users\balaj\AppData\Local\NEXUS_ARC01_RELEASE\20261208_1847\NEXUS_standalone.zip`
- **Size:** `1,058,049` bytes
- **SHA-256:** `567BEFC9F32CBE74E0D163BF6BC9D2F89E70FC42FFE635E3191CC3B7FF4F8C99`
- **Inventory:** `283` files
- **ARC-01 Verdict:** **`PASS WITH LIMITATIONS`**

| Verification Check | Outcome |
|---|---|
| Archive validation (`validate_zip_archive`) | `PASS` (zero violations, 283 files) |
| Extraction integrity (`validate_target_directory` & `HEAD` check) | `PASS` (zero content mismatches against committed `HEAD` after CRLF normalization) |
| Shield file hashes (`monitor_service.py`, `process_monitor.py`, `__init__.py`) | `PASS` |
| Extracted-package runtime imports (`server.server`, `monitor_service`, `process_monitor`) | `PASS` |
| HTTPS/TLS, localhost validation, leaf pin, `/api/health` | `PASS` |
| HUD load & authentication (`POST /api/auth/login`) | `PASS` |
| Unauthenticated access rejection (`401`) | `PASS` |
| CSRF enforcement (`403` without `X-CSRF-Token`) | `PASS` |
| Shield (`/api/shield/mode`) & Tasks (`/api/tasks`) endpoints (`200`) | `PASS` |
| Logout & post-logout authentication rejection (`200`, `401`) | `PASS` |
| Plain HTTP rejection (`http://localhost:3000`) | `PASS` |
| Browser page errors & `5xx` responses | Zero (`0` page errors, `0` `5xx`, `0` unexpected console errors) |
| Clean server shutdown & port 3000 release | `PASS` |

### Isolated Clean-Checkout Reproducibility Qualification (2026-12-08)

- Subsequent isolated clean-checkout verification (`0dc353e82ba7e707d16649f779f5d33286e5a48f`, `task-88681`) produced two byte-for-byte identical `283`-entry builds (`SHA-256: 29466EA361678E53727568B9F01B5F41B7BE15DA7225BC90D94CC4A86F8E6E69`, `1,062,891` bytes).
- Compared against the preserved `NEXUS_standalone.zip` (`567BEFC9F32CBE74E0D163BF6BC9D2F89E70FC42FFE635E3191CC3B7FF4F8C99`), all `283` paths and entry ordering match with zero normalized content differences, but `211` text files differ in raw CRLF/LF line endings and ZIP `date_time` metadata differs. Cross-checkout byte-for-byte reproducibility is therefore **not** established.

---

## E. Secondary Archive Qualification

- **`NEXUS_app.zip`** (`C:\Users\balaj\AppData\Local\NEXUS_ARC01_RELEASE\20261208_1847\NEXUS_app.zip`) has the exact same size (`1,058,049` bytes) and SHA-256 (`567BEFC9F32CBE74E0D163BF6BC9D2F89E70FC42FFE635E3191CC3B7FF4F8C99`) as `NEXUS_standalone.zip` and is a byte-identical duplicate produced by `scripts/build_standalone_zip.py`.
- It has build-time archive-level validation (`validate_zip_archive`), but **no** separate extracted-package runtime verification. It is **not** independently designated as the primary release artifact.

---

## F. Source Baseline & Worktree Integrity

- `283/283` manifest paths are tracked in the authorized `HEAD` (`0dc353e82ba7e707d16649f779f5d33286e5a48f`).
- `146` unrelated dirty worktree entries remain untouched and excluded.
- Staged entries: `0` (zero).
- Default porcelain SHA-256 (pre-record-creation): `5e35afe706fcbc8a094546f027419f9012a23e04d0b0e52bd527757a5da89612`.
- Expanded `-uall` porcelain SHA-256 (pre-record-creation): `2cbfe8d9119580cab5907167927b35abdc2613b7b4f1282c00583f6a58a2d424`.
- The NEXUS `CurrentUser\Root` CA fingerprint remained unchanged (`4654E08F8E479B34657FAAF7A878E7DD09F018535FE32683224BD34725451904`).
- No source or Git mutation was performed during the fresh ARC-01 verification.
- **Post-Record Worktree Clarification (2026-12-08):** The `146` entries above reflect the pre-record-creation baseline. Later audits observed `148` default porcelain entries (`227` expanded `-uall`), reflecting the `146` unchanged unrelated entries plus the two authorized untracked documentation files (`audit_reports/final_release_gate/NEXUS_V1_FINAL_OWNER_RELEASE_GO_DECISION.md` and `docs/SPEC_V11_DB_01.md`). None of the `283` committed v1.0 release paths in `HEAD` are modified or staged.

---

## G. Accepted Limitations

The following documented limitations remain accepted within Windows Desktop-Local v1.0 scope and must not be represented as resolved or fully tested:

1. **WIN-03:** Clean-profile `[N]` CA-decline behavior remains unverified.
2. **First-time CA installation:** Interactive `certutil` installation remains unverified.
3. **Shield lifecycle:** Genuine OS/C-level pre-bootstrap thread-creation ambiguity and forcible owner termination remain fail-closed limitations.
4. **OD-P10-1:** Local CA bootstrap requires explicit consent and retains same-host trust limitations.
5. **OD-P10-2 / SEC-02:** Security response headers are deferred.
6. **OD-3:** External CORS origins are deferred; wildcard CORS is not authorized.
7. **OD-5:** Cheroot/production WSGI is deferred.
8. **AND-01:** Android companion and live-device verification are deferred.
9. **DB-01:** Clean-install SQLite initialization limitation is accepted; no silent reset or automatic migration.
10. **BRG-01:** Filesystem, POSIX flock, and Windows symlink limitations remain documented.
11. **API-01:** Shared middleware auth/CSRF evidence limitation remains documented.
12. **Diagnostics exclusions:** `ai_qa_agent.py` and `baseline_manager.py` remain excluded; `/api/diagnostics/*` is unavailable in the standalone package.

---

## H. Explicit Authorization Boundary

| Operation | Authorization |
|---|---|
| NEXUS Windows Desktop-Local v1.0 owner release approval | **GO** |
| Creation of this decision record | **Authorized** |
| Git staging | **Not authorized** |
| Git commit | **Not authorized** |
| Release tagging | **Not authorized** |
| Uploading | **Not authorized** |
| Publication | **Not authorized** |
| Distribution | **Not authorized** |
| Additional builds | **Not authorized** |
| Source implementation changes | **Not authorized** |

The owner's `GO` decision approves the defined release scope with accepted limitations. It does not automatically authorize any operational release activity.

**`NEXUS WINDOWS DESKTOP-LOCAL v1.0 — OWNER GO APPROVED WITH DOCUMENTED LIMITATIONS. TAGGING, UPLOADING, PUBLICATION, AND DISTRIBUTION REMAIN UNAUTHORIZED.`**
