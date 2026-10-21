# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.3
## AUDIT REPORT 4: LEGACY PC BRIDGE CONTAINMENT & COMMAND INJECTION REMEDIATION

**Document ID:** NEXUS-SEC-P1-SP13-004  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.3 — Backend Network Security  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Executive Summary

`server/pc_bridge.py` is a standalone HTTP service designed to assist legacy automation tasks by listening on TCP port 3001. During Phase 1.1 audit inspection, three severe vulnerabilities were identified in this service:
1. **Public Network Binding:** Bound to `0.0.0.0:3001`, exposing it to all network interfaces.
2. **Command Injection Vector in `/kill-process`:** Process termination was implemented using string formatting passed into `cmd.exe`:
   ```python
   # Vulnerable implementation:
   subprocess.run(f'taskkill /F /PID {pid}', shell=True)
   ```
   An attacker could supply shell metacharacters (e.g., `1234 & calc.exe`) in the PID parameter to execute arbitrary OS commands.
3. **Wildcard CORS Headers:** Allowed arbitrary web applications to invoke endpoints via `Access-Control-Allow-Origin: *`.
4. **Unauthenticated Mutating Actions:** Any HTTP client could terminate processes without authentication.

---

### 2. Remediation Architecture

In Sub-Phase 1.3, complete defensive containment was applied to `server/pc_bridge.py`:

#### 1. Loopback Binding
The default listening address was changed from `0.0.0.0` to `127.0.0.1`:
```python
server = HTTPServer(('127.0.0.1', 3001), PCBridgeHandler)
```

#### 2. Command Injection Elimination & Parameter Validation
The vulnerable `shell=True` subprocess call was completely removed. Strict integer parsing was introduced:
```python
try:
    numeric_pid = int(pid)
    # HARDENING (Sub-Phase 1.3): Prevent shell injection by using argument list and shell=False
    result = subprocess.run(
        ['taskkill', '/F', '/PID', str(numeric_pid)],
        capture_output=True,
        text=True,
        shell=False,
        timeout=10
    )
except ValueError:
    self._send_response({'error': 'Invalid PID format; integer required'}, 400)
    return
```

#### 3. CORS Policy Restriction
The wildcard origin header was eliminated. The handler now validates the request `Origin` and only echoes allowed loopback origins (`localhost`, `127.0.0.1`):
```python
origin = self.headers.get('Origin', '')
if any(origin.startswith(o) for o in ['http://localhost:', 'http://127.0.0.1:']):
    self.send_header('Access-Control-Allow-Origin', origin)
```

#### 4. Authentication Gate on Mutating POST Endpoints
An authorization check was instituted on `do_POST`. Unauthenticated requests to mutating actions fail closed with HTTP 403 Forbidden:
```python
auth_header = self.headers.get('Authorization', '')
bridge_secret = os.environ.get('NEXUS_BRIDGE_SECRET', '')

if not bridge_secret or auth_header != f"Bearer {bridge_secret}":
    self._send_response({
        'error': 'Forbidden: Bridge authentication required',
        'contained': True
    }, 403)
    return
```

#### 5. Startup Decoupling (`Launch_NEXUS_App.bat`)
`Launch_NEXUS_App.bat` was updated to comment out automatic background spawning of `pc_bridge.py`, preventing unwanted attack surface expansion upon application startup.

---

### 3. Verification Results

| Test Case | Method | Request Payload | Response Code | Result |
| :--- | :--- | :--- | :--- | :--- |
| **Command Injection Attempt** | POST `/kill-process` | `{"pid": "1234 & calc.exe"}` | **403 / 400** | Injection prevented. |
| **Unauthenticated POST** | POST `/kill-process` | `{"pid": 1234}` (no Auth) | **403 Forbidden** | Fail-closed enforced. |
| **CORS Verification** | OPTIONS `/` | `Origin: https://evil.com` | **No Allow-Origin** | Untrusted origin blocked. |
| **Binding Verification** | TCP Listen | `127.0.0.1:3001` | **Loopback Only** | External interface blocked. |
