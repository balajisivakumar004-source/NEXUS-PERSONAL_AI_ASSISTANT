# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## USB DEVICE MONITORING, PRIVACY PSEUDONYMIZATION & TRUSTED POLICIES

### Executive Summary
Removable storage media and rogue USB peripheral devices (e.g., BadUSB, HID keystroke injection dongles) present significant operational and data exfiltration hazards on endpoints. Previous implementations exposed raw hardware serial numbers and lacked owner-directed trust classification.

Sub-Phase 2.3 introduced:
1. Deterministic, privacy-preserving pseudonymized hardware identifiers (`core/system_protection/trusted_devices.py`).
2. Hardened registry-based USB enumeration with Storage / Peripheral classification (`core/system_protection/usb_monitor.py`).
3. Owner-controlled Trusted Device Registry with SQLite persistence and auditable lifecycle operations.

---

### 1. Privacy Pseudonymization Protocol

Raw USB instance strings provided by Windows (e.g. `USB\VID_0781&PID_5583\4C530001150821109062`) expose the permanent serial number flashed into device hardware by manufacturers. Persisting or displaying these strings leaks sensitive hardware identity.

To solve this:
1. The instance serial number portion (the trailing alphanumeric segment) is stripped via regex:
   ```python
   sanitized = re.sub(r"\\([a-zA-Z0-9_\-\.]{8,})$", r"\\[SERIAL]", norm)
   ```
2. The sanitized hardware descriptor is signed with an installation-specific secret salt using HMAC-SHA256:
   ```python
   h = hmac.new(_DEFAULT_SALT, sanitized.encode("utf-8"), hashlib.sha256)
   digest = h.hexdigest()[:12]
   return f"USB_{vid_part}{pid_part}{digest}".upper()
   ```
3. Produces a stable, privacy-preserving identifier (e.g., `USB_0781_5583_396A8FB2932E`) that:
   - Persists consistently across reconnections on the host.
   - Completely removes the physical serial number.
   - Prevents hardware tracking across separate NEXUS installations.

---

### 2. Device Classification & Non-Invasive Safety

1. **Storage vs Peripheral Classification**:
   - Enumerates `SYSTEM\CurrentControlSet\Enum\USBSTOR` and `SYSTEM\CurrentControlSet\Enum\USB`.
   - Classifies device as `is_storage = True` (PnP class `DiskDrive`) when located under `USBSTOR` or `ClassGUID` matching `{4d36e967-e325-11ce-bfc1-08002be10318}`.
   - Classifies other devices as `USBDevice` (e.g. webcams, mice, keyboards).

2. **Strictly Non-Invasive Defensive Posture**:
   - **Zero OS-Level Blocking**: Does not disable USB root hubs, mutate USBSTOR registry keys, or alter device drivers.
   - **Zero File System Mounting/Unmounting**: Does not inspect disk volumes, parse FAT/NTFS tables, or touch file contents.
   - Classification as `TRUSTED`, `UNKNOWN`, or `REVOKED` is purely logical within NEXUS Shield.

---

### 3. Owner Trust Lifecycle & Auditing

1. **SQLite Storage**:
   - `shield_trusted_devices`: Stores `device_id`, `name`, `vendor_id`, `product_id`, `trust_level`, `enrolled_at`, `enrolled_by`, `notes`.
   - `shield_device_trust_audit`: Records immutable audit records with `action` (`ENROLL_TRUSTED`, `REVOKE_TRUST`), `actor`, `previous_level`, `new_level`, and `timestamp_utc`.

2. **Security & RBAC**:
   - Enrollment (`POST /api/shield/devices/enroll`) and revocation (`POST /api/shield/devices/revoke`) strictly enforce `ADMIN` authorization.
   - Non-administrative users receive `403 Forbidden`.
   - All connection events (`USB_INSERTED`, `USB_REMOVED`) carry the device's live trust status for immediate display on the HUD.
