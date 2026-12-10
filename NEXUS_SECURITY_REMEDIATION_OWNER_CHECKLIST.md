# NEXUS — SECURITY REMEDIATION STEP 1: OWNER CHECKLIST
## EXPOSED API CREDENTIAL ROTATION & ARCHIVE DISTRIBUTION CONTAINMENT

**Date:** 2026-11-20T11:52:00+05:30  
**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Active Branch:** `rc1-readiness-assessment`  
**Known HEAD:** `3dc170d0f522e4af6116ad860e25968254f1eaf5`  
**Execution Policy:** STRICT ZERO SECRET DISCLOSURE | OWNER-GUIDED ONLY  

---

> [!CAUTION]
> **CRITICAL SECURITY NOTICE FOR THE REPOSITORY OWNER:**
> - **DO NOT paste any replacement API keys or secret values into this chat.**
> - **DO NOT transmit credentials to any external chat, assistant, or public forum.**
> - All provider-console credential revocations, reissuances, and local `.env` updates must be performed **personally by the owner** in their local text editor and web browser.

---

### GROUP A — PROVIDER CREDENTIAL ROTATION CHECKLIST

Forensic analysis of the working `.env` file confirmed that **8 distinct commercial API credentials** were present in the uploaded archive. Follow the step-by-step instructions below in each provider console.

---

#### 1. Google AI Studio / Gemini API Keys

*Forensic Analysis:* Two separate, **distinct** Google Gemini API keys are populated in `.env` (Line 22 and Line 32). Both keys are exposed and require independent revocation.

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` | Line 22 (Length: 53) | **EXPOSED** | Revoke in console; generate replacement. |
| `GEMINI_RESEARCH_API_KEY` | Line 32 (Length: 53) | **EXPOSED (DISTINCT)** | Revoke in console; generate replacement (or reuse primary if permitted). |

- **Console URL:** [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)
- **Rotation Procedure:**
  1. Navigate to the Google AI Studio **API Keys** management dashboard.
  2. Locate the existing active keys corresponding to these projects.
  3. Click **Create API Key** to generate replacement key(s).
  4. Copy the new key(s) directly into your local password manager or staging scratchpad.
  5. Delete or revoke the old key entries by clicking the trash/revoke icon next to each previous key.
  6. Update Line 22 (`GEMINI_API_KEY=...`) and Line 32 (`GEMINI_RESEARCH_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `GEMINI_API_KEY` revoked in Google AI Studio
  - [ ] Old `GEMINI_RESEARCH_API_KEY` revoked in Google AI Studio
  - [ ] New replacement keys generated and updated in local `.env`

---

#### 2. NVIDIA Developer Portal (NVIDIA NIM)

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `NVIDIA_API_KEY` | Line 26 (Length: 70, `nvapi-...`) | **EXPOSED** | Revoke in NVIDIA console; generate replacement. |

- **Console URL:** [https://build.nvidia.com/](https://build.nvidia.com/) (or [https://org.ngc.nvidia.com/](https://org.ngc.nvidia.com/))
- **Rotation Procedure:**
  1. Sign in to the NVIDIA API Catalog / NGC dashboard.
  2. Select your profile or API Keys settings.
  3. Generate a new API Key with NVIDIA NIM inference permissions.
  4. Immediately revoke / delete the previous key matching the `nvapi-...` prefix.
  5. Update Line 26 (`NVIDIA_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `NVIDIA_API_KEY` revoked in NVIDIA console
  - [ ] New replacement key generated and updated in local `.env`

---

#### 3. Tavily Search API Keys

*Forensic Analysis:* Two entries named `TAVILY_API_KEY` exist in `.env` (Line 24 and Line 27). **They contain TWO DISTINCT CREDENTIALS** (Length 58 vs. Length 57, both `tvly-...`). At runtime, Line 27 overrides Line 24, but **BOTH keys are exposed** in the file on disk.

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `TAVILY_API_KEY` (Entry 1) | Line 24 (Length: 58, `tvly-...`) | **EXPOSED (DISTINCT)** | Revoke in Tavily dashboard. |
| `TAVILY_API_KEY` (Entry 2) | Line 27 (Length: 57, `tvly-...`) | **EXPOSED (DISTINCT)** | Revoke in Tavily dashboard; generate one single replacement. |

- **Console URL:** [https://app.tavily.com/home](https://app.tavily.com/home)
- **Rotation Procedure:**
  1. Log into your Tavily account dashboard.
  2. Go to **API Keys**.
  3. Create a new active Tavily API key.
  4. Delete / revoke BOTH previously created Tavily API keys.
  5. In local `.env`, remove the redundant duplicate line (Line 27) and update Line 24 with your single valid replacement:
     ```text
     TAVILY_API_KEY=<your_new_key>
     ```

- **Owner Confirmation:**
  - [ ] Both old `TAVILY_API_KEY` entries revoked in Tavily dashboard
  - [ ] Single new replacement key generated and updated in local `.env`
  - [ ] Duplicate line removed from local `.env`

---

#### 4. Serper (Google Search API)

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `SERPER_API_KEY` | Line 28 (Length: 40, hex) | **EXPOSED** | Regenerate in Serper dashboard. |

- **Console URL:** [https://serper.dev/api-key](https://serper.dev/api-key)
- **Rotation Procedure:**
  1. Log into your Serper dashboard.
  2. Under the API Key tab, click **Regenerate Key** or create a new key.
  3. Ensure the previous key is invalidated immediately.
  4. Update Line 28 (`SERPER_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `SERPER_API_KEY` regenerated/revoked in Serper dashboard
  - [ ] New replacement key updated in local `.env`

---

#### 5. Exa AI (Neural Search API)

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `EXA_API_KEY` | Line 30 (Length: 36, UUID) | **EXPOSED** | Revoke in Exa dashboard; generate replacement. |

- **Console URL:** [https://dashboard.exa.ai/api-keys](https://dashboard.exa.ai/api-keys)
- **Rotation Procedure:**
  1. Log into your Exa.ai developer dashboard.
  2. Go to **API Keys**.
  3. Create a new key.
  4. Revoke / delete the exposed key.
  5. Update Line 30 (`EXA_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `EXA_API_KEY` revoked in Exa dashboard
  - [ ] New replacement key updated in local `.env`

---

#### 6. Jina AI (Reader / Embeddings API)

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `JINA_API_KEY` | Line 31 (Length: 65, `jina_...`) | **EXPOSED** | Regenerate key in Jina Reader console. |

- **Console URL:** [https://jina.ai/reader/](https://jina.ai/reader/) (or [https://cloud.jina.ai/](https://cloud.jina.ai/))
- **Rotation Procedure:**
  1. Log into Jina AI console / Reader settings.
  2. Regenerate your Reader API key.
  3. Invalidate the previous token matching `jina_...`.
  4. Update Line 31 (`JINA_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `JINA_API_KEY` revoked in Jina console
  - [ ] New replacement key updated in local `.env`

---

#### 7. xKiro (Deep Research Engine API)

| Key Variable | `.env` Location | Status | Action Required |
| :--- | :--- | :--- | :--- |
| `XKIRO_API_KEY` | Line 29 (Length: 54) | **EXPOSED** | Revoke and regenerate in xKiro portal. |

- **Console URL:** xKiro developer / provider portal
- **Rotation Procedure:**
  1. Sign in to your xKiro service account.
  2. Navigate to API Credentials.
  3. Regenerate your xKiro integration key.
  4. Update Line 29 (`XKIRO_API_KEY=...`) in your local `.env`.

- **Owner Confirmation:**
  - [ ] Old `XKIRO_API_KEY` revoked in xKiro portal
  - [ ] New replacement key updated in local `.env`

---

### GROUP B — LOCAL ENVIRONMENT FILE PROTECTION

When editing `C:\Users\balaj\Downloads\NEXUS_project\.env`:

1. **Use a Local Text Editor:** Open `.env` directly in VS Code, Notepad++, or your preferred local editor.
2. **Preserve Variable Names Exactly:** Keep variable names verbatim (e.g. `GEMINI_API_KEY=`, `TAVILY_API_KEY=`) so that `core/` and `services/` modules continue loading them without modification.
3. **Preserve Non-Secret Configuration:**
   - Do NOT modify `PORT=3000`
   - Do NOT modify `OLLAMA_HOST=127.0.0.1`, `OLLAMA_PORT=11434`, `OLLAMA_MODEL=llama3.2:latest`
   - Do NOT modify `FREE_ONLY_MODE=true`
   - Do NOT modify `SEARXNG_URL=http://localhost:8080/`
4. **Audit Authentication Bypass Flag:**
   - Notice that Line 11 is currently set to:
     ```text
     NEXUS_LOCAL_DEV_AUTH_BYPASS=true
     ```
   - This flag is strictly guarded by `core/auth/dev_bypass.py` to fail closed in production, but if you wish to enforce standard login credentials even in local development, change it to `false`.
5. **Never Commit `.env`:** Keep `.env` strictly untracked. Git will continue to ignore it via `.gitignore:8` and `.gitignore:11`.

---

### GROUP C — ARCHIVE DISTRIBUTION REVIEW CHECKLIST

To accurately determine the exposure scope of the manually compressed archive that contained `.env`, please complete the following verification:

| Distribution Channel | Check Question | Owner Status / Findings |
| :--- | :--- | :--- |
| **1. Public GitHub / GitLab** | Was the project ZIP or any repository copy pushed to a public remote or attached to a GitHub Release? | `[ ] NO` / `[ ] YES` |
| **2. Cloud Storage Links** | Was the archive uploaded to Google Drive, Dropbox, OneDrive, or similar cloud storage with public/shared link access? | `[ ] NO` / `[ ] YES` |
| **3. Chat & Messaging** | Was the archive attached or sent via Discord, Slack, Telegram, WhatsApp, or Teams? | `[ ] NO` / `[ ] YES` |
| **4. Email Attachments** | Was the archive attached to external emails? | `[ ] NO` / `[ ] YES` |
| **5. AI / Third-Party Services** | Was the archive uploaded to third-party web tools or shared coding assistants? | `[ ] NO` / `[ ] YES` |

*If the archive was shared on any external channel, assume the keys were compromised immediately upon upload and verify that old keys have been completely revoked in all provider consoles.*

---

### OUTSTANDING SECURITY RISKS AFTER STEP 1

1. **Residual Active Old Keys (CRITICAL until revoked):** Any provider key not yet revoked in the provider dashboard can be used by anyone who accessed the uploaded archive.
2. **Local Machine Security (LOW):** As long as `.env` remains on your local disk with restricted permissions and is excluded from packaging, local risk is normal for a development environment.
3. **Packaging Discipline (CONTAINED):** Moving forward, always create distribution archives using:
   ```powershell
   python scripts/create_distribution_zip.py
   ```
   Never use Windows Explorer right-click compression on the project root folder.

---

### OWNER FINAL CONFIRMATION STATEMENT

Once you have completed all rotations, please reply in chat with:

> **"All 8 commercial provider credentials have been rotated and revoked in their provider consoles, local .env has been updated, and archive distribution has been reviewed."**
