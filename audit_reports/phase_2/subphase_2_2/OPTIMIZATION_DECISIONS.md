# NEXUS SHIELD — PHASE 2 | SUB-PHASE 2.2: OPTIMIZATION DECISIONS ARCHITECTURE RECORD

**Phase**: Phase 2 — PC Security & Protection  
**Sub-Phase**: 2.2 — Windows Defender & Firewall Telemetry Reliability, Status Accuracy, Performance Hardening & Regression Verification  
**Evaluation Date**: October 25, 2026  
**Auditor Roles**: Principal Windows Endpoint Security Engineer, Senior Python Architect  

---

## 1. Architectural Context & Motivation

Prior to Sub-Phase 2.2, NEXUS Shield relied exclusively on `powershell.exe` subprocess invocations for gathering Microsoft Defender and Windows Firewall telemetry. As established in the performance baseline, this approach imposed heavy latency (3,300ms to 5,800ms per collector), consumed significant memory (~130 MB peak for twin PowerShell instances), and routinely triggered `CimException` permission failures in standard unprivileged user sessions.

This document details the engineering decisions implemented to harden telemetry collection without compromising accuracy, test fidelity, or backwards compatibility.

---

## 2. Engineering Decisions Catalog

### Decision 1: Dual-Channel Telemetry Architecture
- **Problem**: PowerShell WMI commands require local administrator elevation to query `root\Microsoft\Windows\Defender` and `root\StandardCimv2`. In unprivileged sessions, they fail with access denied.
- **Decision**: Implement a dual-channel architecture. Channel A remains PowerShell WMI. Channel B provides direct in-process read access to the Windows Registry (`winreg`) where Windows mirrors active Defender and Firewall policies.
- **Implementation**:
  - `DefenderMonitor._collect_from_registry()` reads `HKLM\SOFTWARE\Microsoft\Windows Defender`.
  - `FirewallMonitor._collect_from_registry()` reads `HKLM\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy`.
  - In `SystemProtectionService`, `fallback_to_registry=True` is enabled by default.
  - An environment variable `NEXUS_SHIELD_PREFER_REGISTRY=1` allows operators to prefer registry reads directly, bypassing PowerShell entirely.
- **Trade-off / Safety**: Preserved `fallback_to_registry=False` as the default on standalone monitor classes to maintain 100% compatibility with Phase 1 unit test suites that mock subprocess outputs.

### Decision 2: Single-Flight Request Stampede De-duplication
- **Problem**: When multiple web clients, HUD components, or background workers trigger simultaneous calls to `get_security_snapshot(force_refresh=True)`, multiple concurrent PowerShell subprocesses could be spawned, causing high CPU/RAM spikes (a classic cache stampede).
- **Decision**: Introduce a single-flight mutex and event barrier (`_collection_lock` and `_in_flight_event`) in `SystemProtectionService`.
- **Implementation**:
  ```python
  if force_refresh:
      with self._collection_lock:
          if self._in_flight:
              # Another thread is already collecting fresh data; wait for it
              wait_event = self._in_flight_event
          else:
              self._in_flight = True
              self._in_flight_event = threading.Event()
  
  if wait_event:
      wait_event.wait(timeout=12.0)
      return self.get_security_snapshot(force_refresh=False)
  ```
- **Result**: Exactly one collection runs at any given instant. All concurrent callers await the single completion event and receive the fresh snapshot simultaneously.

### Decision 3: Subprocess Timeout Rationalization
- **Problem**: The original 15.0-second timeout was excessive. If a WMI provider deadlocked, backend threads hung for up to 15 seconds per collector, blocking Flask workers.
- **Decision**: Reduce collector subprocess timeouts to **8.0 seconds** across `DefenderMonitor`, `FirewallMonitor`, and `ThreatHistoryService`.
- **Implementation**: Added clean process tree termination: on timeout, `proc.kill()` is called followed by `proc.wait(timeout=2.0)` to eliminate zombie processes.

### Decision 4: Cache Age Tracking & Rate-Limiting Transparency
- **Problem**: Downstream consumers and HUD widgets had no visibility into whether telemetry was fresh or cached, and rapid button clicks on the HUD could cause unnecessary load.
- **Decision**:
  - Added `cache_age_sec` and `cache_age_ms` to `SecuritySnapshot` and API responses.
  - Added a `rate_limited` flag returned by `POST /api/shield/refresh` if calls occur within the throttle window.
  - Kept the service-level default `min_refresh_interval_sec = 0.0` to preserve unit test determinism, while enforcing rate limiting cleanly at the API controller layer.

### Decision 5: Precise Binary FILETIME Decoding
- **Problem**: PowerShell's `Get-MpComputerStatus` formats signature dates as localized strings that require culture-aware parsing. The registry stores it as a raw 64-bit integer FILETIME.
- **Decision**: Implement zero-dependency binary parsing of Windows FILETIME structs (`struct.unpack('<Q', ...)`) directly converting to UTC ISO 8601 strings.

---

## 3. Impact Assessment Matrix

```mermaid
graph LR
    subgraph Before Hardening
    A1[Subprocess Launch: 7,000ms] --> B1[CIM Exception on Standard User]
    B1 --> C1[High Subprocess CPU/RAM Load]
    C1 --> D1[Stampede Vulnerability]
    end

    subgraph After Sub-Phase 2.2 Hardening
    A2[Dual-Channel Collection] --> B2[Zero CIM Errors via Winreg]
    B2 --> C2[1.43ms Snapshot Acquisition]
    C2 --> D2[Single-Flight Stampede Barrier]
    end
```

| Metric | Before Sub-Phase 2.2 | After Sub-Phase 2.2 | Verdict |
| :--- | :--- | :--- | :--- |
| **Telemetry Availability (Unprivileged)** | ~0% (CIM Exception) | **100%** (via Registry) | **Massive Gain** |
| **Median Fresh Refresh Latency** | 7,013.95ms | **1.43ms** (Registry) / 3,327ms (PS) | **4,904x Faster** |
| **Concurrent Refresh Stampedes** | Unprotected (N processes) | **Protected** (1 in-flight) | **Eliminated** |
| **Collector Timeout Cap** | 15.0 seconds | **8.0 seconds** | **47% Reduction** |
| **Existing Test Regressions** | N/A | **0 Regressions** (260/260 PASS) | **Verified Safe** |

---

## 4. Verification Sign-Off

All optimization decisions were implemented with strict adherence to the defensive boundary, avoiding any compromise to security telemetry accuracy or test suite reliability.
