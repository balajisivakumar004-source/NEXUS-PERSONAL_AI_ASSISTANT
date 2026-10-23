# NEXUS Phase 1 — Sub-Phase 1.6: Data Retention & Lifecycle Policy

**Assessment Date:** October 23, 2026  
**Auditor / Team:** Data Privacy Engineer, Principal Application Security Architect  
**Status:** COMPLETED & VERIFIED  

---

## 1. Absolute Preservation Mandate

**IMPORTANT:** Sub-Phase 1.6 does NOT authorize automatic deletion, truncation, or bulk cleanup of existing user data. All existing conversations, memories, documents, shield events, schedules, credentials, and settings remain 100% preserved.

---

## 2. Retention Schedule by Data Category

| Category | Storage Medium | Default Retention | Configurable Option | Deletion / Pruning Method | Rationale |
|---|---|---|---|---|---|
| **Active Auth Sessions** | `data/auth/sessions.db` | TTL: 7 days of inactivity | `NEXUS_SESSION_TTL_HOURS` | Lazy cleanup on auth check / explicit logout | Prevents stale session hijacking |
| **User Conversations** | `data/conversations.json` & Postgres | Permanent (Preserve) | User-directed per session | Explicit session deletion via API | User reference and AI context |
| **Short-Term Context** | `ai/conversation_memory.py` | Rolling 15 turns / session | In-memory only | Ring buffer automatic eviction | Token window management |
| **Long-Term Memory** | `data/nexus_memory.json` | Permanent (Preserve) | User-directed per record | Explicit "forget" intent / API | User personalization |
| **Vault Files & Docs** | `data/vault/*`, `data/documents/*` | Permanent (Preserve) | User-directed per file | Explicit vault file deletion via API | Document intelligence store |
| **Shield Audit Ledgers** | `data/shield_events.db` | Permanent (Forensic) | Maximum 10,000 entries | Oldest record rotation (FIFO) | Tamper-evident incident response |
| **Shield Action Log** | `data/shield_actions.db` | Permanent (Forensic) | Maximum 5,000 entries | Oldest record rotation (FIFO) | Policy enforcement auditability |
| **Research Caches** | `data/research_cache.json` | 24 Hours / Rolling | Automatic TTL | Cache eviction on stale query | Query performance & freshness |
| **Application Logs** | `logs/*.log`, `data/auth/*.log` | 30 Days / Rolling | Size limit (10MB per file) | Log rotation with `.1`, `.2` backups | Diagnostic maintenance |

---

## 3. Controlled User Deletion Controls

1. **Conversation History:** Users can delete specific sessions via `/api/chat/history/delete` or the UI chat clear button. Deletion removes the session entry from `data/conversations.json` and purges the in-memory buffer.
2. **AI Memories:** Users can remove individual preferences using conversational commands (e.g. `"forget my programming preference"`). Deletions update `data/nexus_memory.json` atomically.
3. **Forensic Integrity:** Security events in `data/shield_events.db` and `data/auth/auth_audit.log` cannot be deleted via standard chat or user endpoints, ensuring tamper-evident accountability.
