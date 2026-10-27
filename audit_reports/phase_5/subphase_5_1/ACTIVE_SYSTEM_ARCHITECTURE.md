# NEXUS AI ASSISTANT — PHASE 5 | SUB-PHASE 5.1
## REPORT 2: ACTIVE SYSTEM ARCHITECTURE AUDIT

**Audit Date**: October 27, 2026  
**Auditor**: Principal Software Architect & AI Systems Lead  
**Scope**: End-to-End Architectural Decomposition & Component Interaction  

---

### 1. Architectural Overview & System Flow

NEXUS operates as a hybrid local AI assistant and defensive workstation telemetry monitor for Windows 11. The active runtime architecture is organized as a layered, fail-safe pipeline:

```
[ USER BROWSER HUD (Three.js / WebGL / REST) ]
                     │  (HTTP / JSON + CSRF + Auth Header)
                     ▼
[ FLASK APPLICATION SERVER (server/server.py:3000) ]
  ├── 1. Request Lifecycle & Global Before-Request Interceptor
  │       ├── Retired / Prohibited Route Hard Block (/api/pc/*, /api/phone/* -> 403)
  │       ├── Path Normalization & Traversal Defense
  │       └── Origin / Host / Referer Header Validation
  ├── 2. Rate Limiting & DoS Mitigation (Token Bucket / IP Sliding Window)
  ├── 3. Session Authentication & CSRF Verification (PBKDF2-HMAC-SHA256 Sessions)
  │
  ├── 4. AI BRAIN ORCHESTRATION SUBSYSTEM (ai/brain_manager.py)
  │       ├── Intent Classifier & Contextual Resolver (Phase 3.3)
  │       ├── Context Budget Manager & Token Accountant (Phase 3.2)
  │       ├── Long-Term Memory Retrieval & Hybrid Reranker (Phase 3.4)
  │       │     └── core/memory/ (Recency, Semantic Similarity, Contradiction Detection)
  │       ├── Cooperative Cancellation Registry (req-<id> cancellation tokens)
  │       ├── Research Intelligence Engine (Phase 3.5)
  │       │     ├── Time-Sensitivity & Query Router
  │       │     ├── Multi-Search Aggregator (Tavily, DDG, SearXNG, Wikipedia)
  │       │     ├── Prompt-Injection Defense & Content Sanitizer
  │       │     └── Citation Verifier & Grounding Validator
  │       ├── LLM Provider Failover Matrix (Gemini -> Groq -> Ollama -> Local Offline)
  │       ├── Response Grounding & Hallucination Filter
  │       └── Safe Persistence Engine (Atomic, isolated commit to conversations.json)
  │
  └── 5. NEXUS SHIELD WORKSTATION PROTECTION SUBSYSTEM (core/nexus_shield.py)
          ├── System Telemetry Engine (CPU, RAM, Disk, Active Sockets, Processes)
          ├── Windows Defender & Windows Firewall Telemetry Inspectors
          ├── Threat Detection Engine (Ransomware patterns, anomalous parent-child trees)
          ├── Defensive Policy Engine (Strictly dry_run: action simulation only)
          └── Shield SQLite Store (data/nexus_shield.db, data/shield_events.db)
```

---

### 2. Subsystem Deconstructions

#### A. Flask API & Middleware Gateway (`server/server.py`)
- **Port & Host**: Binds to `127.0.0.1:3000` (loopback only; external network binding prohibited).
- **Session Layer**: SQLite-backed session registry (`data/auth/sessions.db`) utilizing PBKDF2-HMAC-SHA256 (600,000 rounds) and high-entropy session tokens (`os.urandom(32)`).
- **Enforced Fail-Closed Interceptors**:
  - Global `before_request` lines 325–335 unconditionally intercept `/api/pc/*` and `/api/phone/*` routes, terminating with `HTTP 403 Forbidden` (`PC Control permanently retired`).
  - Unauthenticated requests to protected endpoints return `HTTP 401 Unauthorized`.
  - Non-conforming CSRF headers on mutating requests (`POST`, `PUT`, `DELETE`) return `HTTP 403 CSRF token missing or invalid`.

#### B. AI Brain & Reasoning Engine (`ai/brain_manager.py`, `core/ultron_core.py`)
- **Intent Engine**: Dispatches user intent across conversational, contextual memory query, real-time research, device status, and command classifications without hallucinating execution capabilities.
- **Context Budget Manager**: Dynamic sliding-window context allocator calculating token limits across system prompt, retrieved memories, conversation history, and research evidence to eliminate context truncation errors.
- **Provider Resilience**: Hierarchical fallback cascade. If primary cloud API (e.g., Gemini) encounters timeouts, rate limits, or network disconnection, execution cascades cleanly to Groq, local Ollama, or deterministic offline template synthesizers without crashing.
- **Cancellation Registry**: `chat_cancellation_registry` tracks active `requestId`s. Any frontend client cancellation signal immediately terminates upstream streaming generator threads.

#### C. Long-Term Memory Architecture (`core/memory/`, `core/memory_manager.py`)
- **Store**: JSON-backed document store (`data/nexus_memory.json`) guarded by thread-safe R/W mutexes.
- **Retrieval Pipeline**: Hybrid lexical-semantic scoring integrating exact token overlap, TF-IDF / fuzzy matching, recency exponential decay, and contradiction flags.
- **Safety Invariant**: No automated deletion, destructive deduplication, or memory eviction. Conflicting memories are flagged with metadata rather than overwritten.

#### D. Research Intelligence & Citation Guard (`ai/research_engine.py`, `ai/citation_verifier.py`)
- **Search Dispatcher**: Multi-engine adapter querying Tavily API, DuckDuckGo, SearXNG, and Wikipedia.
- **Prompt Injection Defense**: Strips hidden instructions, HTML script tags, markdown link obfuscations, and jailbreak vectors from retrieved web text before feeding into model context.
- **Citation Verification**: Every generated link `[Source](url)` is checked against actual retrieved web source URLs. Unanchored or hallucinated URLs are automatically scrubbed or replaced with verified citations.

#### E. NEXUS Shield Defensive Architecture (`core/nexus_shield.py`)
- **Telemetry Engine**: Gathers Windows process trees, network sockets via `psutil`, and Windows security states via WMI/CIM where permitted.
- **Telemetry Truth & Permission Degraded Mode**: Recognizes unprivileged execution limits on Windows 11. When CIM queries for Defender or Firewall fail with access denied, the system explicitly reports status as `UNKNOWN` or `UNAVAILABLE_DUE_TO_PERMISSIONS` rather than reporting false positive "Healthy" or false negative "Breached" states.
- **Execution Mode**: `dry_run` mode is strictly hardcoded in testing and default production profiles, guaranteeing zero unintended process kills or firewall modifications.

#### F. Cybernetic HUD Frontend (`ultron_hud.html`, `scripts/validate_frontend.js`)
- **Render Engine**: Three.js WebGL canvas displaying interactive Jarvis/Ultron aesthetic.
- **DOM Stability**: Verified against 12 critical DOM anchors (`#chat-messages`, `#chat-tab-input`, `#chat-tab-send-btn`, `#home-input`, `#home-send-btn`, `#nexus-auth-overlay`, etc.).
- **Security**: Inlines CSRF validation tokens into asynchronous `fetch()` requests and handles authentication modals natively.
