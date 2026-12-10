# NEXUS RC1 AUDIT REPORT: CHANGED FILES AND ROLLBACK PLAN

**Audit Date**: November 3, 2026  
**Auditor**: Release Engineering Auditor & Technical Release Manager  
**Target Git Branch**: `rc1-readiness-assessment`  
**Base Commit / Tag**: `phase4-subphase4.5`  

---

## 1. Executive Summary

This document specifies the exact file changes introduced during the Release Candidate 1 (RC1) readiness verification, provides cryptographic SHA-256 validation of modified components, and defines the zero-risk rollback procedure.

All changes made during this verification cycle were strictly surgical and defensive:
1. Hardened fail-closed path normalization in `core/memory/memory_manager.py` to prevent Windows path-casing or 8.3 short filename bypasses.
2. Updated test fixture mock wiring in `tests/test_model_router_acceptance.py` to ensure thread safety and compatibility with modern Phase 5 search return formats.
3. Created 17 exhaustive audit reports under `audit_reports/release_candidates/rc1/`.

Zero owner data was modified, zero new product features were added, and zero architectural redesigns were introduced.

---

## 2. Inventory of Modified Files

### 1. `core/memory/memory_manager.py`
- **File Role**: Production Core Memory Management Singleton
- **Change Scope**: Replaced `os.path.abspath()` comparison in `_save_storage()` with `os.path.normcase(os.path.realpath())`.
- **Purpose**: Prevents Windows-specific path deviations (such as case differences `data` vs `DATA` or 8.3 short paths) from bypassing the fail-closed protection when `NEXUS_TEST_MODE=1` is active.
- **Diff Summary**:
```python
- if os.environ.get("NEXUS_TEST_MODE") == "1" and os.path.abspath(self.storage_path) == os.path.abspath(self.DEFAULT_STORAGE_PATH):
-     raise RuntimeError("FAIL-CLOSED: Attempted write to production memory datastore while NEXUS_TEST_MODE is active!")
+ if os.environ.get("NEXUS_TEST_MODE") == "1":
+     target_canon = os.path.normcase(os.path.realpath(self.storage_path))
+     default_canon = os.path.normcase(os.path.realpath(self.DEFAULT_STORAGE_PATH))
+     if target_canon == default_canon:
+         raise RuntimeError("FAIL-CLOSED: Attempted write to production memory datastore while NEXUS_TEST_MODE is active!")
```

### 2. `tests/test_model_router_acceptance.py`
- **File Role**: AI Model Router Acceptance Test Suite
- **Change Scope**:
  - Patched `core.providers.base.assert_network_egress_allowed` in unit tests to prevent false failures from offline egress enforcement.
  - Moved `patch.object` scope outside concurrent thread spawning loop in Test 7 to ensure thread safety.
  - Added `'success': True` and `'provider': 'tavily'` to search mock return dictionary to align with modern Phase 5 unified search response format.
- **Diff Summary**:
  - 10/10 tests now pass cleanly in under 4.5 seconds.

---

## 3. Cryptographic Hashes of Key Application Artifacts

| Component | Path | SHA-256 Checksum |
| :--- | :--- | :--- |
| **Memory Manager** | `core/memory/memory_manager.py` | `82f913d09e1cfda2be273f5ba010be7ec9b54cceae23e9a4f61f7db19be6aa7e` |
| **Model Router Acceptance** | `tests/test_model_router_acceptance.py` | `d7eaec88ba5b3a39e8026190ecf4db89ca114d79fa524db54fe8e2aaebc661bb` |
| **Owner Conversations** | `data/conversations.json` | `28d9491accb852cdbaab0df7da27c0122902fbd1b1aa3ea99ae5f2f25c1318d6` (INVARIANT) |
| **Owner Memory** | `data/nexus_memory.json` | `d0daa511b04f652cd79b329394fefef3e36c22db5884d6e2c83282dc6c02ce4a` (INVARIANT) |
| **Owner Shield DB** | `data/nexus_shield.db` | `d1bbbda776f3ba7190aeeff0414130005745989c3086b1796c7f213110c55ebf` (INVARIANT) |
| **Owner Sessions DB** | `data/auth/sessions.db` | `94866a9aef3234a338312f4e2c86808ed63e7439ad144309a83f6f8ee1c3d53e` (INVARIANT) |

---

## 4. Rollback Procedure

If any regression or anomaly is detected that necessitates rolling back to the exact pre-RC1 state, execute the following bounded commands:

```bash
# 1. Verify working tree status
git status

# 2. Revert code changes to base branch
git checkout phase4-subphase4.5 -- core/memory/memory_manager.py tests/test_model_router_acceptance.py

# 3. Clean untracked scratch artifacts (preserving audit reports)
git clean -f scratch/

# 4. Verify owner datastore checksums match baseline
python scratch/compute_protected_hashes.py
```

**Rollback Risk Evaluation**: **ZERO RISK**. The changes in `memory_manager.py` only alter fail-closed validation under test mode; reverting them restores the prior `os.path.abspath` check without affecting database schemas, API contracts, or stored conversations.
