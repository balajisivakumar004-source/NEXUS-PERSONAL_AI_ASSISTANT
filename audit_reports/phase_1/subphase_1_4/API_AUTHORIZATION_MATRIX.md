# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.4
## AUDIT REPORT 4: API AUTHORIZATION & SENSITIVITY CLASSIFICATION MATRIX

**Document ID:** NEXUS-SEC-P1-SP14-004  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.4 — Secure Authentication, Authorization & Session Management  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Classification Methodology

Endpoints in `server/server.py` are categorized into five distinct security classes:
1. **`PUBLIC` (6 routes):** Non-sensitive static assets and public health/auth state checks.
2. **`DISABLED_LEGACY` (7 routes):** Legacy PC Control and Phone endpoints permanently failed-closed (HTTP 403).
3. **`AUTHENTICATED_READ` (75 routes):** Private read operations (telemetry, chat history, research cache, news, calendar). Requires valid session.
4. **`AUTHENTICATED_WRITE` (74 routes):** State-changing operations (chat dispatch, task creation, file uploads, settings). Requires valid session + CSRF token for cookies.
5. **`SECURITY_ADMIN` (16 routes):** Elevated security posture control (Shield policy management, defensive action approval/rejection, suppression rules). Requires `ADMIN` role + CSRF token.

---

### 2. Comprehensive Route Authorization Matrix

| METHOD | PATH | CALLER | DATA SENSITIVITY | SIDE EFFECTS | REQUIRED AUTHENTICATION | REQUIRED AUTHORIZATION | CSRF REQUIREMENT |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **GET** | `/` | Web Browser | Non-sensitive UI Shell | None | Public | None | No |
| **GET** | `/<path:filename>` | Web Browser | Static assets (CSS/JS/PNG) | None | Public | None | No |
| **GET** | `/api/health` | Watchdog / Monitor | System Status (UP/DOWN) | None | Public | None | No |
| **GET** | `/api/status` | Watchdog / Monitor | Status Ping | None | Public | None | No |
| **GET** | `/api/auth/status` | Web HUD | Auth State & Config | None | Public | None | No |
| **POST** | `/api/auth/setup` | Web HUD (First-Run) | Bootstrap Token & Password | Enrolls Owner Credentials | Public (Gated by Token) | None | Rate Limited |
| **POST** | `/api/auth/login` | Web HUD / API User | User Credentials | Establishes Session Cookie | Public | None | Rate Limited |
| **POST** | `/api/auth/logout` | Web HUD | Session Token | Revokes Current Session | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **POST** | `/api/auth/revoke-all` | Web HUD / Admin CLI | Session Tokens | Revokes All User Sessions | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **GET** | `/api/pc/telemetry` | Web HUD Gauges | CPU, RAM, Storage Metrics | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/pc/status` | Web HUD | Hostname, OS info | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/pc/apps` | Web HUD | Installed software list | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/pc/processes` | Web HUD | Running process table | None | Session / Bearer | USER / ADMIN | No |
| **POST** | `/api/pc/action` | Legacy UI button | Surveillance / OS command | **Blocked (403)** | **Disabled Legacy** | Contained | No |
| **POST** | `/api/pc/open-app` | Legacy UI button | Arbitrary app execution | **Blocked (403)** | **Disabled Legacy** | Contained | No |
| **POST** | `/api/phone/*` | Deferred Android app | Remote device control | **Blocked (403)** | **Disabled Legacy** | Contained | No |
| **POST** | `/api/chat` | Web HUD Chat Bar | Private LLM Query | Generates AI response & logs memory | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **GET** | `/api/chat/history` | Web HUD Chat History | Conversational memory | None | Session / Bearer | USER / ADMIN | No |
| **POST** | `/api/chat/clear` | Web HUD Chat UI | Conversation state | Deletes active conversation memory | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **POST** | `/api/research/fast` | Web HUD Fast Search | Query & Synthesis | Executes search & model routing | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **POST** | `/api/research` | Web HUD Deep Research | Deep Search query | Initiates deep research worker | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **POST** | `/api/vault/upload` | Web HUD Vault Drop | Uploaded document bytes | Writes encrypted file to vault | Session / Bearer | USER / ADMIN | Yes (for cookie) |
| **GET** | `/api/vault/files` | Web HUD Vault List | Private document index | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/vault/files/<id>/content`| Web HUD Vault Reader| Document text content | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/status` | Web HUD Shield Tab | Posture state & score | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/defender` | Web HUD Shield Tab | Windows Defender status | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/firewall` | Web HUD Shield Tab | Windows Firewall status | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/health` | Web HUD Shield Tab | Security Health evaluation | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/events` | Web HUD Shield Tab | Security Event Ledger | None | Session / Bearer | USER / ADMIN | No |
| **GET** | `/api/shield/threats/active`| Web HUD Threats | Correlated active threats | None | Session / Bearer | USER / ADMIN | No |
| **POST** | `/api/shield/policies/<id>/enable` | Web HUD Policy Manager | Policy configuration | Enables defensive policy rule | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/policies/<id>/disable`| Web HUD Policy Manager | Policy configuration | Disables defensive policy rule | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/policies/<id>/mode` | Web HUD Policy Manager | Policy execution mode | Sets DRY_RUN / LIVE mode | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/actions/<id>/approve`| Web HUD Shield Alert | Action proposal | Triggers defensive provider action | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/actions/<id>/reject` | Web HUD Shield Alert | Action proposal | Rejects defensive proposal | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/trust/suppress` | Web HUD False Positives| Path/item hash | Suppresses threat signals | Session / Bearer | **ADMIN** | Yes (for cookie) |
| **POST** | `/api/shield/mode` | Web HUD Global Mode | Autonomous defense mode | Switches Shield operating mode | Session / Bearer | **ADMIN** | Yes (for cookie) |
