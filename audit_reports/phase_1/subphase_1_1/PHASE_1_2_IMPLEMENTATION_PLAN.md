# NEXUS Sub-Phase 1.2 Implementation & Remediation Plan
**Sub-Phase 1.1 Deliverable**
**Target Execution:** Sub-Phase 1.2 (Pending User Authorization)
**Focus:** Enterprise-Grade Hardening, Secrets Quarantine, and Attack Surface Elimination

---

## 1. Objectives & Scope of Sub-Phase 1.2

Sub-Phase 1.2 will implement targeted, reversible remediation steps to eliminate the critical vulnerabilities identified in Sub-Phase 1.1, while preserving all existing AI reasoning, research, document intelligence, memory, and NEXUS Shield defensive protection capabilities.

### In Scope
1. **Secrets Quarantine & Credential Hygiene:**
   - Exclude `.env` from all packaging scripts (`split_project_zips.py`, `build_standalone_zip.py`).
   - Remove hardcoded credentials from `test_nvidia.py`.
   - Transition Google Gemini API requests from URL query string parameters to HTTP headers in `ai/brain_manager.py`.
   - Provide explicit key rotation guidance for the user.
2. **Attack Surface Reduction & Network Hardening:**
   - Decommission and delete `server/pc_bridge.py` (resolving command injection VULN-03).
   - Deprecate unauthenticated generic PC control endpoints (`/api/pc/*`) in `server/server.py` and isolate `laptop_controller.py`.
   - Bind `server/server.py` by default to `127.0.0.1` (localhost loopback) instead of `0.0.0.0`.
   - Restrict Flask CORS origins from wildcard (`*`) to loopback origins (`localhost:3000`, `127.0.0.1:3000`).
3. **Defensive Endpoint Alignment:**
   - Ensure the Web HUD (`ultron_hud.html`) routes all system health queries exclusively to `/api/shield/*`.

### Out of Scope (Postponed Features)
- Voice Chat integration (postponed until final phase).
- Android ADB companion integration (postponed until final phase).
- Arbitrary system remote control features (permanently disallowed).

---

## 2. Step-by-Step Implementation Sequence

```mermaid
flowchart TD
    Step1["Step 1: Secrets Quarantine & Script Patching"] --> Step2["Step 2: Remove Hardcoded Key in test_nvidia.py"]
    Step2 --> Step3["Step 3: Secure Gemini Auth Headers in brain_manager.py"]
    Step3 --> Step4["Step 4: Decommission pc_bridge.py (Port 3001)"]
    Step4 --> Step5["Step 5: Deprecate /api/pc/* & Isolate laptop_controller.py"]
    Step5 --> Step6["Step 6: Network Hardening (127.0.0.1 & CORS restriction)"]
    Step6 --> Step7["Step 7: Full Regression Verification (120 Shield Tests + Core Chat)"]
```

---

### Step 1: Patch Packaging Scripts to Exclude Sensitive Files
- **Targets:** `scripts/split_project_zips.py`, `scripts/build_standalone_zip.py`, `scripts/update_zip.py`.
- **Action:** Add strict exclusion patterns preventing `.env`, `*.pem`, `*.key`, `*.db`, `token.json`, and credentials from being archived:
  ```python
  FORBIDDEN_PACKAGING_PATTERNS = {
      '.env', '.env.local', 'id_rsa', '*.pem', '*.key', '*.db', 'token.json'
  }
  ```
- **Verification:** Re-run archive scanner to confirm newly generated archives package `.env.example` instead of live secrets.
- **Rollback:** Revert git diff on scripts.

---

### Step 2: Remove Hardcoded API Key in Root Test Script
- **Target:** `test_nvidia.py`.
- **Action:** Replace hardcoded `API_KEY = "nvapi-..."` with environment lookup:
  ```python
  API_KEY = os.environ.get("NVIDIA_API_KEY", "")
  ```
- **Verification:** Verify script loads key from `.env` via `dotenv` without static literals.
- **Rollback:** Restore original script from backup.

---

### Step 3: Transition Gemini REST Calls to Secure Headers
- **Target:** `ai/brain_manager.py` (Line 447).
- **Action:** Remove `?key={api_key}` from the query URL. Pass key via HTTP request headers:
  ```python
  url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
  headers = {
      "Content-Type": "application/json",
      "x-goog-api-key": api_key
  }
  ```
- **Verification:** Execute `python scripts/benchmark_synthesis_models.py` or smoke test chat endpoint to confirm Gemini responses return successfully.
- **Rollback:** Revert `brain_manager.py` edits.

---

### Step 4: Decommission `server/pc_bridge.py`
- **Target:** `server/pc_bridge.py`.
- **Action:**
  1. Terminate any running process on port 3001.
  2. Remove or archive `server/pc_bridge.py`.
  3. Remove startup references to `pc_bridge` from any orchestration scripts.
- **Verification:** Confirm port 3001 is closed and no command injection vector remains.
- **Rollback:** Restore `server/pc_bridge.py` from repository history if required.

---

### Step 5: Deprecate `/api/pc/*` and Remove Insecure Surveillance
- **Target:** `server/server.py` and `laptop_controller.py`.
- **Action:**
  1. Remove or disable routes:
     - `POST /api/pc/action` (removes unauthenticated desktop screenshotting and power toggles).
     - `POST /api/pc/open-app` (removes arbitrary app execution).
     - `POST /api/pc/volume` and `POST /api/pc/media`.
  2. If client UI requires machine status, route queries to `/api/shield/status`.
  3. Quarantine `laptop_controller.py` into a deprecated archive folder or decommission it.
- **Verification:** Calling `POST /api/pc/action` returns HTTP 404 or 410 Gone. Desktop screenshots cannot be triggered via API.
- **Rollback:** Re-enable legacy routes if legacy UI compatibility temporarily requires it.

---

### Step 6: Ingress Network Hardening (Loopback Binding & CORS Restriction)
- **Target:** `server/server.py`.
- **Action:**
  1. Update `app.run()` to default to `host="127.0.0.1"`, with an optional environment variable `NEXUS_BIND_HOST` defaulting to `127.0.0.1`.
  2. Restrict CORS origins:
     ```python
     CORS(app, resources={r"/api/*": {"origins": ["http://localhost:3000", "http://127.0.0.1:3000"]}})
     ```
- **Verification:** Probe port 3000 from an external network interface to ensure connection refused. Verify local UI functions without CORS errors.
- **Rollback:** Reset bind to `0.0.0.0` if explicit remote pairing is authorized.

---

### Step 7: Comprehensive Regression Verification
- **Execution:**
  1. Run all 5 NEXUS Shield test suites:
     - `scripts/test_nexus_shield_phase1.py`
     - `scripts/test_nexus_shield_phase2.py`
     - `scripts/test_nexus_shield_phase3.py`
     - `scripts/test_nexus_shield_phase4.py`
     - `scripts/test_nexus_shield_phase5.py`
  2. Run Core Acceptance Suites:
     - `tests/test_memory_system_acceptance.py`
     - `tests/test_model_router_acceptance.py`
  3. Verify Web HUD loads at `http://127.0.0.1:3000/ultron_hud.html` and displays active Shield status.

---

## 3. Key Rotation Guidance for Project Owner

Because `.env` was packaged inside distributable zip files (`NEXUS_*.zip`) and credentials were committed in `test_nvidia.py`, the project owner should rotate the following API keys after Sub-Phase 1.2 is completed:
1. **Google AI Studio / Gemini API:** Revoke old key and issue new key at [Google AI Studio](https://aistudio.google.com/).
2. **NVIDIA NIM API:** Revoke old `nvapi-...` key and generate a fresh key on NVIDIA NGC console.
3. **Groq Cloud API:** Rotate key on Groq console.
4. **Serper & Tavily Search APIs:** Regenerate keys on respective search dashboards.
