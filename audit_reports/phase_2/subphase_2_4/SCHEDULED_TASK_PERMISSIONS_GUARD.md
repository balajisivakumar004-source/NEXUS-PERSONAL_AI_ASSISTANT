# NEXUS Shield Sub-Phase 2.4 Audit Report: Scheduled Task Permissions Guard
## Mandatory Safeguard A: Fail-Closed Semantics, Continuity Tracking & False-Removal Prevention

**Report Date**: 2026-10-25  
**Author**: Principal Windows Endpoint Detection Engineer & Adversarial Security QA Lead  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

During Sub-Phase 2.3 live testing, querying the Windows Task Scheduler (`schtasks.exe /query /fo csv /v`) returned `UNAVAILABLE_DUE_TO_PERMISSIONS` on the non-elevated endpoint. In earlier code revisions, this inaccessible condition resulted in an empty inventory `{}` being returned, causing subsequent diff logic to interpret missing tasks as "deleted" and generating mass spurious `TASK_REMOVED` events.

In Sub-Phase 2.4, **Mandatory Safeguard A** was implemented to guarantee:
1. **Honest Inaccessible Semantics**: Permission failures, command timeouts, and collection errors return `None` (never empty dict `{}`).
2. **Drift Suppression**: Inaccessible states mark `_source_continuity_lost = True` and suppress all drift calculations (emitting exactly 0 events).
3. **Recovery Re-Baselining**: When collection access is restored after continuity loss, `_recovery_pending = True` causes the first successful poll to quietly establish the new baseline without generating fabricated change or removal alerts.
4. **Partial Inventory Protection**: If the inventory unexpectedly drops by more than 80% without an explicit error code, removals are suppressed to prevent false mass deletion alerts.
5. **Freshness Tracking**: Metadata exposes `last_successful_observation_utc`, `freshness_age_sec`, `is_expired` (`MAX_SNAPSHOT_AGE_SEC = 3600.0`), and `source_continuity_lost`.
6. **Alert Segregation**: Telemetry collection errors are categorized as `MONITOR_HEALTH_WARNING` and never escalate threat scores or generate malicious attacker alerts.

---

### 2. Architecture & Implementation

#### Code File: `core/system_protection/task_monitor.py`

```python
# Safeguard A Rule 1: Failed collection suppresses drift
if current is None:
    logger.debug(f"Scheduled task collection failed ({self._status}). Suppressing drift calculation.")
    self._source_continuity_lost = True
    return []

# Safeguard A Rule 2: Recovery pending establishes baseline without false alerts
if self._recovery_pending:
    logger.info("Task Scheduler source recovered. Re-establishing baseline without drift alerts.")
    self._baseline = {}
    for k, v in current.items():
        v.status = "Baseline"
        self._baseline[k] = v
    self._recovery_pending = False
    self._source_continuity_lost = False
    return []

# Safeguard A Rule 3: Partial inventory protection (>80% drop)
if (
    len(self._baseline) >= 10 and
    len(current) < (0.2 * len(self._baseline))
):
    logger.warning(
        f"Partial task inventory detected ({len(current)} vs baseline {len(self._baseline)}). "
        "Suppressing removals to avoid false alerts."
    )
    return []
```

---

### 3. Verification of 10 Mandatory Automated Scenarios

All 10 scenarios specified in the Safeguard A charter were implemented and verified in `tests/test_shield_threat_detection_and_safeguards.py`:

| Test Case | Scenario Description | Status | Evidence |
|---|---|---|---|
| `test_01` | Initial permission failure on cold start | **PASS** | Returns `None`, status `UNAVAILABLE_DUE_TO_PERMISSIONS`, 0 events, continuity lost = True. |
| `test_02` | Successful baseline followed by permission failure | **PASS** | Preserves existing baseline of 2 tasks, emits exactly 0 `TASK_REMOVED` events. |
| `test_03` | Transient failure followed by recovery | **PASS** | Re-baselines cleanly with 0 change or removal alerts emitted on recovery cycle. |
| `test_04` | Query timeout during schtasks execution | **PASS** | Gracefully handles timeout, marks status `TIMEOUT`, emits 0 events. |
| `test_05` | Consecutive permission failures | **PASS** | 5 consecutive failures preserve baseline, keep continuity lost = True, 0 removals. |
| `test_06` | Partial inventory protection (>80% drop) | **PASS** | Sudden drop from 20 to 2 items suppresses removals; emits 0 false deletion events. |
| `test_07` | Stale snapshot expiration | **PASS** | Snapshot older than 3600s sets `is_expired=True`, yet collection failure still emits 0 removals. |
| `test_08` | Monitor restart preserves honest status | **PASS** | Cold restart starts uninitialized with `UNINITIALIZED` / `UNAVAILABLE` status without claiming false data. |
| `test_09` | Case-insensitive and order-independent comparison | **PASS** | Tasks returned in reversed order with case variation produce 0 spurious change alerts. |
| `test_10` | Shield threat score unaffected by telemetry failure | **PASS** | Inaccessible task scheduler produces score < 40, level INFO/LOW; never CRITICAL. |

---

### 4. Live Windows Environment Validation

On the live Windows host (`python scripts/verify_subphase_2_4_live.py`):
```text
--- 1. Live Scheduled Task Monitor & Safeguard A Truthfulness ---
[PASS] Check 01: Scheduled Task status reported honestly
       -> Live Status: UNAVAILABLE_DUE_TO_PERMISSIONS (continuity_lost=True)
[PASS] Check 02: Live Task Monitor tick emits zero spurious removals
       -> Emitted 0 events during live tick
[PASS] Check 03: Task Monitor freshness and snapshot age tracked
       -> is_expired=True, age=None
```
Truthful state is confirmed: NEXUS Shield honestly reports `UNAVAILABLE_DUE_TO_PERMISSIONS` without fabricating data or misclassifying missing data as an attack.
