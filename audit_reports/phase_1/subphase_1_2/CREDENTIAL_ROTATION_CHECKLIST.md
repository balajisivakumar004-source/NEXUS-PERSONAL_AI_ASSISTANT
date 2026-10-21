# NEXUS Sub-Phase 1.2: Credential Rotation Policy & Owner Checklist
**Audit & Remediation Phase:** Phase 1 | Sub-Phase 1.2
**Date:** October 2026
**Target Audience:** Project Owner / Administrator
**Classification:** Operational Security Procedure — ROTATION MANDATORY

---

## 1. Overview & Exposure Context

Because live credentials were packaged in historical distribution archives and committed in an earlier git commit of `test_nvidia.py`, the following third-party credentials must be considered **exposed**.

Even though code and packaging workflows are now secure, external provider keys remain active on third-party servers until revoked by the account owner.

---

## 2. Step-by-Step Provider Rotation Checklist

### [ ] 1. Google Gemini API Key (`GEMINI_API_KEY`)
- **Portal:** [Google AI Studio — API Keys](https://aistudio.google.com/app/apikey)
- **Actions:**
  1. Locate the existing API key matching `AIzaSy...`.
  2. Click **Create API Key** to generate a fresh key.
  3. Delete / Revoke the old compromised key.
  4. Update `.env` locally:
     ```bash
     GEMINI_API_KEY=<new_key_here>
     ```
  5. Test connection without leaking key:
     ```powershell
     python -c "import os; from dotenv import load_dotenv; load_dotenv(); from ai.brain_manager import BrainManager; bm = BrainManager(); print('Gemini Test Success:', bool(bm.get_gemini_api_key()))"
     ```

---

### [ ] 2. NVIDIA NIM API Key (`NVIDIA_API_KEY`)
- **Portal:** [NVIDIA Build Console](https://build.nvidia.com/)
- **Actions:**
  1. Locate the key matching prefix `nvapi-Z9Va...`.
  2. Click **Generate API Key** or **Revoke**.
  3. Invalidate the old key immediately.
  4. Update `.env` locally:
     ```bash
     NVIDIA_API_KEY=<new_key_here>
     ```
  5. Verify via sanitized test script:
     ```powershell
     python test_nvidia.py
     ```

---

### [ ] 3. Groq Cloud API Key (`GROQ_API_KEY`)
- **Portal:** [Groq Cloud Console](https://console.groq.com/keys)
- **Actions:**
  1. Revoke the existing `gsk_...` key.
  2. Create a new key labeled `NEXUS-Production-Hardened`.
  3. Update `.env` locally:
     ```bash
     GROQ_API_KEY=<new_key_here>
     ```

---

### [ ] 4. Serper.dev Google Search API Key (`SERPER_API_KEY`)
- **Portal:** [Serper Dashboard](https://serper.dev/dashboard)
- **Actions:**
  1. Regenerate your Serper API key.
  2. Update `.env` locally:
     ```bash
     SERPER_API_KEY=<new_key_here>
     ```

---

### [ ] 5. Tavily Search API Key (`TAVILY_API_KEY`)
- **Portal:** [Tavily Dashboard](https://app.tavily.com/home)
- **Actions:**
  1. Revoke key starting with `tvly-...`.
  2. Generate a replacement key and paste into `.env`:
     ```bash
     TAVILY_API_KEY=<new_key_here>
     ```

---

### [ ] 6. Jina Reader API Key (`JINA_API_KEY`)
- **Portal:** [Jina AI Portal](https://jina.ai/)
- **Actions:**
  1. Revoke the existing `jina_...` key.
  2. Generate new key and update `.env`:
     ```bash
     JINA_API_KEY=<new_key_here>
     ```

---

## 3. Post-Rotation Verification & Safeguards

1. **Verify No Commits Contain `.env`:**
   Run `git status` and `git diff` to ensure your `.env` is ignored and untracked.
2. **Never Paste Keys in Terminal Chat:**
   Always edit `.env` locally using a text editor (e.g. Notepad / VS Code).
3. **Verify Git History Hygiene:**
   Historical commits `0c96f9f` and `fd6a1d4` should not be pushed to any public GitHub/GitLab repository without Git history filtering (e.g., `git-filter-repo` or BFG Repo-Cleaner).
