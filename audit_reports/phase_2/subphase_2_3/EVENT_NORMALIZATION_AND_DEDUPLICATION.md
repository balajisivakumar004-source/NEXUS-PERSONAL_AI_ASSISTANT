# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## SECURITY EVENT NORMALIZATION & DEDUPLICATION ARCHITECTURE

### Executive Summary
When disparate operating system telemetry sources (processes, registry keys, scheduled tasks, services, USB controllers, and Windows event logs) report status continuously, high event volume and duplicate notifications can easily overwhelm client HUD interfaces and downstream correlation pipelines.

Sub-Phase 2.3 unified all endpoint monitoring events under the canonical `SecurityEvent` schema and hardened deduplication within `ShieldEventStore` and `ShieldMonitorService`.

---

### 1. Canonical `SecurityEvent` Schema

Every event emitted across all monitoring modules conforms to the dataclass `SecurityEvent` (`core/system_protection/events.py`):

```python
@dataclass
class SecurityEvent:
    id: str                  # Unique event ID: evt_<uuid12>
    event_type: str          # Standardized EventType enum constant
    timestamp_utc: datetime  # Timezone-aware UTC timestamp
    source: str              # Originating collector (e.g. "service_monitor")
    severity: str            # EventSeverity: INFO, LOW, MEDIUM, HIGH
    title: str               # Human-readable HUD event title
    description: str         # Detailed description (user paths redacted)
    subject: Optional[str]   # Primary entity identifier (e.g. process name, service name)
    metadata: Dict[str, Any] # Collector-specific attributes (sanitized)
    evidence: Dict[str, Any] # Forensic evidence block (sanitized)
```

#### New Sub-Phase 2.3 Event Types
- `TASK_ADDED`, `TASK_REMOVED`, `TASK_CHANGED`
- `SERVICE_ADDED`, `SERVICE_REMOVED`, `SERVICE_CHANGED`
- `TRUSTED_DEVICE_ENROLLED`, `TRUSTED_DEVICE_REVOKED`

---

### 2. Event Deduplication Engine

1. **Deterministic Content Fingerprinting**:
   Each event generates a deterministic SHA-256 fingerprint from:
   ```python
   raw = f"{self.event_type}:{ts_iso}:{subj}:{self.source}:{evidence_marker}"
   ```
   Where `evidence_marker` extracts the primary unique attribute (`pid`, `device_id`, `record_id`, or `service_name`).

2. **Sliding Time-Window Deduplication**:
   - `ShieldEventStore` maintains an in-memory hash cache of recently observed fingerprints with timestamp expiration.
   - If an identical event arrives within the deduplication window (e.g., 60 seconds), it is dropped silently and recorded in the `events_deduplicated` counter.
   - Prevents duplicate alerts when periodic polling sweeps observe an ongoing anomalous state.

3. **Sanitization on Serialization**:
   - `to_dict()` automatically sanitizes file paths across `description`, `subject`, `metadata`, and `evidence` using `_redact_user_path()`.
   - Protects the user's username and home directory from leaking to HUD telemetry.
