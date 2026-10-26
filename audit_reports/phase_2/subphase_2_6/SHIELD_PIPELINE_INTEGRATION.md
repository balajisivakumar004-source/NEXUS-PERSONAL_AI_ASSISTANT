# NEXUS Shield Sub-Phase 2.6: End-to-End Pipeline Integration

## 1. Architectural Pipeline Overview
NEXUS Shield integrates an unbroken, deterministic defensive telemetry and decision-making pipeline across the Windows host environment, backend analytical microservices, and the futuristic Ultron HUD frontend.

```mermaid
flowchart TD
    Host["Windows Host Subsystems (Defender, Firewall, Processes, Startup, Services, Tasks, USB, Sessions)"] --> Ingestion["Host Monitors & Telemetry Ingestion"]
    Ingestion --> EventStore["Normalized SecurityEvent Store (SQLite)"]
    EventStore --> SignalEngine["Signal Detection Engine (12 Deterministic Rules)"]
    SignalEngine --> Correlation["Correlation Engine (Time-Window Clustering)"]
    Correlation --> ThreatScoring["Threat Scoring Engine (Level & Confidence Metrics)"]
    ThreatScoring --> AlertEngine["Alert Lifecycle & Deduplication Engine"]
    AlertEngine --> PolicyEngine["Defensive Policy Engine (Pre-authorized Rules)"]
    PolicyEngine --> ActionStore["Defensive Action Request Store"]
    ActionStore --> ChallengeMgr["Cryptographic Challenge Manager (Single-Use Tokens)"]
    ChallengeMgr --> OwnerAuth["Authenticated Owner Approval API (/api/shield/actions/:id/approve)"]
    OwnerAuth --> TOCTOU["TOCTOU Revalidation Pre-Execution Check"]
    TOCTOU --> Executor["ActionExecutor (Strict Dry-Run Simulation)"]
    Executor --> AuditLog["Tamper-Evident SHA-256 Audit Log"]
    
    EventStore --> AIContext["Evidence Retrieval & Security Context Manager"]
    ThreatScoring --> AIContext
    AIContext --> JarvisIntel["JARVIS-Style 4-Part Evidence Explanation Engine"]
    JarvisIntel --> HUD["Ultron HUD Frontend (Real-Time Reactive Feeds & Modals)"]
    ActionStore --> HUD
```

---

## 2. End-to-End Data Flow Mapping

### Step 1: Telemetry Collection & Normalization
- **Sources**: Windows Defender (`Get-MpComputerStatus`), Windows Firewall (`Get-NetFirewallProfile`), Running Processes (`psutil`), Startup entries (Registry `Run` keys & Startup folder), Windows Services (`psutil.win_service_iter`), Scheduled Tasks (`schtasks.exe`), USB Devices (WMI `Win32_PnPEntity`), and Interactive Logins (`psutil.users`).
- **Safeguards**:
  - Telemetry failures fail closed with explicit states (`UNAVAILABLE_DUE_TO_PERMISSIONS`, `COLLECTION_ERROR`).
  - Serial numbers are cryptographically redacted to non-reversible SHA-256 hashes (`id_hash`).
  - Registry-only observations are never elevated to authoritative protection status.

### Step 2: Signal Detection & Correlation
- Normalized `SecurityEvent` items are evaluated by the `SignalEngine` against 12 deterministic rules.
- Detected `SecuritySignal` items are clustered by `CorrelationEngine` within sliding time windows (default 15 minutes) grouped by subject fingerprint (`path`, `pid`, `device_id`).

### Step 3: Threat Scoring & Alert Lifecycle
- Aggregated threat scores (0–100) are mapped to levels: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`.
- Confidence levels (`LOW`, `MEDIUM`, `HIGH`) are derived from source count, corroborating evidence, and authoritative verification.
- Alerts transition through explicit states: `ACTIVE` → `ACKNOWLEDGED` → `RESOLVED` → `DISMISSED`.
- Identical alert keys are deduplicated to prevent notification storms.

### Step 4: Policy & Cryptographic HITL Approval Workflow
- When high-severity threats match configured policies (e.g. `policy_custom_scan`), an action is proposed.
- Human-in-the-loop owner approval requires a single-use cryptographic challenge token issued via `/api/shield/actions/:id/challenge`.
- The token binds: `action_id`, `action_type`, `target_id`, `session_hash`, and deterministic `evidence_hash`.
- Upon submission to `/api/shield/actions/:id/approve`, the token is verified in constant time and immediately consumed (burned).

### Step 5: Pre-Execution TOCTOU Revalidation
- Before dispatching to `ActionExecutor`, the target file or entity is re-validated on disk:
  - Verifies target file still exists.
  - Verifies current SHA-256 hash matches the detection hash.
  - If changed or deleted, the action transitions to `CANCELLED` with `"TARGET_CHANGED: Hash mismatch"`.

### Step 6: Defensive Action Execution (Dry-Run Mode)
- Executed strictly in `dry_run` mode.
- Records simulated outcomes and updates action status to `DRY_RUN_COMPLETED`.
- Every transition is logged to a tamper-evident audit log with chaining hashes.

---

## 3. Discovered Integration Gaps & Implemented Fixes
1. **Approval Challenge Session Resolution**:
   - *Issue*: `api_shield_action_challenge` attempted to retrieve `session.get("session_id")`, but the auth session table uses `session_hash` as its primary key, causing challenge requests to return 400.
   - *Fix*: Updated `server/server.py` to extract `session.get("session_id") or session.get("session_hash")`, establishing valid session binding.
2. **Action Filtering in Action Store**:
   - *Issue*: `list_actions(status="PENDING")` did not return actions with status `AWAITING_APPROVAL` or `PROPOSED`.
   - *Fix*: Standardized `list_actions` to query `status IN ('PENDING', 'PROPOSED', 'AWAITING_APPROVAL')` when filtering by `PENDING`.
3. **Challenge Token Evidence Binding**:
   - *Issue*: Empty evidence objects generated hash mismatches during challenge issuance.
   - *Fix*: Standardized `compute_evidence_hash` using canonical sorted JSON strings.
