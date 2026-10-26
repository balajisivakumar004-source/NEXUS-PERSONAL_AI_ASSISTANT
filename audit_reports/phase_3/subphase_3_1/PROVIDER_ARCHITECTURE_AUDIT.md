# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.1
## MULTI-PROVIDER ARCHITECTURE & RELIABILITY AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_1/PROVIDER_ARCHITECTURE_AUDIT.md`  
**Audit Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.1: Architecture Audit & Gap Analysis  
**Engineering Team:** Multi-Provider AI Reliability Specialist, LLM Orchestration Engineer, AI Security & Privacy Engineer  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

NEXUS employs a multi-provider AI ecosystem designed to maximize availability, minimize response latency, and protect against third-party outages or rate limits. The provider infrastructure is governed by `core/routing/model_router.py` and implemented across `core/providers/`.

This audit assesses the five active LLM providers (Gemini, NVIDIA, Groq, OpenRouter, Ollama), search providers, their error handling, circuit breaker policies, model identifiers, timeout budgets, and privacy protections.

---

## 2. Comprehensive Provider Evaluation Matrix

| Provider | Transport & Invocation | Configured Model Identifiers | Timeout Budget | Circuit Breaker & Health Tracking | Retry & Backoff | Streaming Status | Health / Availability Check |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Gemini** | Google GenAI SDK / REST v1beta | `gemini-1.5-flash` (default), `gemini-1.5-pro` | 15.0s connect / read | `ProviderHealthManager` (consecutive failures threshold: 3, cooldown: 60s) | Single retry on transient network errors; no backoff | Supported in provider; disabled in HUD sync route | `is_available()` checks `GEMINI_API_KEY` presence and ping |
| **NVIDIA NIM** | OpenAI-compatible REST API | `meta/llama-3.1-70b-instruct`, `mistralai/mixtral-8x22b-instruct` | 20.0s connect / read | Tracked via error rate and failure counts; cooldown: 60s | Immediate fallback without internal retry | REST non-streaming | `is_available()` validates `NVIDIA_API_KEY` |
| **Groq Cloud** | Groq Python SDK / REST API | `llama-3.3-70b-versatile`, `mixtral-8x7b-32768` | 12.0s connect / read | Tracked via health manager; circuit trips on repeated 429s | 1 immediate retry before tripping circuit | Supported in SDK; non-streaming in sync route | `is_available()` validates `GROQ_API_KEY` |
| **OpenRouter** | OpenAI-compatible REST API | `anthropic/claude-3.5-sonnet`, `deepseek/deepseek-chat` | 25.0s connect / read | Circuit breaker trips on HTTP 402 (quota) or 429 | Single attempt -> fallback | REST non-streaming | `is_available()` validates `OPENROUTER_API_KEY` |
| **Ollama (Local)** | Local HTTP REST (`localhost:11434`) | `llama3:8b`, `mistral:latest`, `phi3:mini` | 30.0s connect / read | Circuit trips immediately if local port connection refused | No retry on connection failure | REST non-streaming | `is_available()` verifies socket connectivity to 11434 |
| **DeepSeek (Direct)**| None (Routed through OpenRouter) | N/A (Direct integration absent) | N/A | N/A | N/A | N/A | Direct API key not supported in provider manager |

---

## 3. Provider-by-Provider Deep Dive

### 3.1 Google Gemini Provider (`core/providers/gemini_provider.py`)
- **Authentication & Secrets:** Reads `GEMINI_API_KEY` via `os.environ`. Properly omits the raw key from logs and masks it in diagnostic outputs (`key[:4] + '...' + key[-4:]`).
- **Model Catalog Audit:** Currently pins `gemini-1.5-flash` as primary workhorse.
  - *Observation:* Google released Gemini 2.0 Flash (`gemini-2.0-flash`), which offers substantially faster time-to-first-token and improved reasoning capabilities. The current catalog lacks official configuration for Gemini 2.0.
- **Error Handling:** Maps Google `GoogleAPIError`, `ResourceExhausted` (429), and `DeadlineExceeded` (504). On 429, marks provider as temporarily degraded and triggers failover.
- **Defects / Limitations:** Uses heuristic string matching in some exception paths (`"quota exceeded"` in `str(e)`) rather than checking numeric gRPC/HTTP status codes exclusively.

### 3.2 NVIDIA NIM Provider (`core/providers/nvidia_provider.py`)
- **Authentication:** Reads `NVIDIA_API_KEY` and sets authorization header `Bearer <key>`.
- **Model Catalog Audit:** Pins `meta/llama-3.1-70b-instruct`.
  - *Observation:* Llama 3.3 70B Instruct (`meta/llama-3.3-70b-instruct`) has superseded Llama 3.1 70B, delivering 405B-class performance at 70B speeds. The configuration has not yet been modernized to offer Llama 3.3.
- **Timeout & Retries:** Strict 20-second timeout budget prevents server worker threads from blocking on long generations.
- **Failover:** Returns cleanly on 401 (invalid key), 403 (unauthorized model), 429 (rate limit), and 503 (NIM capacity full), passing control to the fallback provider.

### 3.3 Groq Provider (`core/providers/groq_provider.py`)
- **Authentication:** Reads `GROQ_API_KEY`.
- **Latency Performance:** Fastest inference provider in the cluster (~250-400 ms time-to-first-token).
- **Model Catalog Audit:** Configured with `llama-3.3-70b-versatile` and `mixtral-8x7b-32768`.
- **Rate-Limit Vulnerability:** Groq's free and developer tiers enforce strict Tokens-Per-Minute (TPM) limits. When large conversation contexts are submitted, Groq frequently throws 429.
  - *Mitigation in place:* Circuit breaker detects 429 and enters 60-second cooldown, routing subsequent queries to Gemini or NVIDIA.

### 3.4 OpenRouter Provider (`core/providers/openrouter_provider.py`)
- **Role:** High-capability fallback and multi-model gateway.
- **Models:** Supports Claude 3.5 Sonnet and DeepSeek Chat.
- **Defect / Limitation:** Lacks per-model token tracking; HTTP 402 (Insufficient Credits) is caught as a generic API error rather than triggering a permanent provider disablement for the session.

### 3.5 Ollama Local Offline Provider (`core/providers/ollama_provider.py`)
- **Role:** True offline fallback when internet connectivity is lost or all cloud providers fail.
- **Latency & Hardware Dependency:** Dependent on local GPU/CPU. When running on low-spec client machines without CUDA, responses can take 15-25 seconds.
- **Safety:** Offline provider guarantees zero outbound data transmission, making it the safest option for strictly air-gapped environments.

---

## 4. Multi-Provider Fallback Routing Architecture

The fallback chain is orchestrated by `ModelRouter` in `core/routing/model_router.py`:

```mermaid
flowchart TD
    A["Incoming Task (e.g., general_chat)"] --> B{"ModelRouter:<br>Select Primary Provider"}
    B -->|"Primary: Gemini"| C["Execute Gemini"]
    C -->|Success 200| D["Return Generated Response"]
    C -->|Timeout / 429 / 5xx| E["ProviderHealthManager:<br>Record Failure & Trip Cooldown"]
    E --> F{"Fallback Eligible?"}
    F -->|Yes: Groq / NVIDIA| G["Execute Fallback Provider"]
    G -->|Success 200| D
    G -->|Fail| H{"Next Fallback: OpenRouter"}
    H -->|Success 200| D
    H -->|Fail| I{"Next Fallback: Local Ollama"}
    I -->|Success 200| D
    I -->|Fail / Offline| J["BrainManager._offline_fallback()<br>Deterministic Safe Apology"]
```

### Health Tracking & Circuit Breaker Logic (`ProviderHealthManager`)
- **Failure Threshold:** 3 consecutive failures transitions the provider state from `HEALTHY` to `DEGRADED` or `UNAVAILABLE`.
- **Cooldown Window:** 60.0 seconds. During this window, the provider is excluded from candidate selection, eliminating retry storms and redundant latency penalties.
- **Auto-Recovery:** After the cooldown expires, a single probe request is allowed. If successful, state reverts to `HEALTHY`.

---

## 5. Security & Privacy Safeguards in Providers

1. **Zero Secret Leakage in Logs:**
   - Raw API keys are never written to `server.log`, standard out, or exception traces.
   - Exceptions are caught and sanitized before logging: `logger.error("Provider %s failed: %s", provider_name, type(e).__name__)`.
2. **Prompt Data Masking:**
   - Provider request payloads do not log user prompts if they exceed 100 characters or contain sensitive identifiers.
3. **Cancellation Isolation:**
   - If a request is canceled via `/api/chat/cancel`, the server stops waiting for the LLM response. However, active HTTP socket connections to external providers currently complete on the server side because requests do not use cancellable session adapters.

---

## 6. Provider Audit Verdict & Gap Summary

| Area | Status | Criticality | Required Phase 3 Improvement |
| :--- | :--- | :--- | :--- |
| **Model Freshness** | Outdated Model IDs | P1 | Add Gemini 2.0 Flash and NVIDIA Llama 3.3 70B to provider registries. |
| **DeepSeek Integration** | Missing Direct API | P2 | Implement direct `DeepSeekProvider` with official endpoint support. |
| **Cancellation Propagation** | Incomplete | P1 | Propagate request cancellation tokens to terminate open HTTP socket streams. |
| **Quota Error Granularity** | Coarse (String Matching) | P2 | Transition from regex/string parsing to structured HTTP/gRPC status codes. |
| **Streaming Support** | Backend sync only | P2 | Enable end-to-end token streaming from providers to the HUD frontend. |
