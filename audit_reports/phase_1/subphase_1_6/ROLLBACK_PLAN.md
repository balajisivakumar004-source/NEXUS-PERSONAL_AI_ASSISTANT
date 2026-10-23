# NEXUS Phase 1 — Sub-Phase 1.6: Safe Rollback & Selective Recovery Plan

**Assessment Date:** October 23, 2026  
**Auditor / Team:** Principal Application Security Architect, Database Reliability Engineer, DevSecOps Engineer  
**Status:** VERIFIED & HARDENED (Selective Non-Destructive Recovery)

---

## 1. Verified Baseline & Checkpoint Architecture

- **Working Branch:** `hardening/phase1-subphase1.6`
- **Known-Good Git Baseline:** `hardening/phase1-subphase1.5` at commit `0cdb92c`
- **Verified Unified Snapshot:** `backups/subphase_1_6_baseline_20261023_183625/`
  - Covers SQLite databases (`nexus_shield.db`, `users.db`), JSON storage (`conversations.json`, `schedule.json`, `nexus_shield_phases.json`), Document Vault (`data/vault/`), and live PostgreSQL database dump (`postgres_dump.json`).
  - SHA-256 verification manifest: `backups/subphase_1_6_baseline_20261023_183625/backup_manifest.json`

---

## 2. Non-Destructive Source Code Rollback

Source code rollback operations MUST NEVER overwrite, truncate, or delete user conversation histories, preferences, documents, or database tables.

If it becomes necessary to revert code changes introduced in Sub-Phase 1.6:

```powershell
# 1. Revert only the specific modified code files (leaves all data stores untouched)
git checkout HEAD -- server/server.py ai/conversation_memory.py core/ultron_core.py server/sync_manager.py core/logger/logger.py core/intent/intent_recognizer.py task_router/device_router.py core/memory/memory_manager.py .gitignore

# 2. Restart the NEXUS server daemon cleanly
python -u server/server.py
```

> [!IMPORTANT]
> **Source rollback is decoupled from persistent user data.** Git does not track persistent files inside `data/` or PostgreSQL databases. Reverting Git commits does not alter or erase conversations, preferences, or documents.

---

## 3. Safe Selective Data Recovery (Emergency Incident Response)

> [!CAUTION]
> **DO NOT PERFORM BLANKET RESTORATIONS.**  
> Blanket directory copies (e.g. `Copy-Item -Path "$backupSource\*" -Destination "data" -Recurse -Force"`) are strictly prohibited in production. Blanket copies silently overwrite newer conversations, post-backup chat sessions, vault uploads, and active credentials with stale snapshots.

NEXUS provides the dedicated selective recovery utility: [`scripts/selective_data_recovery.py`](file:///c:/Users/balaj/Downloads/NEXUS_project/scripts/selective_data_recovery.py).

### Safety Principles of Selective Recovery:
1. **Granular Subsystem Targeting**: Allows recovering only the affected store (e.g. `--target conversations`, `--target schedule`, `--target vault`, `--target shield`, `--target auth`, or `--target postgres`).
2. **Mandatory Pre-Restoration Snapshot**: Automatically saves a timestamped safety copy of existing destination files in `backups/pre_recovery_safety_<timestamp>` before making any changes.
3. **Dry-Run Validation First**: Allows comparing SHA-256 hashes and reviewing intended changes before writing to disk.
4. **Atomic In-Place Replacement**: Restores files using temporary write + atomic file rename (`os.replace`) to prevent read tearing or corrupted half-written files.

### Recovery Workflow

#### Step A: Preview Changes with Dry-Run
```powershell
python scripts/selective_data_recovery.py --target conversations --dry-run
```

#### Step B: Execute Granular Subsystem Recovery
```powershell
# To recover ONLY conversations:
python scripts/selective_data_recovery.py --target conversations

# To recover ONLY schedule tasks:
python scripts/selective_data_recovery.py --target schedule

# To recover ONLY document vault:
python scripts/selective_data_recovery.py --target vault
```

#### Step C: Test in an Isolated Directory Before Touching Live Files
```powershell
$testDir = [System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), "nexus_restore_verify")
python scripts/selective_data_recovery.py --target conversations --destination $testDir
# Verify contents in $testDir, then discard
Remove-Item -Recurse -Force $testDir
```

---

## 4. PostgreSQL Isolated Schema Restoration

To recover PostgreSQL conversation and message tables without risking production table overwrites:

1. **Verify Backup Integrity**:
   ```powershell
   python scripts/secure_postgres_backup.py --verify-file backups/subphase_1_6_baseline_20261023_183625/postgres_dump.json
   ```

2. **Restore into an Isolated Sandbox Schema (Non-Destructive Verification)**:
   ```powershell
   python scripts/secure_postgres_backup.py --dump-file backups/subphase_1_6_baseline_20261023_183625/postgres_dump.json --restore-to-schema sandbox_recovery
   ```
   This restores all users, conversations, and messages into `sandbox_recovery.*` without modifying the live `public.*` tables.

3. **Production Table Promotion (Only if Live Corruption Confirmed)**:
   Table recovery should only be promoted from the verified sandbox schema via targeted transaction:
   ```sql
   -- Example: promote specific conversation missing from live table
   INSERT INTO public.conversations SELECT * FROM sandbox_recovery.conversations sc
   WHERE sc.id NOT IN (SELECT id FROM public.conversations);
   ```

---

## 5. Summary of Verification Status

| Subsystem | Backup Coverage | Concurrency Safe | Selective Recovery Tool | Status |
| :--- | :---: | :---: | :---: | :---: |
| **Conversations (JSON)** | Yes (`data/conversations.json`) | Yes (Atomic replace + Cross-proc lock) | `scripts/selective_data_recovery.py --target conversations` | **PASS** |
| **Conversations (PostgreSQL)** | Yes (`postgres_dump.json`) | Yes (ACID transaction isolation) | `scripts/secure_postgres_backup.py --restore-to-schema` | **PASS** |
| **AI Memory & Preferences** | Yes (`ai/conversation_memory.py`) | Yes (Thread-safe memory lock) | In-memory + persistent sessions | **PASS** |
| **Document Vault** | Yes (`data/vault/`) | Yes (Read-only / write-once) | `scripts/selective_data_recovery.py --target vault` | **PASS** |
| **NEXUS Shield Database** | Yes (`data/nexus_shield.db`) | Yes (SQLite WAL mode) | `scripts/selective_data_recovery.py --target shield` | **PASS** |
| **Task Schedule** | Yes (`data/schedule.json`) | Yes (Atomic replace) | `scripts/selective_data_recovery.py --target schedule` | **PASS** |
