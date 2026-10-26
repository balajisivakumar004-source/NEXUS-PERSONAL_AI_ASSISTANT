# NEXUS Shield Sub-Phase 2.6: Defender & Firewall HUD Telemetry Truth

## 1. Context & Telemetry-Truth Requirements
During Phase 2.2, rigorous telemetry-truth protections were engineered to prevent misleading the owner regarding endpoint protection status. In Sub-Phase 2.6, these guarantees are fully integrated into the Ultron HUD.

### Truth Invariants
1. **Registry Observations ≠ Authoritative Protection**:
   - Observations extracted solely from Windows Registry keys (e.g. `HKLM\SOFTWARE\Policies\Microsoft\Windows Defender`) reflect configuration intent only, NOT active engine state.
   - Registry-only evidence MUST be labelled as `CONFIGURATION_ONLY` and cannot assert that the engine is effectively operational or disabled.
2. **Authoritative vs. Fallback Sources**:
   - **Authoritative**: `Get-MpComputerStatus` (PowerShell) / Windows Security Center CIM queries.
   - **Configuration-Only**: Registry inspection.
   - **Fallback / Stale**: Cached authoritative states exceeding TTL.
3. **Explicit Operational States**:
   - `ENABLED`: Indicated in neon emerald only when verified by authoritative live telemetry.
   - `DISABLED`: Indicated in amber/red when authoritatively confirmed disabled.
   - `PARTIAL`: Real-time protection active but signature definitions stale or cloud lookup disabled.
   - `UNKNOWN`: Insufficient evidence or uncontactable WMI provider.
   - `COLLECTION_ERROR`: Command timeout, RPC failure, or CIM access denied.

---

## 2. Frontend HUD Badges & Indicators
In `ultron_hud.html`, the status badges for Defender and Firewall implement distinct CSS classes and explicit tooltips:

```html
<span id="shield-def-status-badge" class="badge-shield-def badge-def-enabled">
    <i class="fa-solid fa-shield-halved"></i> DEFENDER: ENABLED
</span>
<span id="shield-fw-status-badge" class="badge-shield-fw badge-fw-enabled">
    <i class="fa-solid fa-fire"></i> FIREWALL: ENABLED
</span>
```

### Telemetry Health & Warning Banners
- If Defender or Firewall queries time out or encounter CIM access exceptions, the HUD displays a non-intrusive warning card:
  - Source: `COLLECTION_ERROR`
  - Detail: "Access to CIM provider restricted in unprivileged container. Telemetry reflects configuration-only inspection."
  - Threat score impact: 0 (Degraded monitoring does not invent false positive security incidents).

---

## 3. Automated & Browser Test Results
- **Unit Test 4 (`test_04_registry_only_telemetry_truth`)**: Verifies that when only registry evidence is present, status is classified as `CONFIGURATION_ONLY` and `is_authoritative` is `False`.
- **Unit Test 5 (`test_05_defender_firewall_hud_state_fidelity`)**: Asserts correct status badges across `ENABLED`, `DISABLED`, `UNKNOWN`, and `COLLECTION_ERROR`.
- **Playwright E2E (`test_01_hud_initialization_and_auth_state`)**: Verifies that live browser sessions properly load `/api/shield/status`, verify badges, and reflect live Windows Defender and Firewall states without DOM errors.
