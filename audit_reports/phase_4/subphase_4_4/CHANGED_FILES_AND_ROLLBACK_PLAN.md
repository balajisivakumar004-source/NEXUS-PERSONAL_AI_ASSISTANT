# NEXUS PHASE 4.4 — CHANGED FILES AND ROLLBACK PLAN

## 1. Inventory of Changed Production Files

| File Path | Nature of Change | Lines Added | Lines Deleted | Scope |
|---|---|:---:|:---:|---|
| `server/server.py` | Static asset ETag & Cache-Control headers | +22 | -6 | Low-risk static route enhancement |
| `server/sync_manager.py` | In-memory stat-validated cache, 2ms polling, string serialization | +43 | -5 | Low-risk conversation persistence optimization |

---

## 2. Inventory of Changed Test & Benchmarking Files

| File Path | Nature of Change | Purpose |
|---|---|---|
| `tests/test_browser_smoke.py` | Added `--disable-extensions`, `--no-sandbox` to chromium launch args | Prevents third-party antivirus browser injection hang |
| `tests/test_phase4_3_accessibility_and_polling.py` | Added `--disable-extensions`, `--no-sandbox` and tuned modal focus wait | Eliminates host browser extension interference and timing flake |
| `scratch/measure_all_phase4_4_metrics.py` | Benchmark harness for Phase 4.4 metrics | Reproducible measurement script for Sections A–Q |
| `scratch/phase4_4_measured_metrics.json` | Recorded empirical metrics JSON | Baseline artifact |

---

## 3. Rollback Plan

If any regression or unexpected behavior arises from Phase 4.4 modifications:

### 3.1 Targeted Rollback of Storage Cache (`server/sync_manager.py`)
Run:
```bash
git checkout 9433c68 -- server/sync_manager.py
```
This restores the direct-to-disk `json.dump` implementation with 10 ms polling without affecting static caching or browser test suites.

### 3.2 Targeted Rollback of Static Asset Caching (`server/server.py`)
Run:
```bash
git checkout 9433c68 -- server/server.py
```
This reverts `serve_static` to unconditional `no-cache, no-store, must-revalidate` response headers.

### 3.3 Full Phase 4.4 Rollback
To restore the repository state to the exact Phase 4.3 baseline:
```bash
git restore --staged .
git restore .
git checkout 9433c68
```
All owner databases (`data/conversations.json`, `data/nexus_memory.json`, `data/nexus_shield.db`, `data/auth/sessions.db`) are already 100% invariant, requiring zero database restoration actions.
