# NEXUS Shield Sub-Phase 2.4 Audit Report: Peripheral and USB Signals
## USB Device Tracking, Trust Classification & Removable Media Correlation

**Report Date**: 2026-10-25  
**Author**: Device Security & USB Monitoring Specialist  
**Sub-Phase**: Phase 2 — Sub-Phase 2.4 (Threat Detection & Safeguards)  
**Status**: APPROVED & FULLY VERIFIED

---

### 1. Executive Summary

USB peripheral monitoring in NEXUS Shield observes hardware connection and removal events (`USB_INSERTED`, `USB_REMOVED`) while maintaining strict privacy and non-remediating defensive boundaries. Sub-Phase 2.4 hardens the interpretation and correlation of USB signals:
1. **Unverified vs Revoked Trust Differentiation**:
   - An unknown USB device connected to the host generates an informational observation (`UNKNOWN_USB_INSERTED`, weight 5, severity INFO).
   - An explicitly revoked USB device generates a policy violation signal (`REVOKED_USB_CONNECTED`, weight 20, severity MEDIUM) and triggers a `POLICY_WARNING` alert category.
2. **Removable Media Execution Correlation**:
   - When process execution is observed within 10 minutes (`WINDOW_USB_PROCESS = 600.0s`) of a USB device connection, `CorrelationEngine` synthesizes a correlated `USB_LINKED_EXECUTION` signal (weight 10, severity MEDIUM).
   - If an unknown/revoked USB connection is followed by execution from removable media or Temp and persistence registration, a **+25 point correlation bonus** is applied.
3. **Strict Privacy**:
   - Hardware serial numbers are stripped before hashing.
   - Devices are tracked via stable HMAC-SHA256 pseudonymized identifiers.

---

### 2. Signal Types & Weights

| Signal Type | Weight | Severity | Trigger Description |
|---|---|---|---|
| `UNKNOWN_USB_INSERTED` | 5 | INFO | Unverified USB device connected to host. |
| `REVOKED_USB_CONNECTED` | 20 | MEDIUM | Device explicitly marked REVOKED in trust registry connected. |
| `REMOVABLE_MEDIA_EXECUTION` | 12 | LOW | Executable launched from non-system removable drive letter. |
| `USB_LINKED_EXECUTION` | 10 | MEDIUM | Executable launched within 10 minutes of external device insertion. |

---

### 3. Verification Evidence

- `test_16_safeguard_b_unknown_usb_classified_info_only`: PASS (unknown USB confirmed weight 5, severity INFO).
- `test_17_safeguard_b_revoked_usb_generates_policy_warning`: PASS (revoked USB confirmed POLICY_WARNING category).
- `test_27_correlation_usb_followed_by_temp_execution`: PASS (verified `USB_LINKED_EXECUTION` synthesis within 10m).
- `scripts/verify_subphase_2_4_live.py` (Check 05 & 16): PASS (verified live pseudonymization and policy alert generation).
