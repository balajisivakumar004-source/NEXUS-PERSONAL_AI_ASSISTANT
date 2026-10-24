# NEXUS AI ASSISTANT — SECURITY AUDIT REPORT
## SUB-PHASE 1.8: FLASK NETWORK SECURITY AUDIT

---

### 1. Ingress & Binding Lockdown
- **Network Interface**: Flask strictly binds to loopback `127.0.0.1` (`localhost`).
- **Binding Safeguard**: Pre-flight checks verify `HOST != '0.0.0.0'`. If configured with `0.0.0.0` or a public interface, startup is halted with a fatal configuration error.

---

### 2. DNS Rebinding Protections
- **Vulnerability Mechanism**: External websites could trick a user's browser into resolving `evil.com` to `127.0.0.1`, bypassing Same-Origin Policy and issuing authenticated API calls to NEXUS.
- **Remediation**: `server/server.py` inspects the HTTP `Host` header on every incoming request in `enforce_security_and_auth()`:
  - Allowed Hosts: `127.0.0.1:3000`, `127.0.0.1`, `localhost:3000`, `localhost`.
  - Rejection Action: Any request bearing an unapproved Host header (e.g. `Host: attacker.com`, `Host: evil-rebind.net`) is immediately rejected with **HTTP 400 Bad Request**.

---

### 3. Cross-Site Request Forgery (CSRF) Defenses
- **Origin & Referer Validation**:
  - Mutating HTTP methods (`POST`, `PUT`, `DELETE`, `PATCH`) must originate from `http://127.0.0.1:3000` or `http://localhost:3000`.
  - External origins (e.g. `Origin: https://malicious-site.com`) are rejected with **HTTP 403 Forbidden**.
- **CSRF Token Header**:
  - State-modifying requests require a matching `X-CSRF-Token` header or valid CSRF session parameter.

---

### 4. Denial of Service (DoS) & Payload Boundary Controls
- **Max Content Length**:
  - `app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024` (**16 MB**).
  - Configured `@app.errorhandler(413)` returns clean JSON `{ "status": "error", "message": "Payload exceeds maximum allowed size (16MB)." }`.
  - Pre-body streaming validation in `enforce_security_and_auth()` inspects `request.content_length` before reading large request bodies into memory.
- **Slowloris / Request Timeout Mitigation**:
  - Socket timeouts tuned to 10s connect / 20s read.

---

### 5. Path Traversal & File System Gating
- **Static File Serving**:
  - Static files are served exclusively through `werkzeug.security.safe_join()`.
  - Path traversal sequences (`../`, `..\`, `%2e%2e`) are blocked before disk access.
- **Sensitive Path Blacklist**:
  - Regex filtering in `server.py` blocks requests targeting `.env`, `.git`, `.db`, `users.db`, `server.py`, or any hidden file with **HTTP 403 Forbidden**.
