# NEXUS Shield Sub-Phase 2.6: Threat Alerts & Incident History UI

## 1. Classification & Semantic Separation
NEXUS Shield Sub-Phase 2.6 strictly implements four distinct evidence semantics across all threat models and user interfaces:

1. **OBSERVATION**: Normal or baseline telemetry signals (e.g. process launch, USB insertion, normal login).
2. **SUSPICIOUS_INDICATOR**: Anomalous or potentially malicious heuristic indicator (e.g. unsigned temp execution, process masquerading).
3. **CORRELATED_THREAT**: Multi-signal time-clustered activity matching known attack behavior.
4. **CONFIRMED_INCIDENT**: Authoritative, externally validated compromise (e.g. Windows Defender threat alert with active malware signature match).

### Critical Guardrails
- **Heuristic Threats ≠ Confirmed Incidents**: Heuristic-only detections (e.g. score 45 from unsigned path) are strictly displayed as `CORRELATED_THREAT` or `SUSPICIOUS_INDICATOR`, NEVER labelled as `CONFIRMED_INCIDENT`.
- **Deduplication Invariant**: Repeated polling or UI re-rendering of the same alert key MUST NEVER increase actual backend threat scores or create duplicate alert records.
- **Alert vs. Monitor Warning Separation**: Warnings regarding monitoring collection health (e.g. "CIM access denied") are separated into monitor health cards and NEVER converted into security threat alerts.

---

## 2. Threat Alerts Feed & Scoring Display
In the Ultron HUD:
- **Severity Levels**: Color-coded across `INFO` (blue), `LOW` (cyan), `MEDIUM` (amber), `HIGH` (orange), and `CRITICAL` (neon crimson).
- **Confidence Rating**: Indicates evidence strength (`LOW`, `MEDIUM`, `HIGH`).
- **Interactive Controls**:
  - `Acknowledge`: Transitions alert from `ACTIVE` to `ACKNOWLEDGED`.
  - `Dismiss`: Transitions alert to `DISMISSED`.
  - `Explain Threat`: Triggers the evidence-grounded AI explanation engine to provide facts, inferences, uncertainties, and recommendations.

---

## 3. Automated & Browser Verification
- **Unit Test 9 (`test_09_threat_severity_and_confidence_fidelity`)**: Validates threat assessment scoring algorithms and confidence computation.
- **Unit Test 10 (`test_10_alert_deduplication_and_idempotency`)**: Submits duplicate signals and confirms that the alert engine updates the timestamp of the existing alert rather than spawning duplicates.
- **Playwright E2E (`test_02_shield_subtabs_navigation_and_rendering`)**: Asserts that active alerts feed (`#shield-alerts-feed`) renders cleanly and displays alert level badges and timestamps.
