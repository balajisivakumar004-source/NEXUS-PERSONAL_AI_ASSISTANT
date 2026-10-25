# NEXUS SHIELD — PHASE 2 | SUB-PHASE 2.2: CANONICAL STATUS MODEL SPECIFICATION

**Phase**: Phase 2 — PC Security & Protection  
**Sub-Phase**: 2.2 — Windows Defender & Firewall Telemetry Reliability, Status Accuracy, Performance Hardening & Regression Verification  
**Evaluation Date**: October 25, 2026  
**Auditor Roles**: Application Security Architect, Senior Python Engineer  

---

## 1. Specification Overview

The NEXUS Shield Canonical Status Model guarantees semantic consistency across all Windows security observation modules, backend APIs, logging subsystems, and frontend HUD visual bindings. 

Every observation must adhere to a strict truth model where operational certainty, partial posture states, and collection anomalies are cleanly demarcated without loss of fidelity.

---

## 2. Telemetry Status Enumeration

The core enum `TelemetryStatus` defined in `core/system_protection/models.py` governs all subsystem evaluations:

```python
class TelemetryStatus(str, Enum):
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    COLLECTION_ERROR = "COLLECTION_ERROR"
```

### Semantic Definitions & Truth Rules

```mermaid
stateDiagram-v2
    [*] --> Collecting
    Collecting --> ENABLED: Verified 100% Protection Active
    Collecting --> DISABLED: Verified Telemetry Confirms Off
    Collecting --> PARTIAL: Mixed Sub-States / Stale Signatures
    Collecting --> UNKNOWN: Non-Deterministic / Unrecognized Data
    Collecting --> COLLECTION_ERROR: WMI / Registry / Subprocess Failure
    
    COLLECTION_ERROR --> [*]: Never Coerced to DISABLED
    UNKNOWN --> [*]: Requires Operator Review
```

1. **`ENABLED`**:
   - Defender: Real-time protection, antivirus, and behavior monitoring are confirmed active.
   - Firewall: All evaluated network profiles (Domain, Private, Public) are active with secure default drop policies.
2. **`DISABLED`**:
   - Defender: Explicit, confirmed telemetry confirms antivirus or real-time protection is disabled by administrator or policy.
   - Firewall: All evaluated network profiles are confirmed inactive (`EnableFirewall == 0`).
3. **`PARTIAL`**:
   - Defender: Real-time monitoring is active, but signatures are severely out of date (>7 days) or the engine is operating in passive sidecar mode.
   - Firewall: One or two profiles are active, but at least one profile is disabled (e.g., Domain active, Public inactive).
4. **`UNKNOWN`**:
   - Returned when query executes without error, but the returned properties are non-standard, null, or cannot be mapped to known Windows security schemas.
5. **`COLLECTION_ERROR`**:
   - **Mandatory Invariant**: An infrastructure failure (process timeout, CIM access denial, registry read error, malformed JSON) **MUST NEVER** be reported as `DISABLED`.
   - Reporting `DISABLED` during collection failure creates a false positive that panics users or triggers incorrect automated remediation. It must always be classified as `COLLECTION_ERROR`.

---

## 3. Data Contract Schemas

### DefenderStatus Model
```python
@dataclass
class DefenderStatus:
    status: TelemetryStatus
    real_time_protection_enabled: bool = False
    antivirus_enabled: bool = False
    antispyware_enabled: bool = False
    behavior_monitor_enabled: bool = False
    ioav_protection_enabled: bool = False
    nis_enabled: bool = False
    engine_version: Optional[str] = None
    antivirus_signature_version: Optional[str] = None
    signatures_last_updated: Optional[str] = None
    collected_at: Optional[str] = None
    error_message: Optional[str] = None
    source: str = "Get-MpComputerStatus"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "real_time_protection_enabled": self.real_time_protection_enabled,
            "antivirus_enabled": self.antivirus_enabled,
            "antispyware_enabled": self.antispyware_enabled,
            "behavior_monitor_enabled": self.behavior_monitor_enabled,
            "ioav_protection_enabled": self.ioav_protection_enabled,
            "nis_enabled": self.nis_enabled,
            "engine_version": self.engine_version,
            "antivirus_signature_version": self.antivirus_signature_version,
            "signatures_last_updated": self.signatures_last_updated,
            "collected_at": self.collected_at,
            "error_message": self.error_message,
            "source": self.source,
        }
```

### FirewallStatus Model
```python
@dataclass
class FirewallProfileStatus:
    name: str                   # 'Domain', 'Private', 'Public'
    enabled: bool
    default_inbound_action: str
    default_outbound_action: str

@dataclass
class FirewallStatus:
    status: TelemetryStatus
    profiles: List[FirewallProfileStatus]
    collected_at: Optional[str] = None
    error_message: Optional[str] = None
    source: str = "Get-NetFirewallProfile"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "profiles": [
                {
                    "name": p.name,
                    "enabled": p.enabled,
                    "default_inbound_action": p.default_inbound_action,
                    "default_outbound_action": p.default_outbound_action,
                }
                for p in self.profiles
            ],
            "collected_at": self.collected_at,
            "error_message": self.error_message,
            "source": self.source,
        }
```

### SecuritySnapshot Model
```python
@dataclass
class SecuritySnapshot:
    overall_status: TelemetryStatus
    overall_score: int          # 0 to 100
    defender: DefenderStatus
    firewall: FirewallStatus
    active_threat_count: int
    recent_incidents: List[SecurityIncident]
    collected_at: str           # ISO 8601 UTC
    cache_age_sec: float = 0.0
    cache_age_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "overall_status": self.overall_status.value,
            "overall_score": self.overall_score,
            "defender": self.defender.to_dict(),
            "firewall": self.firewall.to_dict(),
            "active_threat_count": self.active_threat_count,
            "recent_incidents": [i.to_dict() for i in self.recent_incidents],
            "collected_at": self.collected_at,
            "cache_age_sec": self.cache_age_sec,
            "cache_age_ms": self.cache_age_ms,
        }
```

---

## 4. Overall Posture Scoring Algorithm

The overall system score ($S \in [0, 100]$) is computed deterministically in `SystemProtectionService._calculate_overall_score`:

1. **Base Component Weights**:
   - Defender Real-Time Protection Active: $+35$ points
   - Defender Antivirus Enabled: $+15$ points
   - Firewall Profiles Active: Up to $+30$ points ($+10$ points per profile: Domain, Private, Public)
   - Active Threat Hygiene: $+20$ points (if active threat count == 0)
2. **Penalties**:
   - Active Unresolved Threat: $-25$ points each
   - Collection Error on Core Component: Capped at maximum score of 50
   - All Protections Disabled: Evaluates to 0 points

---

## 5. Provenance & Freshness Guarantees

Every telemetry payload contains:
1. `collected_at`: Standard ISO 8601 UTC timestamp of observation generation.
2. `source`: Identifies the exact collection channel (`Get-MpComputerStatus`, `Get-NetFirewallProfile`, or `windows_registry`).
3. `cache_age_ms` / `cache_age_sec`: Identifies the exact staleness of the returned data.
4. `rate_limited`: Flag in API responses indicating whether a refresh request was throttled to prevent CPU/IO stampedes.
