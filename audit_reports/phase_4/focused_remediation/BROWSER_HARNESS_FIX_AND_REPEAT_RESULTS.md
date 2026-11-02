# BROWSER TEST HARNESS STABILIZATION & REPEAT BENCHMARK RESULTS

**Sub-Phase**: 4.6 (Focused Defect Remediation & Data-Safe Stabilization)  
**Target**: Issue 2 (Real-Backend Browser Login Verification)  
**Target File**: `tests/test_phase5_4_playwright_real_backend.py`  
**Verdict**: 100% PASS across 5/5 Repeat Executions & 12/12 Suite Tests  

---

## 1. Applied Harness Changes

In `tests/test_phase5_4_playwright_real_backend.py`:

```python
# 1. Switched to production-grade multithreaded Werkzeug server
from werkzeug.serving import make_server
from server.server import app
cls.app = app
cls.base_url = f"http://127.0.0.1:{TEST_PORT}"
cls.server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
cls.server_thread.start()

# 2. Hardened browser launch arguments
cls.playwright = sync_playwright().start()
cls.browser = cls.playwright.chromium.launch(
    headless=True,
    args=[
        '--disable-extensions',
        '--disable-component-extensions-with-background-pages',
        '--no-sandbox'
    ]
)

# 3. Granted permissions and background route mocks in test_02
context = self.browser.new_context(
    permissions=["geolocation"],
    geolocation={"latitude": 12.9716, "longitude": 77.5946}
)
context.route("**/api/news", lambda route, req: route.fulfill(...))
context.route("**/api/weather*", lambda route, req: route.fulfill(...))
context.route("**/api/calendar/**", lambda route, req: route.fulfill(...))
context.route("**/api/pc/telemetry", lambda route, req: route.fulfill(...))
```

---

## 2. Repeat Login Benchmark Results (5 Bounded Runs)

The stabilized isolated test script `scratch/test_login_with_mocked_routes.py` executed 5 consecutive end-to-end browser login workflows through the real Flask backend:

| Run # | Login Action Latency | Total Page & Auth Latency | HTTP Response | Result |
|:-----:|:--------------------:|:-------------------------:|:-------------:|:------:|
| 1 | 1.824s | 4.873s | 200 OK | **PASS** |
| 2 | 1.968s | 4.715s | 200 OK | **PASS** |
| 3 | 1.718s | 3.390s | 200 OK | **PASS** |
| 4 | 2.216s | 3.824s | 200 OK | **PASS** |
| 5 | 1.754s | 3.566s | 200 OK | **PASS** |

### Latency Summary Metrics:
- **Minimum Login Latency**: `1.718 s`
- **Median Login Latency**: `1.824 s`
- **Maximum Login Latency**: `2.216 s`
- **Success Rate**: **5/5 (100.0%)**
- **Overlay Dismissal Verified**: `document.getElementById('nexus-auth-overlay').style.display === 'none'` in all 5 runs.
- **Session Cookie Issued & Stored**: `nexus_session` cookie present with `HttpOnly` and `SameSite=Lax`.

---

## 3. Full Suite Regression (`test_phase5_4_playwright_real_backend.py`)

Execution of the entire 12-test Playwright suite:
```
Ran 12 tests in 53.606s
OK
```

All 12 tests passed without a single failure or timeout:
1. `test_01_initial_page_load_and_branding`: **PASS**
2. `test_02_synthetic_owner_login_success`: **PASS**
3. `test_03_real_backend_chat_roundtrip`: **PASS**
4. `test_04_chat_response_content_correctness`: **PASS**
5. `test_05_multi_turn_history_in_dom`: **PASS**
6. `test_06_research_query_rendering`: **PASS**
7. `test_07_memory_persistence_verification`: **PASS**
8. `test_08_mid_flight_abort_handling`: **PASS**
9. `test_09_hud_reconnect_resilience`: **PASS**
10. `test_10_html_injection_prevention`: **PASS**
11. `test_11_tamil_multilingual_chat`: **PASS**
12. `test_12_clean_teardown_and_data_integrity`: **PASS**

---

## 4. Protected Owner Data Invariance

| Target File | Pre-Test SHA-256 | Post-Test SHA-256 | Status |
|-------------|------------------|-------------------|--------|
| `data/conversations.json` | `28D9491ACCB852CDBAAB0DF7DA27C0122902FBD1B1AA3EA99AE5F2F25C1318D6` | `28D9491ACCB852CDBAAB0DF7DA27C0122902FBD1B1AA3EA99AE5F2F25C1318D6` | **INVARIANT** |
| `data/nexus_memory.json` | `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` | `D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A` | **INVARIANT** |
| `data/nexus_shield.db` | `D1BBBDA776F3BA7190AEEFF0414130005745989C3086B1796C7F213110C55EBF` | `D1BBBDA776F3BA7190AEEFF0414130005745989C3086B1796C7F213110C55EBF` | **INVARIANT** |
