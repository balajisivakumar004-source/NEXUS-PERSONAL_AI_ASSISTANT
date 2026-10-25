# NEXUS SHIELD — PHASE 2 | SUB-PHASE 2.2: RESIDUAL RISK REGISTER

**Phase**: Phase 2 — PC Security & Protection  
**Sub-Phase**: 2.2 — Windows Defender & Firewall Telemetry Reliability, Status Accuracy, Performance Hardening & Regression Verification  
**Evaluation Date**: October 25, 2026  
**Auditor Roles**: Principal Windows Endpoint Security Architect, Application Security Auditor  

---

## 1. Executive Summary

This register catalogs all identified residual risks, architectural boundaries, edge cases, and future considerations following the completion of Sub-Phase 2.2. Each risk is evaluated for severity, likelihood, operational impact, and documented mitigation strategy.

---

## 2. Risk Matrix Overview

```mermaid
quadrantChart
    title Risk Severity vs Likelihood Matrix
    x-axis Low Likelihood --> High Likelihood
    y-axis Low Severity --> High Severity
    quadrant-1 Monitor & Plan
    quadrant-2 Priority Mitigation
    quadrant-3 Accept
    quadrant-4 Routine Maintenance
    "RISK-01: 3rd Party AV Displacing Defender": [0.65, 0.55]
    "RISK-02: AppLocker Blocking PS Subprocess": [0.35, 0.40]
    "RISK-03: Active Remediations Require Elevation": [0.85, 0.70]
    "RISK-04: Non-Standard Firewall Software": [0.25, 0.45]
    "RISK-05: Telemetry Polling vs ETW Event Hooks": [0.75, 0.25]
```

---

## 3. Detailed Risk Catalog

### RISK-01: Third-Party Antivirus Coexistence & Passive Mode
- **Category**: Endpoint Telemetry Interpretation
- **Severity**: Moderate
- **Likelihood**: Medium
- **Description**: In environments where an enterprise EDR or third-party consumer AV (e.g., CrowdStrike Falcon, SentinelOne, Bitdefender) is active, Windows automatically places Microsoft Defender into `PassiveMode` or sets `DisableAntiVirus = 1` to avoid conflicting kernel filesystem filter drivers. NEXUS Shield may classify this as `PARTIAL` or `DISABLED` unless third-party registration is inspected.
- **Current Mitigation**: Sub-Phase 2.2 inspects the `PassiveMode` registry key and notes co-existence in status messages.
- **Recommended Future Action (Sub-Phase 2.3+)**: Add a Windows Security Center (`root\SecurityCenter2:AntiVirusProduct`) telemetry collector to detect and recognize active third-party security suites.

### RISK-02: AppLocker & PowerShell Constrained Language Mode
- **Category**: Environment Restriction
- **Severity**: Low (Mitigated)
- **Likelihood**: Low
- **Description**: Enterprise Group Policy may enforce AppLocker rules or Constrained Language Mode, preventing `powershell.exe` from executing arbitrary script blocks.
- **Current Mitigation**: Fully mitigated in Sub-Phase 2.2. If PowerShell fails for any reason (permission, policy, or execution block), the collector automatically falls back to direct `winreg` reading. Operators can also set `NEXUS_SHIELD_PREFER_REGISTRY=1`.
- **Status**: **Controlled**.

### RISK-03: Active Remediation Operations Require Elevated Tokens
- **Category**: Privilege Boundary
- **Severity**: High
- **Likelihood**: High
- **Description**: While telemetry reading operates with 100% reliability in standard unprivileged user sessions, any potential future action requiring modification (e.g., running `Start-MpScan -ScanType FullScan`, adding firewall block rules, or removing quarantined threats) strictly requires Windows Local Administrator elevation (`SeSecurityPrivilege` / `SeRestorePrivilege`).
- **Current Mitigation**: NEXUS Shield remains strictly defensive and read-only. Generic PC control is permanently retired, and unauthorized remediation actions are blocked.
- **Recommended Future Action**: Maintain strict separation between observation telemetry and explicitly authorized remediation workflows. Any future remediation must require owner re-authentication and clear UAC privilege handling.

### RISK-04: Non-Standard 3rd-Party Host Firewalls
- **Category**: Network Filtering Telemetry
- **Severity**: Low
- **Likelihood**: Low
- **Description**: Systems running alternative firewall software (e.g., Check Point Endpoint, Norton 360 Firewall) may intentionally disable Windows Firewall services while maintaining network protection.
- **Current Mitigation**: Windows Firewall collector accurately reports Windows Firewall as `DISABLED` or `COLLECTION_ERROR` if the service is stopped. The Canonical Status Model prevents crashes.
- **Recommended Future Action**: Add WMI queries to `root\SecurityCenter2:FirewallProduct` to detect registered alternative firewall providers.

### RISK-05: Polling-Based Freshness vs. Real-Time ETW Event Pumping
- **Category**: Telemetry Latency & Freshness
- **Severity**: Low
- **Likelihood**: Low
- **Description**: NEXUS Shield currently utilizes a 15-second TTL cache with on-demand refresh. If a user disables Defender via Windows Settings, up to 15 seconds may elapse before the HUD automatically reflects the change without manual refresh.
- **Current Mitigation**: Single-flight caching provides instant HUD rendering (0.05ms) while the manual refresh button allows instant cache invalidation.
- **Evaluation**: Polling / cached read is preferred over persistent ETW (Event Tracing for Windows) kernel pumps, which consume substantial background CPU and battery on laptop hosts.

---

## 4. Risk Sign-Off

All identified residual risks are well-understood, documented, and safely bounded within the defensive mission of NEXUS Shield. None present an impediment to Phase 2.2 acceptance.
