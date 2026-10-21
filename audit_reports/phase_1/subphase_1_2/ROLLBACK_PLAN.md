# NEXUS Sub-Phase 1.2: Rollback Plan & Recovery Procedures
**Audit & Remediation Phase:** Phase 1 | Sub-Phase 1.2
**Date:** October 2026
**Target Branch:** `hardening/phase1-subphase1.2`
**Baseline Commit:** `fd6a1d4`

---

## 1. Quick Reversion (Git Branch Rollback)

Because all Sub-Phase 1.2 changes were isolated to the dedicated working branch `hardening/phase1-subphase1.2`, the entire workspace can be instantly returned to the baseline state with zero risk to local user files.

### 1.1 Complete Branch Rollback
```powershell
# 1. Switch back to main baseline branch
git checkout main

# 2. Delete the experimental hardening branch (if completely abandoning changes)
git branch -D hardening/phase1-subphase1.2
```

---

## 2. Granular File-by-File Rollback Procedures

If an isolated regression occurs in a specific component, individual files can be restored independently:

### 2.1 Reverting `ai/brain_manager.py` (Gemini Header Auth)
To revert Gemini authentication back to query parameter mode:
```powershell
git checkout main -- ai/brain_manager.py
```
*Verification:* Run `python -c "from ai.brain_manager import BrainManager; print(BrainManager)"` to verify import integrity.

### 2.2 Reverting `test_nvidia.py` (NVIDIA Key Loading)
```powershell
git checkout main -- test_nvidia.py
```

### 2.3 Reverting `ultron_companion/lib/services/auth_service.dart` (Mobile Fallbacks)
```powershell
git checkout main -- ultron_companion/lib/services/auth_service.dart
```

### 2.4 Reverting Packaging Scripts
```powershell
git checkout main -- scripts/split_project_zips.py scripts/build_standalone_zip.py scripts/update_zip.py
```

### 2.5 Reverting `.gitignore` and `.env.example`
```powershell
git checkout main -- .gitignore .env.example
```

---

## 3. Post-Rollback Integrity Verification

After performing any rollback:
1. Run `git status` to confirm the working directory matches the expected commit state.
2. Confirm the user's real `.env` file was not touched or modified.
3. Run the Shield regression test suites:
   ```powershell
   python scripts/test_nexus_shield_phase1.py
   python scripts/test_nexus_shield_phase5.py
   ```
