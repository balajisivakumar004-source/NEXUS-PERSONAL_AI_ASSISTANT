# NEXUS Shield Sub-Phase 2.4 Audit Report: Multi-Signal Correlation Engine
## Entity Clustering, Cross-Domain Matching Windows & Replay Deduplication

**Report Date**: 2026-10-25  
**Author**: Security Event Correlation Engineer & Senior Python Specialist  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

The `CorrelationEngine` (`core/system_protection/correlation_engine.py`) aggregates disparate `SecuritySignal` instances into coherent, entity-centric `SignalCluster` objects. Key hardening enhancements implemented in Sub-Phase 2.4:
1. **Multi-Domain Entity Resolution**:
   - Process entities (`proc_{norm_path}`)
   - Startup items (`startup_{norm_path}`)
   - Scheduled tasks (`task_{norm_path}`)
   - Windows services (`service_{norm_path}`)
   - USB devices (`usb_{pseudo_id}`)
   - User accounts (`account_{username}`)
   - Host system posture (`sys_{host}`)
2. **Cross-Domain Path Matching**:
   - Compares executable binaries across process execution, startup targets, scheduled task actions, and service binary paths.
   - When paths or base filenames match within temporal windows, signals merge into a single correlated cluster.
3. **Temporal Correlation Windows**:
   - `WINDOW_PROCESS_STARTUP = 600.0s` (10 minutes) for execution + persistence.
   - `WINDOW_USB_PROCESS = 600.0s` (10 minutes) for peripheral insertion + execution.
   - `WINDOW_LOGIN_BURST = 300.0s` (5 minutes) for authentication bursts + unlock/lockout.
   - `WINDOW_POSTURE = 1800.0s` (30 minutes) for environmental posture.
4. **Out-of-Order Timestamps & Replay Deduplication**:
   - Signals arriving chronologically out-of-order safely expand both `created_at_utc` and `updated_at_utc` bounds without data corruption.
   - Replayed events sharing the same signal type and evidence event IDs are rejected from double-counting.

---

### 2. Architecture & Data Structures

```python
@dataclass
class SignalCluster:
    cluster_id: str
    subject_type: str
    subject_id: Optional[str]
    subject_label: str
    created_at_utc: datetime
    updated_at_utc: datetime
    signals: List[SecuritySignal] = field(default_factory=list)

    def add_signal(self, signal: SecuritySignal) -> None:
        # Prevent replayed duplicate event stacking
        for s in self.signals:
            if s.id == signal.id:
                return
            if s.signal_type == signal.signal_type and s.subject_id == signal.subject_id:
                if s.evidence_event_ids and set(s.evidence_event_ids) == set(signal.evidence_event_ids):
                    return

        self.signals.append(signal)
        if signal.timestamp_utc > self.updated_at_utc:
            self.updated_at_utc = signal.timestamp_utc
        if signal.timestamp_utc < self.created_at_utc:
            self.created_at_utc = signal.timestamp_utc
```

---

### 3. Verification Evidence

- `test_23` (Process + Startup): PASS.
- `test_24` (Process + Scheduled Task): PASS.
- `test_25` (Process + Windows Service): PASS.
- `test_26` (Lockout + Failed Logins): PASS.
- `test_27` (USB + Temp Execution): PASS.
- `test_28` (Out-of-Order Timestamps): PASS.
- `test_29` (Replayed Event Deduplication): PASS.
- `scripts/verify_subphase_2_4_live.py`: PASS (all 16 checks confirmed).
