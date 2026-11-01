# NEXUS PHASE 4.4 — WINDOWS TELEMETRY ARCHITECTURE

## 1. System Protection Service Architecture

NEXUS Shield collects Windows endpoint security telemetry to present real-time defensive posture to the owner without executing privileged actions or exposing the host workstation.

The central telemetry coordinator is `SystemProtectionService` in `core/system_protection/service.py`:
- **Defender Monitor** (`defender_monitor.py`): Queries Windows Defender status via PowerShell `Get-MpComputerStatus` / WMI CIM cmdlets with fallback to registry introspection (`HKLM\SOFTWARE\Microsoft\Windows Defender`).
- **Firewall Monitor** (`firewall_monitor.py`): Queries Windows Firewall profile state via `netsh advfirewall` and PowerShell `Get-NetFirewallProfile`.
- **Threat History** (`threat_history.py`): Queries recent threat detections.
- **Security Health Evaluator** (`security_health.py`): Performs deterministic multi-factor posture scoring (0–100 scale).

---

## 2. Telemetry Truth & Uncertainty Invariants

A fundamental architectural requirement verified throughout Phases 2, 5, and 4 is **Telemetry Truth**:
1. **No False Positives / Negatives**: When Windows telemetry cannot be collected (e.g. sandbox permissions, non-elevated user context, CIM access denied), the system **MUST NOT** invent or assume an `ENABLED` (Optimal) state.
2. **Explicit Uncertainty**: When CIM queries return non-zero exit codes or access denied (`CimException`), the status defaults to `UNKNOWN` or `CONFIGURATION_ONLY`.
3. **No Unsafe Fallbacks**: The UI must display `UNKNOWN` with appropriate contextual badges and never label an unknown or unreachable component as disabled or compromised without evidence.

---

## 3. Concurrency Protection & Rate Limiting

To prevent WMI / PowerShell subprocess query storms that could freeze the host workstation:
1. **Single-Flight Coordination (`_collection_lock` & `_in_flight_event`)**:
   If a client requests telemetry while a collection is already active, subsequent threads do not launch duplicate subprocesses; they wait on the leader's completion event.
2. **TTL Caching (`DEFAULT_SHIELD_CACHE_TTL_SEC = 15.0`)**:
   Snapshots are cached for 15.0 seconds. Unforced status requests return the cached snapshot in sub-millisecond time.
3. **Forced Refresh Rate Limiting (`min_refresh_interval_sec`)**:
   Rapid successive forced refreshes are throttled, returning the latest snapshot with `rate_limited=True`.
