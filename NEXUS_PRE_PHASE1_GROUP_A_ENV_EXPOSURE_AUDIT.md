# NEXUS — PRE-PHASE 1 GROUP A AUDIT REPORT
## .ENV CREDENTIAL EXPOSURE & RELEASE-PACKAGING SECURITY

**Date:** 2026-11-20T11:32:00+05:30  
**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Active Branch:** `rc1-readiness-assessment`  
**Current HEAD:** `3dc170d0f522e4af6116ad860e25968254f1eaf5`  
**Baseline Note:** Reference HEAD in audit prompt was `38cb9fc5...`. Current HEAD is `3dc170d...` (incorporating Group 4 NIM `b438549...` and Group 1 Guard `3dc170d...`).  
**Audit Execution Mode:** STRICT READ-ONLY FORENSIC VERIFICATION  

---

### 1. EXECUTIVE SUMMARY & FINDING STATUS

```text
================================================================================
FINDING STATUS: CONFIRMED (REAL WORKING-DIRECTORY CREDENTIALS IN UPLOADED ARCHIVE)
SECURITY SEVERITY: CRITICAL / IMMEDIATE OWNER ROTATION REQUIRED
GIT REPOSITORY STATUS: CLEAN (GIT-IGNORED, NEVER COMMITTED TO GIT HISTORY)
PACKAGING PIPELINE STATUS: CLEAN (OFFICIAL SCRIPTS FORBID & EXCLUDE .ENV)
================================================================================
```

A root `.env` file containing live, real-looking commercial API credentials currently resides on disk in the working repository. It was included in the uploaded project archive because the archive was created by compressing the filesystem folder directly rather than using Git archive or the project's official packaging scripts.

However, forensic Git verification proves that **`.env` is NOT tracked in Git and has NEVER been committed to the repository history**. Furthermore, the project's official release generators (`scripts/create_distribution_zip.py`, `scripts/build_standalone_zip.py`, and `packaging/release_manifest.json`) strictly forbid and exclude `.env`.

---

### 2. DETAILED FORENSIC VERIFICATION

| Verification Item | Result | Evidence / Diagnostic Command |
| :--- | :--- | :--- |
| **1. Root `.env` exists locally?** | **YES (CONFIRMED)** | `os.path.exists('.env') == True` (Size: 1,328 B, 26 populated/configured variables). |
| **2. Is `.env` Git-tracked?** | **NO (CLEAN)** | `git ls-files .env` returns exit code 0 and empty output. |
| **3. Is `.env` Git-ignored?** | **YES (PROTECTED)** | `git check-ignore -v .env` -> `.gitignore:11:*.env` (and `.gitignore:8:.env`). |
| **4. Does `.env.example` exist?** | **YES** | `os.path.exists('.env.example') == True` (Size: 3,463 B). |
| **5. Does `.env.example` contain safe placeholders?** | **YES (SAFE)** | All secrets use standard sanitized placeholders (e.g. `your_gemini_api_key_here`, `your_groq_api_key_here`). |
| **6. Does the application actually load `.env`?** | **YES (CONFIRMED)** | `server/database.py` executes `load_dotenv()` at top-level. `services/research/*_provider.py` and `scripts/*.py` invoke `load_dotenv()`. |
| **7. Are secrets in official release packaging?** | **NO (PROTECTED)** | `scripts/create_distribution_zip.py` explicitly lists `.env` in `FORBIDDEN_FILES` (lines 43-45) and prunes `f.startswith('.env') and f != '.env.example'` (lines 75-78). `NEXUS_Project.zip` contains 1,148 entries with only `.env.example`. |
| **8. Are there other sensitive files in distribution?** | **CLEAN** | `packaging/release_manifest.json` rules strictly forbid `*.key`, `*.pem`, `id_rsa*`, `data/auth/sessions.db*`, and `.env*`. |
| **9. Has `.env` ever been committed historically?** | **NO (CLEAN)** | `git log --all -- .env` returns empty. No commit in repository history ever tracked `.env`. |

---

### 3. CREDENTIAL CLASSIFICATION AUDIT (ZERO-LEAK SAFE ANALYSIS)

*In strict compliance with audit restrictions, no raw secret strings, keys, passwords, or tokens are displayed below.*

| Variable Name | Populated | Length | Format Signature / Provider Classification | Security Risk Level |
| :--- | :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` | **YES** | 53 chars | Commercial Google Cloud / AI Studio API Key | **CRITICAL** (Commercial API credit abuse) |
| `GEMINI_RESEARCH_API_KEY` | **YES** | 53 chars | Commercial Google Cloud / AI Studio API Key | **CRITICAL** (Commercial API credit abuse) |
| `NVIDIA_API_KEY` | **YES** | 70 chars | Commercial NVIDIA NIM API Key (`nvapi-...` prefix) | **CRITICAL** (High-compute model abuse) |
| `TAVILY_API_KEY` (Line 24) | **YES** | 58 chars | Commercial Tavily Search API Key (`tvly-...` prefix) | **HIGH** (Search quota depletion) |
| `TAVILY_API_KEY` (Line 27) | **YES** | 57 chars | Duplicate Tavily Key entry (`tvly-...` prefix) | **HIGH** (Search quota depletion) |
| `SERPER_API_KEY` | **YES** | 40 chars | Commercial Serper Google Search Key (40-hex) | **HIGH** (Search quota depletion) |
| `EXA_API_KEY` | **YES** | 36 chars | Commercial Exa Neural Search Key (UUID format) | **HIGH** (Search quota depletion) |
| `JINA_API_KEY` | **YES** | 65 chars | Commercial Jina Reader Key (`jina_...` prefix) | **HIGH** (Extraction quota depletion) |
| `XKIRO_API_KEY` | **YES** | 54 chars | Commercial xKiro Provider Key | **HIGH** (Deep research quota depletion) |
| `DATABASE_PASSWORD` | **YES** | 6 chars | Local Database Password (Numeric/Dev) | **MEDIUM** (Local service configuration) |
| `NEXUS_LOCAL_DEV_AUTH_BYPASS` | **YES** | 4 chars | Value: `true` (Local Development Auth Bypass) | **CRITICAL IF DEPLOYED** (Auth Bypass) |
| `PORT` | **YES** | 4 chars | Value: `3000` (Local Server Port) | **NONE** (Non-secret configuration) |
| `LLM_PROVIDER` | **YES** | 6 chars | Active Provider Selection (`gemini`) | **NONE** (Non-secret configuration) |
| `LLM_API_KEY` | **NO** | 0 chars | Empty placeholder | **NONE** |
| `ANTHROPIC_API_KEY` | **NO** | 0 chars | Empty placeholder | **NONE** |
| `OLLAMA_HOST` / `PORT` / `MODEL` | **YES** | Standard | Local Ollama configuration (`localhost:11434`) | **NONE** (Non-secret local config) |
| `SEARXNG_URL` | **YES** | 21 chars | Local SearXNG instance URL | **NONE** (Non-secret local config) |
| `FREE_ONLY_MODE` | **YES** | 4 chars | Boolean flag (`true`) | **NONE** (Non-secret configuration) |
| `DATABASE_HOST` / `PORT` / `NAME` | **YES** | Standard | Local Postgres/SQLite configuration | **NONE** (Non-secret configuration) |

---

### 4. ROOT CAUSE: WHY DID `.ENV` ENTER THE UPLOADED ZIP?

The investigation identified two completely separate archiving mechanisms:

1. **The Hardened NEXUS Packaging Pipeline (Clean & Safe):**
   - Implemented in `scripts/create_distribution_zip.py`, `scripts/build_standalone_zip.py`, and validated by `scripts/validate_release_manifest.py`.
   - Explicitly prunes `.git`, `.venv`, and every file matching `.env*` except `.env.example`.
   - Verified output `NEXUS_Project.zip` in the root contains 1,148 files and **0 sensitive `.env` files**.

2. **The Ad-hoc / Manual OS Folder Compression (The Exposure Route):**
   - When an engineer creates a project ZIP by right-clicking `C:\Users\balaj\Downloads\NEXUS_project` and selecting Windows "Compress to ZIP file" (or running generic `zip -r`), the archiving utility has no awareness of `.gitignore`.
   - Because `.env` is sitting in the root working directory as an untracked local file, the manual ZIP utility copies `.env` directly into the archive.
   - When that resulting archive is uploaded to shared drives, cloud storage, or external platforms, all working-tree secrets are inadvertently exposed.

---

### 5. SECURITY RISK ASSESSMENT

1. **Secret Disclosure & Financial Liability Risk (CRITICAL):**
   - 8 commercial search and LLM API keys (Gemini, NVIDIA NIM, Tavily, Serper, Exa, Jina, Xkiro) match production signatures. If the archive was uploaded to public or untrusted platforms, third parties could consume credits or incur billing charges.
2. **Authentication Bypass Risk (HIGH):**
   - `NEXUS_LOCAL_DEV_AUTH_BYPASS` is set to `true`. If this `.env` is accidentally copied into a staging or production container, all authentication gates would be bypassed by default.
3. **Repository Git History Exposure (ZERO):**
   - Git log verification confirms that `.env` has never been committed. The Git repository itself is completely clean of this secret history.

---

### 6. MANDATORY OWNER ACTIONS & REMEDIATION SEQUENCE

#### Immediate Owner Actions (Pre-Phase 1):
1. **Rotate Credentials in Provider Consoles:**
   - Revoke and regenerate API keys for:
     - Google AI Studio / Gemini (`GEMINI_API_KEY`, `GEMINI_RESEARCH_API_KEY`)
     - NVIDIA Developer Console (`NVIDIA_API_KEY`)
     - Tavily (`TAVILY_API_KEY`)
     - Serper (`SERPER_API_KEY`)
     - Exa (`EXA_API_KEY`)
     - Jina AI (`JINA_API_KEY`)
     - xKiro (`XKIRO_API_KEY`)
2. **Audit Uploaded Archive Distribution:**
   - Determine whether the uploaded ZIP was distributed publicly or stored in access-controlled environments.

#### Recommended Phase 1 Technical Remediation:
1. **Mandate Distribution Script Usage:**
   - Add a pre-packaging verification step or Git pre-commit hook that warns if `NEXUS_LOCAL_DEV_AUTH_BYPASS=true` is set.
2. **Sanitize Local `.env` Template:**
   - Ensure local `.env` values are kept in a local developer vault or documented in `.env.example`.
3. **Automated Manifest Validator:**
   - Integrate `scripts/validate_release_manifest.py` into automated test preflights.

---

### 7. VERIFICATION TESTS REQUIRED AFTER REMEDIATION

1. `tests/test_release_manifest.py`: Validates that distribution archives contain zero `.env` files.
2. `tests/test_startup_and_dependency_hardening.py`: Validates graceful degradation when `.env` is missing or keys are revoked.
3. `tests/test_local_dev_auth_bypass.py`: Validates that auth bypass is strictly rejected in production mode.
