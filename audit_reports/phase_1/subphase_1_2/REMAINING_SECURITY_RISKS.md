# NEXUS Sub-Phase 1.2: Remaining Security Risks & Technical Dependencies
**Audit & Remediation Phase:** Phase 1 | Sub-Phase 1.2
**Date:** October 2026
**Classification:** Risk Register & Future Phase Roadmap

---

## 1. Intentionally Deferred Items & Known Risks

In accordance with the strict change-control rules of Sub-Phase 1.2, the following risks were intentionally deferred and preserved to maintain functional compatibility until their dedicated implementation sub-phases.

---

### 1.1 Unauthenticated Legacy PC Control & Desktop Surveillance
- **Vulnerability:** Endpoints `/api/pc/action` (screenshot, sleep, volume) and `/api/pc/open-app` in `server/server.py` and `laptop_controller.py` remain accessible without authentication.
- **Why Deferred:** Sub-Phase 1.2 charter strictly forbids modifying or removing legacy PC control routes or changing existing HTTP contracts.
- **Remediation Phase:** Scheduled for **Sub-Phase 1.3: Attack Surface Reduction & PC Control Decommissioning**.
- **Mitigation:** The server runs locally on the host machine; do not expose port 3000 to untrusted networks.

---

### 1.2 Permissive CORS & Open Network Binding (`0.0.0.0`)
- **Vulnerability:** `server/server.py` binds to `0.0.0.0:3000` with `CORS(app)` allowing wildcard origins (`*`).
- **Why Deferred:** Port, bind host, and CORS changes were explicitly out of scope for Sub-Phase 1.2 to avoid disrupting any active testing workflows.
- **Remediation Phase:** Scheduled for **Sub-Phase 1.3: Ingress Network Hardening**.
- **Planned Fix:** Bind by default to loopback `127.0.0.1` and restrict CORS origins strictly to localhost origins.

---

### 1.3 Command Injection in Legacy PC Bridge (`server/pc_bridge.py`)
- **Vulnerability:** Unsanitized PID interpolation in `subprocess.run(f"taskkill /F /PID {pid}", shell=True)` on port 3001.
- **Why Deferred:** Bridge decommissioning is an architectural removal task reserved for Sub-Phase 1.3.
- **Remediation Phase:** Scheduled for **Sub-Phase 1.3: Dead Code Decommissioning**.

---

### 1.4 Companion App Dynamic Session Issuance
- **Vulnerability:** Neutralizing static fallback tokens in `auth_service.dart` stops un-paired mobile clients from masquerading as authenticated, but the backend pairing handshake (`server/sync_manager.py`) requires a modern dynamic session exchange.
- **Why Deferred:** Android integration is officially postponed. Redesigning backend pairing requires synchronized updates across mobile and backend APIs.
- **Remediation Phase:** Scheduled for **Sub-Phase 1.4: Client Authentication & Session Management**.

---

### 1.5 Historical Git Commits Containing Credentials
- **Vulnerability:** Early commit `0c96f9f` / `fd6a1d4` contains the legacy `test_nvidia.py` file with the hardcoded API key literal.
- **Why Deferred:** Rewriting Git history (`git-filter-repo` or `git rebase -i`) during an active implementation sub-phase violates rule against automated destructive git operations.
- **Action Required:**
  1. The project owner must execute key rotation per `CREDENTIAL_ROTATION_CHECKLIST.md`.
  2. If the repository is ever pushed to a public remote, run `git-filter-repo` to scrub historical blobs prior to pushing.

---

### 1.6 Plaintext Local Database Storage (Encryption at Rest)
- **Vulnerability:** SQLite databases in `data/` (`shield_events.db`, `shield_threats.db`, `shield_actions.db`, `nexus_memory.db`) are stored in plaintext on the local filesystem.
- **Why Deferred:** User path redaction is already applied to all collected events. Local database encryption (SQLCipher) is a Phase 2 hardening objective.
- **Planned Fix:** Implement transparent AES-256 SQLite encryption in Phase 2.

---

## 2. Hardening Roadmap & Phase Alignment

```mermaid
flowchart TD
    Sub11["Sub-Phase 1.1: Deep Audit & Baseline (COMPLETE)"] --> Sub12["Sub-Phase 1.2: Secrets & Packaging Protection (COMPLETE)"]
    Sub12 --> Sub13["Sub-Phase 1.3: Attack Surface Reduction & PC Control Decommissioning (NEXT)"]
    Sub13 --> Sub14["Sub-Phase 1.4: Authentication & Session Hardening"]
    Sub14 --> Phase2["Phase 2: Host Hardening & Encryption at Rest"]
```
