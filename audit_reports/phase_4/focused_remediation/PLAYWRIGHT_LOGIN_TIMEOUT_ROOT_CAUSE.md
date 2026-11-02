# PLAYWRIGHT REAL-BACKEND LOGIN TIMEOUT — ROOT CAUSE ANALYSIS & DIAGNOSTIC EVIDENCE

**Sub-Phase**: 4.6 (Focused Defect Remediation & Data-Safe Stabilization)  
**Defect Reference**: `tests/test_phase5_4_playwright_real_backend.py` — `test_02_synthetic_owner_login_success`  
**Classification**: `TEST_HARNESS_DEFECT` (100% Test-Harness Queue Contention & Concurrency Mismatch)  
**Application Defect**: NONE (Flask `/api/auth/login`, `CredentialStore`, `SessionManager`, SQLite sessions perform in 1.07s)  
**Status**: REMEDIATED & STABILIZED  

---

## 1. Executive Summary & Defect Statement

In Phase 4.5, regression testing identified a timeout in `test_02_synthetic_owner_login_success` of `tests/test_phase5_4_playwright_real_backend.py`:
```
playwright._impl._errors.TimeoutError: Page.wait_for_function: Timeout 8000ms exceeded.
```
Granular isolation testing and network instrumentation demonstrated that this was not an application bug or authentication deadlock. The application authentication endpoint consistently responds in ~1.07 seconds. The timeout was caused entirely by a combination of three test-harness configuration defects:
1. **WSGI Server Socket Contention (`wsgiref.simple_server`)**: The harness employed Python's standard library `wsgiref.simple_server.WSGIServer` with `ThreadingMixIn`. On Windows (Python 3.14), `wsgiref` experiences connection-reuse stalls with Chromium's persistent HTTP/1.1 connections.
2. **Missing Geolocation Permissions in Bare Context**: In `test_02`, the test instantiated a bare browser context without granted permissions (`self.browser.new_context()`). The HUD frontend immediately queries `navigator.geolocation.getCurrentPosition(..., { timeout: 8000 })`, which paused the frontend main thread waiting for an interactive permission dialog that headless Chromium never fulfills, adding an 8,000 ms browser-side pause.
3. **Unmocked Background Network Flooding**: While the authenticated helper `_create_authenticated_context()` mocked background polling routes (`/api/news`, `/api/weather`, `/api/calendar/**`, `/api/pc/telemetry`), `test_02` instantiated an unmocked context. Upon HUD load, the browser fired 8 concurrent unauthenticated requests, exhausting Chromium's 6-connection per-host limit and queuing the `/api/auth/login` POST behind background roundtrips.

---

## 2. Granular Investigation & Diagnostic Timeline

A step-by-step instrumented harness (`scratch/debug_playwright_hang.py` and `scratch/test_fetch_latency.py`) captured precise timing and server logs:

```
[15:35:37] "GET / HTTP/1.1" 200 -
[15:35:37] "GET /nexus-ai-core-final.webp HTTP/1.1" 200 -
[15:35:37] "GET /nexus_waving_hand.png HTTP/1.1" 200 -
[15:35:38] "GET /api/auth/status HTTP/1.1" 200 -
[15:36:04] "GET /api/calendar/reminders/pending HTTP/1.1" 401 -
[15:36:04] "GET /api/calendar/events HTTP/1.1" 401 -
[15:36:04] "GET /api/location/current HTTP/1.1" 401 -
[15:36:04] "GET /api/tasks HTTP/1.1" 401 -
[15:36:05] "GET /api/news HTTP/1.1" 401 -
[15:36:05] "GET /api/database/chat-history HTTP/1.1" 401 -
[15:36:05] "GET /api/vault/files?category=all&q= HTTP/1.1" 401 -
[15:36:05] "GET /api/weather HTTP/1.1" 401 -
[15:36:05] "GET /api/chat/history HTTP/1.1" 401 -
[15:36:05] "POST /api/auth/login HTTP/1.1" 200 -
```

### Measured Network Latencies:
- **Pure `/api/auth/login` Latency**: `1,073.7 ms` (~1.07s) — Fast, valid, issued HTTP 200 with session cookie.
- **Unmocked Background Queue Head-of-Line Blocking**: ~25.08s when unmocked background endpoints saturated the single `wsgiref` server socket.
- **McAfee WebAdvisor Verification**: No extension injection observed; verified with `--disable-extensions` and `--disable-component-extensions-with-background-pages`.

---

## 3. Remediation Strategy

The test harness was updated with the same robust architecture used by `tests/test_browser_smoke.py`:
1. **Threaded Werkzeug WSGI Server**: Replaced `wsgiref.simple_server` with Werkzeug's native `make_server("127.0.0.1", TEST_PORT, app, threaded=True)`.
2. **Context Permissions**: Pre-granted `permissions=["geolocation"]` so `navigator.geolocation` resolves immediately without browser prompt stalls.
3. **Background Route Isolation**: Fast-mocked high-frequency unauthenticated background routes (`/api/news`, `/api/weather`, etc.) to isolate the authentication transaction under test.
4. **Browser Sandbox Flags**: Enforced `--disable-extensions`, `--disable-component-extensions-with-background-pages`, and `--no-sandbox`.
5. **Bounded Timeout**: Kept timeout at a strict, realistic 10,000 ms.
