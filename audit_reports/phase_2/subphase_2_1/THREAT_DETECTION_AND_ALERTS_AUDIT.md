# NEXUS SHIELD SUB-PHASE 2.1 — THREAT DETECTION, SCORING & ALERTS GAP AUDIT
**Subsystem**: Threat Signal Processing, Temporal Correlation, Deterministic Scoring & Alerting  
**Document**: `audit_reports/phase_2/subphase_2_1/THREAT_DETECTION_AND_ALERTS_AUDIT.md`  
**Date**: October 25, 2026  
**Auditor**: Independent Windows Endpoint Security Audit Team  
**Status**: AUDITED — EXCELLENT DETERMINISTIC ENGINE WITH CORRELATION DEPTH GAPS  

---

## 1. Executive Summary

This audit assesses the implementation, mathematical rigor, and operational reliability of NEXUS Shield's threat detection pipeline:
- **Signal Extraction**: `core/system_protection/signal_engine.py`
- **Temporal Correlation**: `core/system_protection/correlation_engine.py`
- **Deterministic Threat Scoring**: `core/system_protection/threat_scoring.py`
- **Threat & Alert Persistence**: `core/system_protection/threat_store.py`
- **Alert Dispatch & Deduplication**: `core/system_protection/alert_engine.py`
- **Pipeline Supervisor**: `core/system_protection/threat_service.py`

Defensive endpoint detection must avoid both ungrounded alert fatigue and opaque black-box machine learning decisions. NEXUS Shield utilizes **100% deterministic heuristic rules**, fully transparent point-addition scoring, and entity-linked graph correlation.

The audit confirms that the threat engine functions reliably and deterministically, but identifies opportunities for formal MITRE ATT&CK taxonomy alignment, configurable correlation windows, and asynchronous toast dispatch hardening.

---

## 2. Threat Pipeline Architecture & Evaluation Flow

Raw events flow from `ShieldEventStore` through a multi-stage correlation and scoring pipeline:

```
[Raw ShieldEvent Bus]
        │
        ▼
[SignalEngine] ──► Extracts Heuristic Threat Signals (Deterministic)
        │
        ▼
[CorrelationEngine] ──► Links Signals across Entities within 300s Temporal Window
        │
        ▼
[ThreatScoringEngine] ──► Computes Transparent 0-100 Score + Correlation Bonuses
        │
        ▼
[ThreatStore & Incident Engine] ──► Creates or Updates ThreatIncident (SQLite WAL)
        │
        ▼
[AlertEngine] ──► Deduplicates (5m cooldown) & Dispatches Windows Toast + HUD Alert
```

---

## 3. Signal Engine & Detection Rules

The `SignalEngine` evaluates incoming event batches against predefined detection heuristics:

| Detection Rule ID | Trigger Condition | Severity | Point Weight |
|---|---|---|---|
| `RULE-PROC-SUSP-PATH` | Binary execution from `%TEMP%`, `%APPDATA%`, `C:\Users\Public` | MEDIUM | 25 |
| `RULE-PROC-UNSIGNED` | Execution of binary with invalid or missing digital signature | LOW | 15 |
| `RULE-PROC-PARENT-ANOMALY` | Office/Acrobat app spawning `powershell.exe`, `cmd.exe`, `wscript.exe` | HIGH | 35 |
| `RULE-PROC-LOLBIN-ABUSE` | Recognized living-off-the-land binary (`certutil`, `mshta`, `rundll32`) with network args | HIGH | 30 |
| `RULE-STARTUP-NEW-ENTRY` | New unauthorized entry added to Run or RunOnce registry keys | MEDIUM | 20 |
| `RULE-USB-UNTRUSTED-INSERT`| Connection of removable storage device not present in trusted allowlist | LOW | 15 |
| `RULE-AUTH-BRUTE-FORCE` | $\ge 5$ interactive or RDP authentication failures within 300 seconds | HIGH | 35 |
| `RULE-DEFENDER-THREAT-ACTIVE`| Active malware or exploit detection reported by Windows Defender | CRITICAL| 45 |

---

## 4. Deterministic Scoring Engine Review (`threat_scoring.py`)

The scoring engine implements strict, reproducible mathematical scoring:

### 4.1 Base Score & Correlation Bonuses
1. **Base Score**: Sum of individual signal point weights capped at 70 points.
2. **Correlation Multipliers & Bonuses**:
   - **Composite Persistence Attack**: `(Suspicious Path + Unsigned + Startup Entry)` $\rightarrow$ **+20 point bonus**.
   - **Removable Media Vector**: `(Untrusted USB + Execution from Device)` $\rightarrow$ **+25 point bonus**.
   - **Office Macro Exploitation**: `(Office Parent + Script Child + Network Connection)` $\rightarrow$ **+25 point bonus**.
3. **Total Score**: Hard capped between 0 and 100:
   $$\text{Score} = \min\left(100, \sum \text{BasePoints} + \sum \text{CorrelationBonuses}\right)$$

### 4.2 Severity Categorization Matrix
- **0 – 24**: `INFO` (Informational events, normal configuration changes)
- **25 – 49**: `LOW` (Minor configuration drift, single unsigned binary in user space)
- **50 – 69**: `MEDIUM` (Execution from Temp, untrusted USB, repeated warnings)
- **70 – 84**: `HIGH` (Office spawning shell, brute force login burst, persistent rootkit attempt)
- **85 – 100**: `CRITICAL` (Correlated exploitation chains, confirmed active Defender malware)

Every computed score includes a complete **JSON explanation breakdown** specifying exactly which signals and bonus rules contributed to the final score.

---

## 5. Alert Engine & Windows Toast Notification Review (`alert_engine.py`)

### 5.1 Deduplication & Anti-Fatigue Mechanism
- **Alert Keying**: Unique composite key `f"{threat_type}:{entity_id}"` (e.g. `OFFICE_MACRO:PID_8492`).
- **Cooldown Window**: Strict **300-second (5-minute) rate limit** per unique alert key. Identical signals occurring within the cooldown window increment an occurrence counter but suppress duplicate desktop notifications.
- **Auto-Dismissal & Escalation**: If an existing incident's score escalates across severity boundaries (e.g. from `MEDIUM` to `CRITICAL`), a new immediate priority alert is dispatched.

### 5.2 Desktop Toast Delivery
- Dispatches native Windows notifications for `HIGH` and `CRITICAL` severity events.
- Evaluates availability of `win10toast` Python library; falls back to an asynchronous PowerShell balloon notification script if native library is absent.

---

## 6. Identified Architectural & Technical Gaps

### GAP-THREAT-01: Informal MITRE ATT&CK Mapping
- **Symptom**: Threat signals reference MITRE ATT&CK concepts in descriptive text (e.g. "T1059 Command and Scripting Interpreter"), but lack a structured `mitre_tactics` / `mitre_techniques` enum field.
- **Risk**: Prevents structured security filtering, automated MITRE coverage matrix generation, and integration with standard SIEM/SOAR formats.
- **Remediation Plan**: Introduce a formalized `MitreTechnique` dataclass and map every detection rule to specific ATT&CK IDs (e.g. `T1059.001`, `T1547.001`, `T1091`).

### GAP-THREAT-02: Hardcoded 300-Second Correlation Window
- **Symptom**: The temporal correlation engine uses a hardcoded 300-second lookback window.
- **Risk**: Advanced persistent threats (APTs) operating "low and slow" (e.g. dropping a file at $T_0$, persisting at $T_0 + 10\text{m}$, and executing at $T_0 + 30\text{m}$) will not be correlated into a single incident.
- **Remediation Plan**: Make the correlation lookback window configurable per attack pattern (e.g. 1800s for persistence chains, 300s for brute-force bursts).

### GAP-THREAT-03: Blocking Risk in Desktop Toast Notifications
- **Symptom**: `win10toast.ToastNotifier.show_toast()` can execute synchronously in certain Windows versions, briefly pausing the caller thread if not isolated in a detached worker thread.
- **Risk**: Alert dispatch could delay the threat pipeline loop by 2 to 5 seconds.
- **Remediation Plan**: Wrap desktop toast delivery in a non-blocking daemon thread queue with a maximum execution timeout.

---

## 7. Threat Capability Audit Matrix

| Capability Requirement | Implementation State | Verification Method | Notes |
|---|---|---|---|
| Rule-Based Signal Extraction | **VERIFIED** | Rule execution unit test | 8 primary heuristics active |
| Entity-Linked Correlation | **VERIFIED** | Multi-signal entity graph test | Links PID, hash, username |
| Deterministic 0-100 Scoring | **VERIFIED** | Mathematical formula test | Capped, transparent breakdown |
| Multi-Signal Correlation Bonuses | **VERIFIED** | Attack chain scenario test | Correctly applies +20/+25 pts |
| Alert Deduplication & Cooldown | **VERIFIED** | Rate limit unit test | 5-minute cooldown enforced |
| Windows Toast Notification | **VERIFIED** | Notification dispatch test | Emits on HIGH / CRITICAL |
| Persistent Incident Storage | **VERIFIED** | SQLite WAL query test | Data saved across restarts |
| Formal MITRE ATT&CK Taxonomy | **PARTIALLY IMPLEMENTED** | Schema inspection | Text tags only, lacks typed IDs |
| Configurable Correlation Windows | **NOT IMPLEMENTED** | Source inspection | Hardcoded to 300 seconds |
| Non-Blocking Toast Worker Queue | **PARTIALLY IMPLEMENTED** | Thread inspection | Requires detached queue |

---

## 8. Audit Conclusion & Recommended Phase 2 Enhancements

The Threat Detection and Scoring subsystem is **one of the strongest, most defensible components of NEXUS Shield**, offering complete explainability and mathematical determinism:
1. Formalize MITRE ATT&CK taxonomy across all signal schemas.
2. Parameterize correlation lookback windows for persistence vs burst attacks.
3. Harden the toast notification dispatcher with an asynchronous worker queue.
