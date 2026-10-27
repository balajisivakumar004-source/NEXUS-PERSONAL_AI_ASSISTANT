# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.2
## AUDIT REPORT: BACKEND & HUD CHAT LIFECYCLE CONTRACT

**Document ID:** `audit_reports/phase_3/subphase_3_2/BACKEND_HUD_LIFECYCLE.md`  
**Sub-Phase:** 3.2 — AI Runtime Reliability, Multi-Provider Validation, Dynamic Context Budgeting & Request Cancellation Hardening  
**Target Architecture:** Flask Chat API (`server/server.py`), HUD Client Contract (`static/ultron_hud.html`), Engine Orchestration (`core/ultron_core.py`, `ai/brain_manager.py`)  
**Status:** COMPLETE & VERIFIED  

---

### 1. EXECUTIVE SUMMARY

In Sub-Phase 3.2, the contract between the NEXUS HUD frontend and the Flask backend was audited and hardened to support deterministic request identity, cooperative request cancellation, per-session turn serialization, and atomic state transitions.

Prior to Sub-Phase 3.2, client requests lacked an explicit request identifier tracked across engine subsystems. If a user interrupted a query in the HUD, there was no guaranteed server-side mechanism to abort pending provider fallback chains or suppress asynchronous database persistence. This resulted in phantom assistant replies appearing in the conversation transcript after the user had requested an abort.

Sub-Phase 3.2 establishes an explicit, bi-directional lifecycle contract with stable UUID request identification, cross-session cancellation prevention, and clean HUD state transitions.

---

### 2. HUD TO BACKEND API CONTRACT SPECIFICATION

#### 2.1 Endpoint: `/api/chat` (POST)
- **Role:** Primary multi-turn conversational ingestion endpoint.
- **Authentication:** Requires valid session authentication (`nexus_session` cookie / token matching owner credentials). Unauthenticated requests return `401 Unauthorized`.
- **Request Headers:**
  - `Content-Type: application/json`
  - `X-Session-ID` / Cookie: `nexus_session`
- **Request Payload Schema:**
  ```json
  {
    "message": "User query string (non-empty)",
    "request_id": "req-uuid-v4 (optional from client; generated server-side if missing)",
    "context": {
      "mode": "chat | research | system",
      "model_override": "optional_model_name"
    }
  }
  ```
- **Response Payloads:**
  - **Success (`200 OK`):**
    ```json
    {
      "status": "success",
      "response": "Synthesized AI response prose",
      "model": "gemini | groq | nvidia | ollama",
      "request_id": "req-uuid-v4",
      "latency_seconds": 1.24,
      "metadata": {
        "tokens_estimated": 420,
        "history_turns_included": 14
      }
    }
    ```
  - **Canceled by User (`200 OK` or `499 Client Closed Request`):**
    ```json
    {
      "status": "canceled",
      "message": "Request req-uuid-v4 was canceled by the user.",
      "request_id": "req-uuid-v4"
    }
    ```
  - **Client Error (`400 Bad Request`):**
    ```json
    {
      "status": "error",
      "error_code": "CLIENT_ERROR",
      "message": "Validation failed: message field cannot be empty."
    }
    ```
  - **Unauthorized (`401 Unauthorized` / `403 Forbidden`):**
    ```json
    {
      "status": "error",
      "message": "Authentication required or invalid session."
    }
    ```

---

#### 2.2 Endpoint: `/api/chat/cancel` (POST)
- **Role:** Aborts an in-flight chat request by its unique identifier.
- **Authentication:** Enforces strict session isolation. The caller's authenticated `session_id` must match the session that initiated the request.
- **Request Payload:**
  ```json
  {
    "request_id": "req-uuid-v4"
  }
  ```
- **Response Payloads:**
  - **Success (`200 OK`):**
    ```json
    {
      "status": "success",
      "message": "Cancellation flag set for request req-uuid-v4",
      "request_id": "req-uuid-v4"
    }
    ```
  - **Cross-Session Rejection (`403 Forbidden`):**
    ```json
    {
      "status": "error",
      "message": "Forbidden: Cannot cancel request belonging to another session."
    }
    ```
  - **Missing / Unknown Request (`404 Not Found` or `400 Bad Request`):**
    ```json
    {
      "status": "error",
      "message": "Request ID not found or already completed."
    }
    ```

---

### 3. REQUEST LIFECYCLE STATE MACHINE

The chat lifecycle follows a deterministic 6-phase state machine:

```
[1. IDLE] 
    │
    ▼ (User submits prompt in HUD)
[2. INGESTION & REGISTRATION] 
    │ ── Assigns/validates request_id
    │ ── cancellation_registry.register(request_id, session_id)
    │ ── session_lock_manager.acquire(session_id) [Turn serialization]
    ▼
[3. CONTEXT & ROUTING]
    │ ── Dynamic token budgeting & context assembly
    │ ── Model router selects provider sequence
    │ ── Check cancellation_registry.is_canceled(request_id)
    ▼
[4. PROVIDER INVOCATION]
    │ ── Cooperative check before calling primary provider
    │ ── Execute provider HTTP call
    │ ── If provider fails: classify failure, check cancel, check deadline, fallback
    │ ── Check cancellation_registry.is_canceled(request_id) post-call
    ▼
[5. PERSISTENCE & CONVERSATION SYNC]
    │ ── If canceled: SUPPRESS SQLite & memory persistence
    │ ── If successful: persist user message & assistant response
    ▼
[6. HUD RESPONSE DISPATCH]
    │ ── Release session lock
    │ ── Return JSON response to HUD UI
    ▼
[IDLE]
```

---

### 4. HUD CLIENT CONTRACT IMPLEMENTATION DETAILS

1. **Stop Button Integration:**
   - In `static/ultron_hud.html`, when the user clicks the "Stop" / "Cancel" button during generation, the HUD immediately sends `POST /api/chat/cancel` with the active `request_id`.
   - The HUD transitions the chat UI to `[Request Aborted]` without waiting for the backend timeout.
2. **Turn Serialization Guarantee:**
   - Rapid double-clicking or rapid consecutive messages from the same browser tab are serialized via `SessionLockManager(session_id)`.
   - The second turn will wait for the first turn to either complete or abort, ensuring no race conditions in conversation turn ordering.
3. **Database Integrity on Interruption:**
   - When a cancellation occurs, the user's initial prompt remains recorded in the chat interface as an aborted turn, but no phantom assistant message is written to `nexus_conversations.db` or synced to long-term memory.
   - Legitimate historical messages are untouched.

---

### 5. VERIFICATION EVIDENCE

- **Adversarial Test B (`test_B_cross_session_cancellation_rejected`):** Confirmed `403 Forbidden` when attempting to cancel another session's request.
- **Adversarial Test C (`test_C_rapid_turn_serialization_under_same_session`):** Confirmed strict sequential processing of 5 rapid turns on the same session without history interleaving.
- **Adversarial Test G (`test_G_pre_invocation_cancellation_aborts_immediately`):** Confirmed pre-invocation abort returns within 1.2ms without contacting providers.
- **Adversarial Test H (`test_H_mid_generation_cancellation_suppresses_persistence`):** Confirmed that canceled mid-flight requests persist zero assistant turns to SQLite.
