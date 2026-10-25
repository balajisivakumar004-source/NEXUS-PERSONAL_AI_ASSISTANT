# NEXUS SHIELD — PHASE 2 | SUB-PHASE 2.2: COLLECTOR LIFECYCLE & THREAD SAFETY VERIFICATION

**Phase**: Phase 2 — PC Security & Protection  
**Sub-Phase**: 2.2 — Windows Defender & Firewall Telemetry Reliability, Status Accuracy, Performance Hardening & Regression Verification  
**Evaluation Date**: October 25, 2026  
**Auditor Roles**: Reliability and Observability Engineer, Senior Python Systems Engineer  

---

## 1. Executive Summary

Telemetry collection in a desktop AI assistant runs in a concurrent multi-threaded environment where user requests, UI polling, and background monitoring routines access shared protection services. 

Sub-Phase 2.2 audited and hardened the full lifecycle of `DefenderMonitor`, `FirewallMonitor`, and `SystemProtectionService`, verifying thread safety, subprocess containment, zombie process prevention, and unhandled exception barriers.

---

## 2. Subprocess Lifecycle & Process Containment

```mermaid
sequenceDiagram
    participant Worker as Flask Worker Thread
    participant Monitor as Defender / Firewall Monitor
    participant Subprocess as powershell.exe Process
    
    Worker->>Monitor: collect_status(timeout=8.0)
    Monitor->>Subprocess: Popen(powershell.exe)
    alt Subprocess Finishes within 8.0s
        Subprocess-->>Monitor: stdout JSON & exit code 0
        Monitor-->>Worker: DefenderStatus / FirewallStatus
    else Timeout (> 8.0s)
        Monitor->>Subprocess: proc.kill() (SIGKILL / TerminateProcess)
        Monitor->>Subprocess: proc.wait(timeout=2.0)
        Note over Subprocess: Terminated, handles closed
        Monitor-->>Worker: Status: COLLECTION_ERROR / Registry Fallback
    end
```

### Process Lifecycle Guarantees:
1. **Explicit 8.0-Second Boundary**:
   Subprocess invocations specify `timeout=8.0` (down from 15.0s).
2. **Deterministic Process Termination**:
   If a subprocess exceeds the timeout, the collector immediately executes `proc.kill()` and follows with `proc.wait(timeout=2.0)`. This guarantees that stalled WMI queries do not leave orphan `powershell.exe` instances running in the background.
3. **Stream Pipe Drainage**:
   Standard error and standard output streams are drained with clean buffer caps, preventing OS pipe buffer deadlocks.
4. **Environment Isolation**:
   Subprocesses are spawned with `env=clean_env` and `-NoProfile`, preventing user profile scripts (`$PROFILE`) from executing arbitrary external commands or slowing down execution.

---

## 3. Thread Safety & Single-Flight Synchronization

To prevent cache stampedes when multiple clients or background routines request a fresh snapshot simultaneously, `SystemProtectionService` implements a single-flight mutex pattern:

```python
class SystemProtectionService:
    def __init__(self, ...):
        self._lock = threading.Lock()
        self._collection_lock = threading.Lock()
        self._in_flight = False
        self._in_flight_event: Optional[threading.Event] = None
```

### Lifecycle Walkthrough:
1. **Thread A** enters `get_security_snapshot(force_refresh=True)`. It acquires `_collection_lock`, sees `_in_flight == False`, sets `_in_flight = True`, initializes `_in_flight_event = threading.Event()`, and releases `_collection_lock`.
2. **Thread B** enters concurrently with `force_refresh=True`. It acquires `_collection_lock`, sees `_in_flight == True`, grabs reference to `_in_flight_event`, and releases `_collection_lock`.
3. Thread B blocks on `wait_event.wait(timeout=12.0)`.
4. Thread A completes collection, stores the new snapshot in cache, updates `_last_snapshot_time`, sets `_in_flight = False`, and signals `_in_flight_event.set()`.
5. Thread B unblocks, reads the freshly updated cache with zero redundant subprocess spawning, and returns immediately.

---

## 4. Exception Containment & Resilience Boundary

All collection paths are wrapped in exhaustive exception boundaries to prevent uncaught exceptions from propagating to Flask web endpoints:

| Exception Class | Handling Behavior | Resulting Status |
| :--- | :--- | :--- |
| `subprocess.TimeoutExpired` | Subprocess terminated, logged to audit trail | Fallback to registry or `COLLECTION_ERROR` |
| `subprocess.SubprocessError` | Logged with stderr details | Fallback to registry or `COLLECTION_ERROR` |
| `json.JSONDecodeError` | Invalid stdout trapped, raw content logged | Fallback to registry or `COLLECTION_ERROR` |
| `winreg.error` / `OSError` | Registry access denial or missing key trapped | `COLLECTION_ERROR` (never crashes) |
| `KeyError` / `ValueError` | Attribute extraction anomaly trapped | `UNKNOWN` with descriptive error |

Under no circumstances does a collection failure trigger an HTTP 500 Internal Server Error or crash the NEXUS daemon.

---

## 5. Verification Matrix

| Test Scenario | Test Implementation | Verified Behavior |
| :--- | :--- | :--- |
| **Subprocess Timeout** | `test_defender_timeout_produces_collection_error` | Terminated cleanly at timeout, returned `COLLECTION_ERROR` |
| **Malformed JSON** | `test_defender_corrupt_json_handled` | Caught gracefully, error message recorded |
| **Concurrent Refresh** | `test_concurrent_refresh_single_flight` | 10 concurrent threads executed with exactly 1 collection |
| **Registry Access Error** | `test_registry_failure_returns_collection_error` | Caught `OSError`, returned `COLLECTION_ERROR` |
| **Missing PowerShell** | `test_defender_missing_powershell_executable` | Caught `FileNotFoundError`, returned `COLLECTION_ERROR` |

Collector lifecycle containment has been thoroughly tested and confirmed leak-free, stall-free, and thread-safe.
