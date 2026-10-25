# NEXUS Shield Sub-Phase 2.4 Audit Report: Evidence-Based Threat Scoring
## Deterministic Scoring Math, Correlation Bonuses, Bounded Clamping & Confidence Degradation

**Report Date**: 2026-10-25  
**Author**: Threat Intelligence and Detection Engineering Specialist  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

Threat scoring in NEXUS Shield (`core/system_protection/threat_scoring.py`) is 100% deterministic, inspectable, and explainable. It makes zero external network or LLM calls. In Sub-Phase 2.4:
1. **Base Additive Scoring**: Each unique signal type in a cluster contributes its defined weight once. Replays or duplicate signal types on the same subject do not stack.
2. **Deterministic Correlation Bonuses**: Compound behaviors receive explicit bonus points with human-readable rationale:
   - Temp execution + unsigned binary + startup persistence: **+20 pts**
   - Temp execution + unsigned binary + scheduled task persistence: **+20 pts**
   - Temp execution + unsigned binary + Windows service persistence: **+20 pts**
   - External media connection + execution + persistence: **+25 pts**
   - Failed logon burst directly resulting in account lockout: **+20 pts**
   - Failed logon burst followed by session unlock: **+15 pts**
   - Unusual parent process + unverified location: **+15 pts**
   - Active persistence/execution while host defense posture is degraded: **+15 pts**
3. **Strict Bounded Normalization**:
   - Total score is mathematically clamped to `[0, 100]`.
   - Threat Level mapping:
     - `0 - 19`: INFO
     - `20 - 39`: LOW
     - `40 - 59`: MEDIUM
     - `60 - 79`: HIGH
     - `80 - 100`: CRITICAL
4. **Confidence Calculation & Degradation**:
   - `HIGH`: Confirmed Microsoft Defender severe threat, or 3+ independent domains, or 4+ signals.
   - `MEDIUM`: 2 independent domains or 2-3 signals.
   - `LOW`: Single signal or degraded telemetry collector.
   - **Degradation Constraint**: If a telemetry collector reports degraded state (`COLLECTOR_HEALTH_WARNING`, permissions unavailable, etc.), confidence is clamped to `LOW` unless independent authoritative Defender detection is confirmed.

---

### 2. Verification Evidence

- `test_30_scoring_bounds_strictly_clamped_0_to_100`: PASS (multiple high-weight signals clamped to 100).
- `test_31_scoring_confidence_degradation_on_collector_degraded`: PASS (collector degraded clamps confidence to LOW).
- `test_10_safeguard_a_score_not_escalated_by_telemetry_failure`: PASS (inaccessible telemetry does not inflate score).
- `scripts/verify_subphase_2_4_live.py` (Check 11 & 12): PASS (live score calculation and bonus verification).
