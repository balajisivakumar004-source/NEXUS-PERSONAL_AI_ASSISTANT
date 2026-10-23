# NEXUS SHIELD — WINDOWS SECURITY STATUS ACCURACY AUDIT & REMEDIATION REPORT
**Sub-Phase**: Phase 1 Posture Hardening & Telemetry Integrity  
**Date**: October 22, 2026  
**Status**: COMPLETE & VERIFIED  

---

## 1. ROOT-CAUSE ANALYSIS

### The Reported Discrepancy
On the target Windows 11 host, native PowerShell commands reported active security protection:
- `Get-MpComputerStatus`: `AMServiceEnabled = True`, `AntivirusEnabled = True`, `RealTimeProtectionEnabled = True`
- `Get-NetFirewallProfile`: `Domain = True` (1), `Private = True` (1), `Public = True` (1)

However, NEXUS Shield displayed:
- **Windows Defender Antivirus**: `Inactive/Degraded`
- **Real-Time Protection**: `Disabled`
- **Windows Firewall**: `Degraded`

### Root Causes Identified
Four distinct, interlocking failure modes in the collection, normalization, intelligence synthesis, and HUD presentation layers caused healthy security states to be converted into degraded/disabled alerts:

1. **Method & Attribute Interface Mismatch in Intelligence Layer**:
   - `core/system_protection/intelligence/evidence_retriever.py` called `self.protection_service.get_snapshot()` and accessed `snapshot.timestamp_utc`, `def_stat.definitions_outdated`, and `fw_stat.all_profiles_active`.
   - `SystemProtectionService` implemented `get_security_snapshot()` (not `get_snapshot()`), `SecuritySnapshot` implemented `checked_at` (not `timestamp_utc`), and `DefenderStatus` / `FirewallStatus` lacked helper properties `definitions_outdated` and `all_profiles_active`.
   - As a result, calling `_retrieve_posture_evidence()` raised an `AttributeError`, caught by the fallback block which returned only `E_ERR`. No `defender_status` or `firewall_status` evidence records were generated.

2. **Falsy Coercion & Missing Error States in Explanation Engine**:
   - In `core/system_protection/intelligence/explanation_engine.py`:
     ```python
     def_state = "Active" if (def_ev and def_ev.metadata.get("antivirus_enabled")) else "Inactive/Degraded"
     rtp_state = "Active" if (def_ev and def_ev.metadata.get("real_time_protection_enabled")) else "Disabled"
     fw_state = "Active" if (fw_ev and fw_ev.metadata.get("all_profiles_active")) else "Degraded"
     ```
   - When evidence was missing (or when telemetry query timed out or failed), Python evaluated `None` / missing keys as falsy.
   - Missing evidence was directly converted into **`Inactive/Degraded`**, **`Disabled`**, and **`Degraded`**, completely bypassing `UNKNOWN` or `COLLECTION_ERROR` states.

3. **Subprocess Concurrency & Tight Timeout Triggering False Failures**:
   - `SystemProtectionService` concurrently spawned three independent `powershell.exe` subprocesses using `ThreadPoolExecutor(max_workers=3)`.
   - Spawning 3 concurrent PowerShell instances on Windows cold start caused process contention; execution time routinely reached 3.5s–7.5s.
   - The default timeout was `6.0s`. Any slight latency spike caused `subprocess.TimeoutExpired`, marking telemetry as unavailable (`available=False`).

4. **HUD Degraded Fallback on Null Values**:
   - In `ultron_hud.html`, `fwStatusBadge` evaluated `(fw.domain_enabled && fw.private_enabled && fw.public_enabled)`. When values were `null`, it fell through to `else { fwStatusBadge.textContent = 'DISABLED / OFF'; }`.
   - In `renderFwProfile`, `const enabled = Boolean(profile.enabled);` converted `null` into `false`, rendering `OFF / DISABLED` in red for healthy profiles whose telemetry was transiently unreachable.

---

## 2. ARCHITECTURAL CHANGES ACROSS ALL LAYERS

| Layer | File | Remediation Implemented |
| :--- | :--- | :--- |
| **Data Models** | `core/system_protection/models.py` | Added `ProtectionTelemetryStatus` enum (`ENABLED`, `DISABLED`, `PARTIAL`, `UNKNOWN`, `COLLECTION_ERROR`). Added properties `definitions_outdated`, `all_profiles_active`, `any_profile_active`, `domain_profile`, `private_profile`, `public_profile`, `timestamp_utc`, and `stale`. |
| **Defender Collector** | `core/system_protection/defender_monitor.py` | Increased timeout from 6.0s to 15.0s. Added strict boolean conversion handling strings (`"True"`, `"1"`, `"yes"`, `"False"`, `"0"`, `"2"`, `"no"`, `None`). Explicitly sets `status=ProtectionTelemetryStatus.COLLECTION_ERROR.value` on non-zero exit or timeout, and `UNKNOWN` on empty output. |
| **Firewall Collector** | `core/system_protection/firewall_monitor.py` | Increased timeout from 6.0s to 15.0s. Enhanced `_to_bool` for Windows NetSecurity integer and string representations. Explicitly computes `status` (`ENABLED`, `DISABLED`, `PARTIAL`, `UNKNOWN`, `COLLECTION_ERROR`). |
| **Threat Collector** | `core/system_protection/threat_history.py` | Increased timeout from 6.0s to 15.0s to prevent concurrent cold-start timeouts. |
| **Health Evaluator** | `core/system_protection/security_health.py` | Separated collection errors (`category="telemetry"`) from actual security disabled events (`category="antivirus"` / `"firewall"`). Never marks Real-Time Protection disabled when telemetry is unreachable. |
| **Service & Cache** | `core/system_protection/service.py` | Added alias `get_snapshot()` for `get_security_snapshot()`. Implemented last-known-good telemetry fallback caching (120s TTL): transient query timeouts preserve recent valid telemetry with `stale: True` warning rather than dropping to Degraded/Disabled. |
| **Evidence Retriever** | `core/system_protection/intelligence/evidence_retriever.py` | Fixed method call to `get_security_snapshot()`, aligned attribute access (`checked_at`, `definitions_outdated`, `all_profiles_active`). Properly captures `UNKNOWN` and `COLLECTION_ERROR` statuses. |
| **Explanation Engine** | `core/system_protection/intelligence/explanation_engine.py` | Strict four-state classification: `Active` (True), `Disabled` (False), `Unknown` (None/Error), `Unknown (Telemetry Timeout)`. Never converts missing evidence into `Disabled`. |
| **HUD Presentation** | `ultron_hud.html` | Updated `renderShieldUI` and `renderFwProfile`. Distinguishes `null`/`undefined` from `false`. Displays `TELEMETRY UNKNOWN` or `TIMEOUT / RETRYING` in dim grey (`var(--text-dim)`), reserving bright red for verified disabled states. |

---

## 3. STATE MAPPING TABLE

| Component | Raw PowerShell / System State | Normalized Value | Telemetry Status | Evaluator Health Impact | Visible HUD Display | Explanation Engine Output |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Defender Antivirus** | `AntivirusEnabled = True` | `True` | `ENABLED` | 0 pts deducted | `ACTIVE` (Emerald) | `Windows Defender Antivirus: Active` |
| **Defender Antivirus** | `AntivirusEnabled = False` | `False` | `DISABLED` | -20 pts, AT_RISK | `DISABLED` (Red) | `Windows Defender Antivirus: Disabled` |
| **Defender RTP** | `RealTimeProtectionEnabled = True` | `True` | `ENABLED` | 0 pts deducted | `ACTIVE` (Emerald) | `Real-Time Protection: Active` |
| **Defender RTP** | `RealTimeProtectionEnabled = False` | `False` | `DISABLED` | -25 pts, AT_RISK | `DISABLED` (Red) | `Real-Time Protection: Disabled` |
| **Defender Query** | Timeout / Access Denied | `None`, error set | `COLLECTION_ERROR` | -40 pts (telemetry), ATTENTION | `TIMEOUT / RETRYING` or `UNKNOWN` (Dim) | `Windows Defender Antivirus: Unknown (Telemetry Timeout)` |
| **Firewall Profiles** | `Domain=1, Private=1, Public=1` | All `True` | `ENABLED` | 0 pts deducted | `ALL PROFILES ACTIVE` (Emerald) | `Windows Firewall: Active` |
| **Firewall Profiles** | `Domain=1, Private=1, Public=0` | Public `False` | `PARTIAL` | -10 pts (firewall), ATTENTION | `PARTIAL PROTECTION` (Amber) | `Windows Firewall: Partial` |
| **Firewall Profiles** | `Domain=0, Private=0, Public=0` | All `False` | `DISABLED` | -20 pts, AT_RISK | `DISABLED / OFF` (Red) | `Windows Firewall: Disabled` |
| **Firewall Query** | Timeout / Non-zero exit | `None`, error set | `COLLECTION_ERROR` | -20 pts (telemetry), ATTENTION | `TELEMETRY UNKNOWN` (Dim) | `Windows Firewall: Unknown (Telemetry Unreachable)` |

---

## 4. TELEMETRY TIMEOUT AND CACHING STRATEGY

1. **Query Timeout Scaling**:
   - Elevated individual monitor subprocess timeouts from `6.0s` to `15.0s`.
   - Elevated ThreadPool timeout to `17.0s` (`timeout_sec + 2.0s`).
   - This accommodates high-load Windows cold start without raising false timeouts.

2. **Dual-Tier Cache Strategy**:
   - **Tier 1 (Fast TTL Cache - 10s)**: Frequent polling requests within 10s return instantaneous in-memory clones with `cache_hit=True` and sub-millisecond response latency.
   - **Tier 2 (Stale Telemetry Resilience Fallback - 120s)**: If a scheduled or manual refresh encounters a transient timeout while valid telemetry was captured within the last 120s, the service retains the last known good telemetry, marks `stale: True`, and appends an informational warning without penalizing defense scores or misinforming the user.

---

## 5. UNIT TEST MATRIX AND RESULTS

A comprehensive test suite `tests/test_shield_status_accuracy.py` was created covering all 8 required scenarios plus explanation engine validation:

| Test ID | Scenario Tested | Mocked Condition | Expected Outcome | Result |
| :--- | :--- | :--- | :--- | :--- |
| `test_01` | All protection enabled | AV=True, RTP=True, FW Domain/Private/Public=1 | `ENABLED`, Score 100, `PROTECTED`, 0 deductions | **PASS** |
| `test_02` | Antivirus disabled | AV=False, RTP=True | `DISABLED`, Score deducted, State `AT_RISK` | **PASS** |
| `test_03` | Real-time protection disabled | AV=True, RTP=False | `DISABLED`, `Real-time protection is disabled` deduction | **PASS** |
| `test_04` | One firewall profile disabled | Domain=1, Private=1, Public=0 | `PARTIAL`, Public disabled deduction, Private/Domain intact | **PASS** |
| `test_05` | Missing PowerShell data | Output = `""` or `{}` | `UNKNOWN`, booleans are `None`, never claims disabled | **PASS** |
| `test_06` | Permission denied / non-zero exit | Returncode 1, `Access is denied (0x80070005)` | `COLLECTION_ERROR`, category `telemetry`, not `antivirus` | **PASS** |
| `test_07` | Malformed PowerShell output | Corrupt non-JSON stream | `COLLECTION_ERROR`, available=False | **PASS** |
| `test_08` | Timeout & stale cache fallback | `subprocess.TimeoutExpired(15.0)` | Caught as `COLLECTION_ERROR`, last good cached telemetry served | **PASS** |
| `test_09` | Explanation engine accuracy | Real/mock healthy telemetry | Answer reports `Active` for AV, RTP, FW; no degraded strings | **PASS** |
| `test_10` | Explanation engine on failure | Telemetry query timed out | Answer reports `Unknown`, never claims protection is `Disabled` | **PASS** |

**Execution Summary**:
```
Ran 10 tests in 0.077s
OK (100% Pass)
```

---

## 6. FULL REGRESSION TEST RESULTS ACROSS PHASES 1–5

All existing test suites across NEXUS Shield Phases 1–5 were executed against the modified codebase:

1. **Phase 1 Posture & System Protection (`scripts/test_nexus_shield_phase1.py`)**:
   - `Ran 24 tests in 12.511s — OK`
2. **Phase 2 Security Monitoring (`scripts/test_nexus_shield_phase2.py`)**:
   - `Ran 15 tests in 16.501s — OK`
3. **Phase 3 Threat Scoring & Alerting (`scripts/test_nexus_shield_phase3.py`)**:
   - `Ran 24 tests in 4.735s — OK`
4. **Phase 4 Policy & Defensive Actions (`scripts/test_nexus_shield_phase4.py`)**:
   - `Ran 35 tests in 3.458s — OK`
5. **Phase 5 Intelligence & Explanation Engine (`scripts/test_nexus_shield_phase5.py`)**:
   - `Ran 22 tests in 30.307s — OK`
6. **Authentication & First-Run Security (`tests/test_auth_first_run.py`)**:
   - `Ran 8 tests in 21.395s — OK`

**Total Automated Tests Passing**: **138 tests (100% Pass Rate)**.

---

## 7. ARCHITECTURAL BOUNDARY & SAFETY COMPLIANCE CONFIRMATION

- **Strict Defensive Boundary Preserved**: NEXUS Shield remains strictly read-only and defensive. No mutating commands (`Set-MpPreference`, `netsh advfirewall set`, registry writes) were introduced.
- **Zero OS Configuration Changes**: Windows Defender and Windows Firewall settings were not modified.
- **Truth in Telemetry Enforced**: Telemetry collection failures are never converted into false claims of user degradation or disabled protection.
- **Scope Contained**: No out-of-scope refactoring or modifications were made. Sub-Phase 1.6 has not been started.
