# NEXUS AI ASSISTANT — SECURITY AUDIT REPORT
## SUB-PHASE 1.8: ATTACK SURFACE INVENTORY

---

### 1. Ingress & Transport Layer Surface
- **Binding Address**: `127.0.0.1` (TCP loopback only).
- **Service Port**: Default TCP `3000` (configurable via `PORT` environment variable).
- **Protocol**: HTTP/1.1 via Flask / Werkzeug WSGI server.
- **Exposure Level**: Isolated host-internal loopback. Network interface binding on `0.0.0.0` is strictly prohibited and guarded by startup pre-flight checks.
- **DNS Rebinding Attack Surface**:
  - Malicious external web applications attempting to issue requests via `http://attacker.com:3000` or `http://rebinder.evil.com:3000` to hijack the local loopback server.
  - Defense: Host header inspection in `enforce_security_and_auth()` rejects any request whose `Host` header is not `127.0.0.1:3000` or `localhost:3000` with HTTP 400.

---

### 2. HTTP Route Surface Breakdown
NEXUS exposes **169 registered URL rules** across several functional categories:
1. **Public Authentication Endpoints (7 routes)**:
   - `/`, `/login`, `/api/auth/status`, `/api/auth/login`, `/api/auth/first_run`, `/api/auth/setup`, `/api/health`.
   - Access: Unauthenticated allowed. Rate-limited and validated.
2. **Authenticated Core Assistant & Brain Endpoints (24 routes)**:
   - `/api/chat`, `/api/chat/stop`, `/api/chat/clear`, `/api/history`, `/api/memories`, `/api/models`, `/api/research`, `/api/tavily/*`, etc.
   - Access: Requires valid `nexus_session` cookie or `Authorization: Bearer <token>`.
3. **Document Intelligence & Vault Endpoints (11 routes)**:
   - `/api/upload`, `/api/document/query`, `/api/document/process`, `/api/document/list`, etc.
   - Access: Session authenticated; enforces filename sanitization (`secure_filename`) and file type allowlists.
4. **NEXUS Shield Telemetry & Defenses (58 routes)**:
   - `/api/shield/status`, `/api/shield/health`, `/api/shield/events`, `/api/shield/threats`, `/api/shield/actions/*`, etc.
   - Access: Session authenticated; read-only telemetry by default; mutating actions gated behind explicit Owner approvals.
5. **Decommissioned PC Control Endpoints (14 routes)**:
   - `/api/pc/action`, `/api/pc/open_app`, `/api/pc/screenshot`, `/api/pc/status`, etc.
   - Access: Permanently rejected with HTTP 403 / 410. Handlers return explicit decommissioned JSON errors.
6. **Maps, Calendar & Extension Endpoints (55 routes)**:
   - `/api/maps/*`, `/api/schedule/*`, static UI files, and utility routes.
   - Access: Session authenticated; scoped to local user data.

---

### 3. File System & Storage Surface
- **SQLite Databases**:
  - `data/nexus_shield.db`: Shield events, threat assessments, action ledgers, and SHA-256 hash chains.
  - `data/users.db`: User credentials, PBKDF2 password hashes, and salt records.
- **PostgreSQL Database**:
  - `nexus_db` on `127.0.0.1:5432`: Relational conversation message storage.
- **Flat File JSON Stores**:
  - `data/conversations.json`: Active conversation threads and workspace states.
  - `data/schedule.json`: Scheduled tasks and reminders.
- **Local File Upload Vault**:
  - `data/vault/`: Ingested PDF, DOCX, TXT documents processed for RAG document intelligence.

---

### 4. Third-Party External Integrations Surface
- **LLM API Gateways**:
  - Google Gemini API (`https://generativelanguage.googleapis.com`)
  - Groq API (`https://api.groq.com`)
  - NVIDIA NIM (`https://integrate.api.nvidia.com`)
  - OpenRouter API (`https://openrouter.ai`)
  - Ollama Local Service (`http://127.0.0.1:11434`)
- **Search API Gateways**:
  - Tavily Search API (`https://api.tavily.com`)
  - Serper API (`https://google.serper.dev`)
  - DuckDuckGo / Brave HTML Scrapers (HTTP GET)
- **Credential Protection**:
  - All keys loaded exclusively from `.env` via `core.config.config_loader`.
  - Keys masked in memory, logs, and audit outputs using `mask_credential` (prefix + `****` + suffix).
