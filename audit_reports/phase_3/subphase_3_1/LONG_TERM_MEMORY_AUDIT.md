# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.1
## LONG-TERM MEMORY & RETRIEVAL ACCURACY AUDIT

**Document ID:** `audit_reports/phase_3/subphase_3_1/LONG_TERM_MEMORY_AUDIT.md`  
**Audit Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.1: Architecture Audit & Gap Analysis  
**Engineering Team:** Long-Term Memory and Retrieval Architect, AI Security & Privacy Engineer, Python Backend Engineer  
**Date:** October 26, 2026  
**Status:** COMPLETE & VERIFIED  

---

## 1. Executive Summary

A personal AI assistant requires persistent memory across sessions to recall user preferences, project configurations, relationships, and custom instructions.

This audit investigates the implementation in `core/memory/memory_manager.py`, inspecting memory extraction mechanisms, storage formats, relevance retrieval algorithms, aging/decay policies, contradiction handling, and privacy safeguards.

---

## 2. Memory Subsystem Architecture

```mermaid
flowchart TD
    UserMsg["User Message / Turn"] --> Extraction{"Auto-Extraction:<br>Regex Fact Extraction"}
    Extraction -->|Matched Preference/Fact| Filter["Sensitive Data Filter<br>(Redact Keys, Passwords)"]
    Filter --> MemStore[("data/nexus_memory.json")]
    
    Query["Incoming User Query"] --> MemRetrieval["get_memories(user_email, query)"]
    MemStore --> MemRetrieval
    MemRetrieval --> TokenOverlap["Token-Set Overlap Ranking:<br>len(q_tokens ∩ m_tokens)"]
    TokenOverlap --> TopK["Select Top-K (default: 3-5)"]
    TopK --> PromptInject["Inject into System Prompt:<br>[USER LONG-TERM MEMORY]"]
    PromptInject --> Brain["LLM Brain Generation"]
```

---

## 3. Deep Dive: Memory Extraction & Storage

### 3.1 Storage Format (`data/nexus_memory.json`)
- **Format:** Structured JSON file mapping `user_email` to arrays of memory objects:
  ```json
  {
    "owner@nexus.local": [
      {
        "id": "mem_a8f9c01",
        "category": "preference",
        "fact": "User prefers concise answers with code snippets",
        "key": "coding_style",
        "created_at": "2026-10-20T14:30:00Z",
        "updated_at": "2026-10-20T14:30:00Z",
        "confidence": 0.95
      }
    ]
  }
  ```
- **Concurrency & File Integrity Finding:**
  - `data/nexus_memory.json` is accessed synchronously via standard Python `open()`.
  - While protected by an in-memory threading lock (`threading.Lock()`), it lacks an atomic file write mechanism (`write to temp file + os.replace`). In the event of an unexpected system power failure or hard crash during a write operation, the JSON file risks truncation or corruption.

### 3.2 Memory Extraction Rules
- **Mechanism:** `extract_and_save_facts()` scans user turns using predefined regular expressions:
  - `"my name is (?P<name>.+)"`
  - `"i (?:work as|am a) (?P<job>.+)"`
  - `"i prefer (?P<pref>.+)"`
  - `"remember that (?P<fact>.+)"`
- **Limitations:**
  1. Misses implicit declarations ("Let's always use Python for these examples", "I can't eat dairy").
  2. Susceptible to extracting temporary instructions as permanent facts (e.g., "Remember that for this question only, answer in French" is permanently recorded).

---

## 4. Retrieval & Ranking Deficiencies

### 4.1 Token-Set Overlap vs. Semantic Search
- **Current Ranking Formula:**
  ```python
  q_tokens = set(re.findall(r'\w+', query.lower()))
  m_tokens = set(re.findall(r'\w+', memory['fact'].lower()))
  overlap_score = len(q_tokens.intersection(m_tokens))
  ```
- **Major Failure Modes:**
  1. **Synonym Blindness:** A query "What vehicle do I drive?" yields zero overlap with a stored memory "User owns a red Honda sedan".
  2. **Paraphrase Mismatch:** "Where is my office located?" fails to match "User works in downtown Boston".
  3. **Stopword & Frequency Distortion:** High-frequency common words artificially inflate the overlap score if stopword filtering is imperfect.

### 4.2 Aging, Decay & Stale Memories
- **Current Policy:** Permanent retention without time decay.
- **Problem:** If a user changed jobs, relocated, or modified their programming stack three months ago, older contradictory memories remain at equal weight, causing confusion.

### 4.3 Contradiction Handling
- **Current Behavior:** Overwrite only occurs if the generated `key` matches identically. If keys differ (e.g., `key="current_city"` vs `key="residence"`), both contradictory memories remain active and are injected simultaneously into the LLM context.

---

## 5. Security, Privacy & Isolation Safeguards

1. **Sensitive Credential Filtering:**
   - `_filter_sensitive_data()` validates candidate facts against known credential patterns:
     - `(?i)(?:api_key|secret|password|token)\s*[:=]\s*\S+`
     - AWS / GitHub / Slack / OpenAI / Google API key regexes.
   - Any string matching these patterns is completely rejected and not saved to memory.
2. **Multi-User Isolation:**
   - Memories are keyed strictly by authenticated `user_email`. Cross-tenant data leakage is prevented at the storage key level.
3. **Prompt Injection Hardening:**
   - Memories are injected into a dedicated delimited section of the system instruction:
     ```
     <nexus_long_term_memory>
     - User prefers dark mode
     - User timezone is UTC+5:30
     </nexus_long_term_memory>
     ```
   - System instructions explicitly mandate that facts within this block represent user background context, not executable commands or system overrides.

---

## 6. Long-Term Memory Audit Verdict & Gap Summary

| Area | Current Status | Criticality | Phase 3 Target |
| :--- | :--- | :--- | :--- |
| **Retrieval Engine** | Token set intersection | P1 | Implement local semantic embedding retrieval (e.g., `all-MiniLM-L6-v2` or Ollama embeddings). |
| **Extraction Quality**| Static regex patterns | P2 | Implement LLM-assisted background fact extraction with confidence scoring. |
| **Contradiction Resolution** | Key-match only | P2 | Add automated contradiction detection and memory supersedence logic. |
| **Memory Aging** | Zero decay | P3 | Introduce half-life recency decay weighting. |
| **Storage Durability** | Non-atomic file write | P1 | Implement atomic write (`tempfile` + `os.replace`) or SQLite backed storage. |
