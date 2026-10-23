# NEXUS Phase 1 — Sub-Phase 1.6: Data Inventory & Classification Report

**Assessment Date:** October 23, 2026  
**Auditor / Team:** Principal Application Security Architect, Data Privacy Engineer, Database Security Specialist  
**Status:** COMPLETED & VERIFIED  

---

## 1. Executive Summary

This Data Inventory and Classification audit comprehensively cataloged all persistent storage locations, databases, file stores, and caches in the NEXUS AI Assistant repository. The review identified 6 active SQLite databases (plus 1 backup), 18 JSON structured storage files, local PostgreSQL 18 dual-sync tables, encrypted/unencrypted vault files, document intelligence indexes, and application log ledgers.

---

## 2. Persistent Storage Inventory

| # | Store Path / Identifier | Engine / Format | Classification | Owner / Module | Access Requirements | Retention | Backup Procedure |
|---|---|---|---|---|---|---|---|
| 1 | `data/auth/sessions.db` | SQLite 3 | Highly Sensitive (Session tokens, CSRF, expirations) | `core/auth/session_manager.py` | Authenticated; Owner/Admin | Ephemeral (Session TTL) | Live online SQLite backup API snapshot |
| 2 | `data/auth/user_credentials.json` | JSON (PBKDF2/Argon2 hashes) | Critical / Secrets | `core/auth/credential_store.py` | Local process / Owner | Permanent until password rotation | Atomic copy + SHA-256 hash |
| 3 | `data/conversations.json` | JSON | Confidential (User chat transcripts) | `server/sync_manager.py` | Authenticated session | User-controlled | Atomic snapshot + SHA-256 hash |
| 4 | `data/nexus_memory.json` | JSON | Confidential (User preferences, persona facts) | `core/memory/memory_manager.py` | Authenticated session | Permanent / User-directed | Atomic snapshot + SHA-256 hash |
| 5 | `data/memories/timeline.json` | JSON | Confidential (Episodic memories & events) | `core/memory/timeline.py` | Authenticated session | Permanent / User-directed | Atomic snapshot + SHA-256 hash |
| 6 | `data/vault.db` | SQLite 3 | Confidential (Vault metadata & records) | `core/vault_service.py` | Authenticated session | User-managed | Live online SQLite backup API snapshot |
| 7 | `data/vault/*` | Binary / Text / Image files | Confidential (User documents, images) | `core/vault_service.py` | Authenticated session | User-managed | File copy + SHA-256 hash |
| 8 | `data/documents/index.json` & docs | JSON & Docx/PDF | Confidential (Ingested RAG documents) | `core/document_service.py` | Authenticated session | User-managed | File copy + SHA-256 hash |
| 9 | `data/schedule.db` | SQLite 3 | Internal Operational (Tasks & schedules) | `server/scheduler.py` | Authenticated session | Task lifecycle | Live online SQLite backup API snapshot |
| 10 | `data/shield_events.db` | SQLite 3 (10,000 records) | Security Audit (Immutable forensic events) | `core/system_protection/event_store.py` | System / Admin / Shield | Security ledger | Live online SQLite backup API snapshot |
| 11 | `data/shield_actions.db` | SQLite 3 | Security Policy & Audit | `core/system_protection/action_guard.py` | System / Shield | Security ledger | Live online SQLite backup API snapshot |
| 12 | `data/shield_threats.db` | SQLite 3 | Security Telemetry & Checkpoints | `core/system_protection/threat_analyzer.py`| System / Shield | Security ledger | Live online SQLite backup API snapshot |
| 13 | `data/research_cache.json` & `history.json` | JSON | Internal Operational | `core/research/` | Authenticated session | Cache expiry / rolling | File copy + SHA-256 hash |
| 14 | `data/calendar_events.json`, `reminders.json`, `tasks.json` | JSON | Confidential / Personal | `core/calendar_service.py`, `task_service.py` | Authenticated session | User-controlled | File copy + SHA-256 hash |
| 15 | `data/trusted_phones.json`, `phone_connection.json` | JSON | Sensitive (Paired device tokens & IPs) | `core/phone_service.py` | Authenticated session | Device lifecycle | File copy + SHA-256 hash |
| 16 | PostgreSQL `users`, `conversations`, `messages` | PostgreSQL 18 | Confidential (Dual-persisted chat records) | `server/db_chat.py`, `db_session.py` | Localhost DB User | User-controlled | `pg_dump` or streaming logical snapshot |
| 17 | `data/auth/auth_audit.log` & `logs/*.log` | Append-only text / JSONL | Security Audit / Diagnostics | `core/auth/auth_audit.py`, `core/logger/` | System / Admin | Log rotation policy | File copy + SHA-256 hash |

---

## 3. Data Sensitivity Classification Tiers

1. **Tier 1: Critical Secrets & Authentication Materials**
   - User credentials (`user_credentials.json`), active sessions (`sessions.db`), CSRF secrets, API keys in `.env`.
   - **Protection:** Strict ACLs, memory sanitization, never logged, excluded from all export archives and web static handlers.
2. **Tier 2: User Personal & Confidential Data**
   - Conversations (`conversations.json`, PostgreSQL `messages`), AI memories (`nexus_memory.json`, `timeline.json`), Document Vault (`vault.db`, `data/vault/*`), RAG documents (`data/documents/*`), calendar & reminders.
   - **Protection:** Session isolation, authenticated API access only, path traversal guards, atomic persistence.
3. **Tier 3: Security & Forensic Audit Records**
   - Shield event stores (`shield_events.db`, `shield_actions.db`, `shield_threats.db`), `auth_audit.log`.
   - **Protection:** Read-only queries, tamper-resistant append-only architecture, no client deletion without administrative confirmation.
4. **Tier 4: System Operational & Ephemeral Caches**
   - Diagnostic baselines, research query caches, temporary request buffers.
   - **Protection:** Internal service scoping, local cache invalidation.
