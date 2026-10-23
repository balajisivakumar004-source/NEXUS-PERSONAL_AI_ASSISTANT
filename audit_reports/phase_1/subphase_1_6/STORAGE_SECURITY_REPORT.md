# NEXUS Phase 1 — Sub-Phase 1.6: Storage Security & Access Control Report

**Assessment Date:** October 23, 2026  
**Auditor / Team:** Principal Application Security Architect, Windows Security Engineer  
**Status:** COMPLETED & VERIFIED  

---

## 1. Vulnerability Findings Prior to Sub-Phase 1.6

### Critical Defect: Unauthenticated Static File Exposure of Private Storage
- **Mechanism:** Flask's `serve_static` catch-all route `@app.route('/<path:filename>')` in `server/server.py` mapped directly to the repository root directory (`..`). While it previously checked for `data/auth` and `data/vault`, it did not restrict general access to the `data/` directory or server source files.
- **Impact:** Any unauthenticated HTTP client querying `http://127.0.0.1:3000/data/conversations.json`, `http://127.0.0.1:3000/data/nexus_memory.json`, `http://127.0.0.1:3000/data/documents/...`, or `http://127.0.0.1:3000/server/server.py` received HTTP 200 OK and downloaded the entire private user dataset or server source code.

---

## 2. Implemented Defense-in-Depth Remediations

### A. Global Pre-Routing Filter (`server/server.py:enforce_security_and_auth`)
A strict pre-routing filter intercepts all incoming requests before static handlers:
- **Protected Storage Prefixes:** Blocks requests where normalized path begins with or matches:
  `data`, `server`, `core`, `ai`, `scripts`, `tests`, `audit_reports`, `services`, `backups`, `task_router`, `research_agent`, `.env`, `.git`, `.vscode`, `.gemini`.
- **Sensitive File Extensions:** Blocks requests ending in:
  `.py`, `.pyc`, `.pyo`, `.db`, `.sqlite`, `.sqlite3`, `.wal`, `.shm`, `.json`, `.log`, `.key`, `.pem`, `.cert`, `.pfx`, `.docx`, `.pdf`, `.bak`, `.tmp`.
- **Traversal Defense:** Rejects path traversal tokens (`..`), encoded variants, and credential markers (`bootstrap_token`, `user_credentials`) with `403 Forbidden`.

### B. Hardened Static Catch-All Handler (`server/server.py:serve_static`)
- Restricted static file serving strictly to allowed web assets:
  - Allowed extensions: `.html`, `.css`, `.js`, `.mjs`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.svg`, `.webp`, `.ico`, `.woff`, `.woff2`, `.ttf`, `.otf`, `.eot`, `.mp3`, `.wav`, `.glb`.
  - Rejects any normalized path targeting backend source directories or user data stores.
  - Ensures legitimate UI assets (e.g. `ultron_hud.html`, `jarvis_ui.html`, orb textures) remain fully functional.

### C. Windows Filesystem ACLs
- Verified that `data/`, `data/auth/`, and `backups/` directories inherit strict Windows Access Control Lists:
  - `NT AUTHORITY\SYSTEM`: FullControl
  - `BUILTIN\Administrators`: FullControl
  - Local Owner (`LAPTOP-V3U20HUC\balaj`): FullControl
  - Inherited permissions exclude `Users`, `Everyone`, and unauthorized service accounts.

### D. Parameterized SQL Queries & Safe Query Construction
- Audited `core/system_protection/`, `core/vault_service.py`, `server/scheduler.py`, `server/db_chat.py`, and `server/db_session.py`.
- All SQLite queries utilize parameterized placeholders (`?`), and PostgreSQL queries utilize `%s` placeholders.
- Zero instances of string formatting (`f"SELECT ... {input}"`) or unescaped user inputs were detected in SQL operations.

---

## 3. Verification Summary

| Test Case | Target Path / Request | Expected Result | Observed Result | Status |
|---|---|---|---|---|
| Private Conversation Access | `GET /data/conversations.json` | 403 Forbidden | 403 Forbidden | PASS |
| Private Memory Access | `GET /data/nexus_memory.json` | 403 Forbidden | 403 Forbidden | PASS |
| Private Document Index Access | `GET /data/documents/index.json` | 403 Forbidden | 403 Forbidden | PASS |
| Server Source Access | `GET /server/server.py` | 403 Forbidden | 403 Forbidden | PASS |
| Core Source Access | `GET /core/auth/credential_store.py`| 403 Forbidden | 403 Forbidden | PASS |
| Environment File Access | `GET /.env` | 403 Forbidden | 403 Forbidden | PASS |
| Path Traversal Attempt | `GET /..%2f.env` | 403 / 400 | 403 Forbidden | PASS |
| Frontend HUD Access | `GET /ultron_hud.html` | 200 OK | 200 OK | PASS |
