# PRE-RELEASE SAFETY VERIFICATION — REPORT 6
## HISTORICAL CLOUD PROVIDER CALL FORENSICS & ENDURANCE SOAK TRACE

**Review Board**: Independent Production-Readiness Security Engineering and Verification Team  
**Evaluation Scope**: Forensic Analysis of the Phase 4.5 Endurance Soak Timeout and Outbound Network Traffic  
**Date**: November 2, 2026  
**Status**: INDEPENDENTLY CONFIRMED — ACTUAL OUTBOUND CLOUD LLM CALL OCCURRED  

---

### 1. Executive Summary

During Phase 4.5, Report 13 (`RESOURCE_PERFORMANCE_AND_ENDURANCE.md`) recorded a 15-minute continuous soak test spanning 83 requests (905.33 seconds), in which 1 request timed out (1.2% error rate). The timeout was attributed in Phase 4.6 to an upstream cloud LLM time-to-first-byte (TTFB) delay exceeding 18 seconds.

The verification team conducted deep technical forensics into the exact script that generated these numbers: `scratch/run_bounded_soak.py` and its output artifact `scratch/bounded_soak_results.json`.

The investigation reveals that **an actual, live outbound network call was made across the public internet to external cloud LLM providers** during that test.

---

### 2. Forensic Code Trace: `scratch/run_bounded_soak.py`

Inspection of `scratch/run_bounded_soak.py` revealed the following execution chain:

1. **Test Server Startup (Lines 34–57)**:
   ```python
   os.environ["NEXUS_TEST_MODE"] = "1"
   ...
   from server.server import app
   server = make_server("127.0.0.1", TEST_PORT, app, threaded=True)
   server_thread = threading.Thread(target=server.serve_forever, daemon=True)
   server_thread.start()
   ```
   - **Crucial Finding**: The test author spawned an in-process server using the production `app` but **completely omitted mocking for `brain_manager` and `provider_manager`**.

2. **Workload Dispatch (Lines 69–75)**:
   ```python
   workload = [
       {"message": "What is 7 * 8?"},
       {"message": "What is the speed of light?"},
       {"message": "Status report query"},
       {"message": "What is 100 / 4?"},
       {"message": "Explain recursion simply"},
   ]
   ```
   - Request 1 (`7 * 8`): Resolved locally via intent regex calculation.
   - Request 2 (`speed of light`): Handled via instant factual reply.
   - Request 3 (`Status report`): Handled via local diagnostics.
   - Request 4 (`100 / 4`): Resolved locally via math calculation.
   - **Request 5 (`Explain recursion simply`)**: Bypassed all instant regex and local filters, routing directly into `BrainManager.generate_chat_response()`.

3. **Routing into Live Providers**:
   - `BrainManager.generate_chat_response()` invoked `model_router.execute_with_fallback()`.
   - `model_router` classified the query as `GENERAL_CHAT` with priority list `["gemini", "nvidia", "groq", "openrouter", "ollama"]`.
   - `provider_manager` initialized `GeminiProvider` and `NvidiaProvider`.
   - Because `core/providers/manager.py` did not check `NEXUS_TEST_MODE` in `_load_env_file()`, production API keys from the workspace `.env` were actively loaded.
   - `prov_obj.is_available()` evaluated to `True` for `gemini` and `nvidia`.
   - `gemini_provider.generate()` opened an outbound HTTPS connection to `https://generativelanguage.googleapis.com/v1beta/models/...`.

4. **Socket Timeout & Error Registration**:
   - In `run_bounded_soak.py` line 96: `with urllib.request.urlopen(req, timeout=15) as resp:`.
   - During the first cycle (requests 1–5), the external Google Gemini API call experienced upstream latency exceeding the 15-second client socket budget.
   - The socket timed out, raising an exception caught at line 101: `error_count += 1`.
   - In `scratch/bounded_soak_results.json`, sample 1 records:
     `{"elapsed_sec": 69.3, "requests": 6, "errors": 1, ...}`.

---

### 3. Secondary Corroborating Forensic Evidence

During our execution of `tests/test_phase5_2_provider_failure_matrix.py`, live telemetry logs captured:
```
[NEXUS LOG] [LLM_SYNTHESIS_EXCEPTION] provider=gemini, status=failover, latency=0.00ms
[AI] NVIDIA NIM: failed HTTP 404 (1.36s)
[NEXUS LOG] [LLM_SYNTHESIS_FAILED] provider=nvidia, status=failover, latency=1385.00ms
[NEXUS LOG] [LLM_SYNTHESIS] provider=groq, status=success, latency=0.00ms
```
- In `test_02_primary_provider_timeout`, the author patched `gemini` and `groq` but omitted `nvidia`.
- When `gemini` timed out, `model_router` fell back to `nvidia` and made an **actual live outbound HTTPS call** to `https://integrate.api.nvidia.com/v1/chat/completions`, which failed with HTTP 404 after 1.36 seconds before falling back to `groq`.

---

### 4. Technical Conclusion

The forensic analysis confirms beyond any doubt:
1. Automated test runs in Phase 4.5 and Phase 5.2 were **not network-isolated by default**.
2. Whenever test harnesses had incomplete mocks, requests fell through to live cloud LLM APIs.
3. The Phase 4.5 soak timeout was an authentic cloud latency spike on an un-mocked live API call over the public internet.
