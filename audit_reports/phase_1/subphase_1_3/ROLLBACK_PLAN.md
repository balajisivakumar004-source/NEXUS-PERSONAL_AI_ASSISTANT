# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.3
## AUDIT REPORT 8: PROCEDURAL ROLLBACK & RESTORATION PLAN

**Document ID:** NEXUS-SEC-P1-SP13-008  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.3 — Backend Network Security  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Purpose

This document outlines the exact, step-by-step procedure to reverse all modifications introduced during Sub-Phase 1.3 should an unforeseen operational blocker emerge in production.

---

### 2. Isolation & Baseline Reference

- **Working Branch:** `hardening/phase1-subphase1.3`
- **Target Rollback Baseline:** Commit `77d88c0` (`hardening/phase1-subphase1.2`)
- **Modified Production Files:**
  - `server/server.py`
  - `server/pc_bridge.py`
  - `Launch_NEXUS_App.bat`

---

### 3. Rapid Git Rollback Procedure

To revert the entire repository state back to the verified Sub-Phase 1.2 baseline:

```bash
# 1. Stop any running server daemons or bridge listeners
# In Windows PowerShell:
Stop-Process -Name python -Force -ErrorAction SilentlyContinue

# 2. Check out the Sub-Phase 1.2 baseline branch
git checkout hardening/phase1-subphase1.2

# 3. If a permanent branch discard is required:
git branch -D hardening/phase1-subphase1.3
```

---

### 4. Granular File-by-File Rollback

If only specific modifications require reversal while retaining others:

```bash
# Revert server.py to Sub-Phase 1.2 baseline:
git checkout 77d88c0 -- server/server.py

# Revert pc_bridge.py to Sub-Phase 1.2 baseline:
git checkout 77d88c0 -- server/pc_bridge.py

# Revert Launch_NEXUS_App.bat to Sub-Phase 1.2 baseline:
git checkout 77d88c0 -- Launch_NEXUS_App.bat
```

---

### 5. Verification Post-Rollback

Following any rollback operation, verify system baseline integrity:
1. Run `python scratch/test_subphase_1_2_security.py` to ensure credentials remain protected.
2. Confirm `server/server.py` starts without syntax errors.
3. Validate that `.env` files are not exposed.
