# NEXUS AI ASSISTANT — SECURITY AUDIT REPORT
## SUB-PHASE 1.8: SELECTIVE ROLLBACK & RECOVERY PROCEDURES

---

### 1. Known-Good Baselines & Checkpoints
- **Sub-Phase 1.8 Checkpoint**: Current branch `hardening/phase1-subphase1.8`
- **Sub-Phase 1.7 Checkpoint**: Commit `e388351` (`hardening/phase1-subphase1.7`)
- **Sub-Phase 1.6 Baseline**: Commit `f5bb4b0`
- **Verified Backups**:
  - `backups/subphase_1_6_baseline_20261023_183625/`
  - `backups/postgres_backup_20261023_183513/`

---

### 2. Strictly Selective Source Code Rollback Protocol
> [!IMPORTANT]
> Never use `git reset --hard` or blanket directory restorations. Doing so risks obliterating live conversation databases, active owner sessions, and security audit ledgers.

To safely roll back source code changes while preserving all live user data:

```powershell
# 1. Stop any running NEXUS server processes
Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like "*NEXUS*" } | Stop-Process -Force

# 2. Verify that live data stores are untouched
Test-Path data/conversations.json
Test-Path data/users.db
Test-Path data/nexus_shield.db
Test-Path data/schedule.json

# 3. Create a safety snapshot of current data before any Git operations
$TIMESTAMP = Get-Date -Format "yyyyMMdd_HHmmss"
New-Item -ItemType Directory -Path "backups/pre_rollback_$TIMESTAMP" -Force
Copy-Item "data/*" "backups/pre_rollback_$TIMESTAMP/" -Recurse -Force

# 4. Check out the specific source files from the target known-good commit (e.g. e388351)
git checkout e388351 -- server/ core/ scripts/ tests/ package.json

# 5. Verify data integrity after source code checkout
python scripts/test_selective_data_recovery.py
```

---

### 3. Data Restoration Procedure (Disaster Recovery Only)
If a hardware or disk fault damages the active data files, restore from verified isolated backups:

```powershell
# Restore SQLite databases and conversation files from Phase 1.6 baseline
Copy-Item "backups/subphase_1_6_baseline_20261023_183625/conversations.json" "data/conversations.json" -Force
Copy-Item "backups/subphase_1_6_baseline_20261023_183625/users.db" "data/users.db" -Force
Copy-Item "backups/subphase_1_6_baseline_20261023_183625/nexus_shield.db" "data/nexus_shield.db" -Force

# Restore PostgreSQL conversation history
psql -U balaj -d nexus_db -f "backups/postgres_backup_20261023_183513/nexus_db_dump.sql"
```
