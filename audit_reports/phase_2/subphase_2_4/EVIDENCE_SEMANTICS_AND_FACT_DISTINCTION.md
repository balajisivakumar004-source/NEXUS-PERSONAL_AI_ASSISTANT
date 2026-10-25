# NEXUS Shield Sub-Phase 2.4 Audit Report: Evidence Semantics and Fact Distinction
## Separation of Observations, Heuristic Indicators, Correlated Threats & Confirmed Incidents

**Report Date**: 2026-10-25  
**Author**: Principal Windows Endpoint Detection Engineer & Data Integrity Specialist  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

A critical weakness in naive security engines is conflating heuristic flags with confirmed malicious incidents. Sub-Phase 2.4 formally establishes the `EvidenceSemantic` taxonomy (`core/system_protection/threat_models.py`), enforcing clear boundaries between raw facts, heuristic warnings, and confirmed malware:

| Evidence Semantic | Description & Criteria | Example |
|---|---|---|
| `OBSERVATION` | Raw factual baseline telemetry without risk indicators (Score: 0–19). | Routine USB insertion, clean process start, baseline inventory. |
| `SUSPICIOUS_INDICATOR` | Single or isolated heuristic warning without independent correlation (Score: 20–39). | Unsigned binary in user Downloads folder, modified startup command. |
| `CORRELATED_THREAT` | Multi-signal compound activity spanning 2+ distinct domains or correlation bonuses (Score: 40–100). | Process execution from Temp matching Scheduled Task or Service persistence. |
| `CONFIRMED_INCIDENT` | Authoritative external security confirmation from supported Windows interfaces. | Microsoft Defender active severe threat detection (`DEFENDER_SEVERE_THREAT`). |

---

### 2. Mandatory Semantic Rules

1. **Heuristics Never Fabricate Confirmed Incidents**: No combination of heuristic indicators (unsigned status, temp paths, unusual parents) may ever assign `CONFIRMED_INCIDENT` without independent authoritative backing.
2. **Missing Telemetry Never Implies Malicious Activity**: Inaccessible collectors (`UNAVAILABLE_DUE_TO_PERMISSIONS`, timeouts) are classified as `OBSERVATION` or `MONITOR_HEALTH_WARNING`, never suspicious threats.
3. **Transparent Traceability**: Every `ThreatAssessment` stores its `evidence_semantic` and explicit `reasons` list, exposed directly to HUD consumers and audit queries.

---

### 3. Verification Evidence

- `test_32_scoring_evidence_semantic_classification`:
  - Heuristic cluster: Verified semantic is `SUSPICIOUS_INDICATOR` or `CORRELATED_THREAT`, strictly NOT `CONFIRMED_INCIDENT`.
  - Authoritative Defender cluster: Verified semantic is `CONFIRMED_INCIDENT`.
- `scripts/verify_subphase_2_4_live.py` (Check 12 & 13):
  - Check 12: Correlated task persistence -> `CORRELATED_THREAT` (PASS).
  - Check 13: Defender severe threat -> `CONFIRMED_INCIDENT` (PASS).
