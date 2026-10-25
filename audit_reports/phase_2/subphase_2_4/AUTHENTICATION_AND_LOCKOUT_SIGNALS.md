# NEXUS Shield Sub-Phase 2.4 Audit Report: Authentication and Lockout Signals
## Login Telemetry, Failure Bursts & Account Lockout Anomaly Detection

**Report Date**: 2026-10-25  
**Author**: Windows Internals & Security Event Log Specialist  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

Adversaries often attempt brute-force or credential stuffing attacks against Windows endpoints. Sub-Phase 2.4 hardens the authentication telemetry pipeline to identify:
1. **Repeated Login Failures**: Rapid succession of failed logons (`REPEATED_LOGIN_FAILURES`, weight 25, severity HIGH).
2. **Account Lockout Integration**: Detection of Windows Event ID 4740 (Account Locked Out) or logon failure records with `is_lockout = True` (`ACCOUNT_LOCKED_OUT`, weight 20, severity MEDIUM).
3. **Burst-to-Unlock & Burst-to-Lockout Correlation**:
   - Rapid failed logon burst followed by successful session unlock within 5 minutes (`WINDOW_LOGIN_BURST = 300.0s`) triggers a **+15 point correlation bonus**.
   - Rapid failed logon burst directly resulting in account lockout within 5 minutes triggers a **+20 point correlation bonus**.

---

### 2. Signal Types & Weights

| Signal Type | Weight | Severity | Trigger Description |
|---|---|---|---|
| `REPEATED_LOGIN_FAILURES` | 25 | HIGH | Sequence of 5+ rapid failed logons for an account. |
| `ACCOUNT_LOCKED_OUT` | 20 | MEDIUM | Windows Event ID 4740: User account locked out due to failed logons. |
| `SUSPICIOUS_SESSION_UNLOCK` | 15 | MEDIUM | User session unlocked immediately following failed authentication attempts. |

---

### 3. Subject Normalization & Correlation

In `CorrelationEngine`, authentication signals are grouped under normalized account identifiers (`account_{username.lower()}`).
- Case-insensitivity ensures `TargetUser`, `TARGETUSER`, and `targetuser` cluster together reliably.
- Correlation bonuses stack deterministically without double-counting replayed events.

---

### 4. Verification Evidence

- `test_26_correlation_lockout_and_failed_logins`: PASS (verified +20 bonus for login burst directly causing account lockout).
- `scripts/verify_subphase_2_4_live.py`: PASS (account lockout signal extraction and cluster evaluation verified).
