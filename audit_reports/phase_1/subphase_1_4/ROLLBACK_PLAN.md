# NEXUS ENTERPRISE HARDENING — SUB-PHASE 1.4
## AUDIT REPORT 10: PROCEDURAL ROLLBACK & RESTORATION PLAN

**Document ID:** NEXUS-SEC-P1-SP14-0010  
**Classification:** Confidential — Internal Engineering  
**Sub-Phase:** 1.4 — Secure Authentication, Authorization & Session Management  
**Status:** Completed & Verified  
**Date:** 2026-10-21  

---

### 1. Purpose

This document outlines the exact, step-by-step procedure to reverse all modifications introduced during Sub-Phase 1.4 should an unforeseen operational blocker emerge in production.

---

### 2. Isolation & Baseline Reference

- **Working Branch:** `hardening/phase1-subphase1.4`
- **Target Rollback Baseline:** Commit `7ee0aeb` (`hardening/phase1-subphase1.3`)
- **Modified Production Files:**
  - `server/server.py`
  - `server/pc_bridge.py`
  - `ultron_hud.html`
  - `.gitignore`
  - `scripts/test_nexus_shield_phase1.py`
  - `scripts/test_nexus_shield_phase2.py`
- **Added Modules & Directories:**
  - `core/auth/`
  - `data/auth/`
  - `audit_reports/phase_1/subphase_1_4/`

---

### 3. Rapid Git Rollback Procedure

To revert the entire repository state back to the verified Sub-Phase 1.3 baseline:

```bash
# 1. Stop any running server daemons or bridge listeners
# In Windows PowerShell:
Stop-Process -Name python -Force -ErrorAction SilentlyContinue

# 2. Check out the Sub-Phase 1.3 baseline branch
git checkout hardening/phase1-subphase1.3

# 3. If a permanent branch discard is required:
git branch -D hardening/phase1-subphase1.4
```

---

### 4. Granular File-by-File Rollback

If only specific modifications require reversal while retaining others:

```bash
# Revert server.py to Sub-Phase 1.3 baseline:
git checkout 7ee0aeb -- server/server.py

# Revert pc_bridge.py to Sub-Phase 1.3 baseline:
git checkout 7ee0aeb -- server/pc_bridge.py

# Revert ultron_hud.html to Sub-Phase 1.3 baseline:
git checkout 7ee0aeb -- ultron_hud.html

# Remove core/auth and data/auth directories:
Remove-Item -Recurse -Force core/auth
Remove-Item -Recurse -Force data/auth
```

---

### 5. Verification Post-Rollback

Following any rollback operation, verify system baseline integrity:
1. Run `python scratch/test_subphase_1_3_network_security.py` to confirm network loopback controls are active.
2. Confirm `server/server.py` starts without syntax errors.
3. Validate that `.env` files are not exposed.
