# NEXUS SUB-PHASE 5.4 AUDIT REPORT 03
## ACTIVE FULL-STACK PIPELINE & ROUTING ARCHITECTURE

### 1. Architectural Scope
This audit report reviews the full-stack request pipeline from the browser UI (`ultron_hud.html`) through Flask middleware, authentication/CSRF filters, intent classification, memory and research subroutines, to final response delivery.

```mermaid
flowchart TD
    UI[Browser UI / HUD] -->|POST /api/chat| AUTH[Auth & CSRF Gate]
    AUTH -->|Validate Cookie & X-CSRF-Token| CANCEL[Cancellation Registry]
    CANCEL -->|Check is_canceled| ENGINE[UltronCore Engine]
    ENGINE --> INTENT[Intent Router]
    INTENT -->|Math| MATH[Math Evaluator]
    INTENT -->|Facts| FACTS[Factual Intercept]
    INTENT -->|Research| SEARCH[Fast Research Engine]
    INTENT -->|General| LLM[Brain Manager / LLM]
    MATH --> SYNC[sync_manager Storage]
    FACTS --> SYNC
    SEARCH --> SYNC
    LLM --> SYNC
    SYNC -->|Atomic Replace| DB[(conversations.json)]
    SYNC --> RESP[JSON Response / SSE Stream]
    RESP --> UI
```

---

### 2. Component Pipeline Verification
1. **Authentication & Session Gate**:
   - Every mutating request (`POST`, `PUT`, `DELETE`) is intercepted by `require_auth` and `csrf_protect`.
   - Requires valid `nexus_session` cookie mapped to an active session in `sessions.db`.
   - Requires matching `X-CSRF-Token` header.
2. **Cancellation Intercept**:
   - `cancellation_registry.register_request(req_id, session_id)` registers in-flight requests.
   - If pre-canceled by operator, halts immediately with status `canceled` without invoking AI generation or saving assistant output.
3. **Intent Routing**:
   - Fast deterministic routing resolves math expressions (`15 * 12`) and static facts without LLM latency.
   - Research queries invoke `fast_research_engine` with source citations.
   - General AI requests invoke `brain_manager.generate_chat_response`.
4. **Persistence & Sync**:
   - Messages are written via `sync_manager.append_message` using re-entrant cross-process file locks and atomic file replacement (`os.replace`).
