"""
NEXUS Shield Phase 2: Owner-Controlled Trusted Device Registry.

Provides:
- Stable pseudonymized device identity generation (protects raw hardware serial numbers)
- Device trust classification: TRUSTED, UNKNOWN, REVOKED
- Owner-authorized enrollment and revocation
- Audit trail and SecurityEvent emission (TRUSTED_DEVICE_ENROLLED, TRUSTED_DEVICE_REVOKED)
- Pure logical classification inside NEXUS Shield (NO OS driver blocking, NO active containment)
"""

import hashlib
import hmac
import logging
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .events import SecurityEvent, EventType, EventSeverity, TrustedDeviceRecord
from .models import _format_iso_utc, _redact_user_path

logger = logging.getLogger("nexus.shield.trusted_devices")

# Local salt for persistent pseudonymization (stable per installation)
_DEFAULT_SALT = b"nexus_shield_device_pseudonymization_salt_v2"


DEFAULT_DEVICE_DB_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "nexus_shield.db"


def generate_pseudonymized_device_id(
    raw_device_id: str,
    vendor_id: Optional[str] = None,
    product_id: Optional[str] = None
) -> str:
    """
    Generates deterministic, privacy-preserving pseudonymized device identifier.
    Strips raw serial numbers and hashes hardware attributes with local salt.
    """
    if not raw_device_id:
        return f"USB_UNKNOWN_{uuid.uuid4().hex[:8]}"

    # Normalize device ID and strip instance serial number portion
    norm = raw_device_id.strip()
    # Replace last segment if it looks like a hardware serial (alphanumeric >= 8 chars)
    sanitized = re.sub(r"\\([a-zA-Z0-9_\-\.]{8,})$", r"\\[SERIAL]", norm)

    # Compute keyed HMAC-SHA256
    h = hmac.new(_DEFAULT_SALT, sanitized.encode("utf-8"), hashlib.sha256)
    digest = h.hexdigest()[:12]

    vid_part = f"{vendor_id}_" if vendor_id else ""
    pid_part = f"{product_id}_" if product_id else ""
    return f"USB_{vid_part}{pid_part}{digest}".upper()


class TrustedDeviceManager:
    """Manages owner-approved trusted device classifications with SQLite persistence."""

    def __init__(self, db_path: Optional[Any] = None):
        from core.config.test_isolation import is_test_mode, resolve_test_contained_path
        if db_path is not None and db_path != DEFAULT_DEVICE_DB_PATH and str(db_path) != str(DEFAULT_DEVICE_DB_PATH):
            self.db_path = str(db_path)
        elif is_test_mode():
            if os.environ.get("NEXUS_SHIELD_DIR", "").strip():
                shield_root = resolve_test_contained_path("shield", "NEXUS_SHIELD_DIR", is_dir=True)
                self.db_path = str(shield_root / "nexus_shield.db")
            elif os.environ.get("NEXUS_SHIELD_DEVICES_DB", "").strip():
                raw_val = os.environ["NEXUS_SHIELD_DEVICES_DB"].strip()
                resolved = resolve_test_contained_path(
                    os.path.join("shield", "nexus_shield.db"),
                    "NEXUS_SHIELD_DEVICES_DB",
                    is_dir=not raw_val.endswith(".db"),
                )
                self.db_path = str(resolved if str(resolved).endswith(".db") else resolved / "nexus_shield.db")
            elif os.environ.get("NEXUS_SHIELD_DEVICE_DB", "").strip():
                raw_val = os.environ["NEXUS_SHIELD_DEVICE_DB"].strip()
                resolved = resolve_test_contained_path(
                    os.path.join("shield", "nexus_shield.db"),
                    "NEXUS_SHIELD_DEVICE_DB",
                    is_dir=not raw_val.endswith(".db"),
                )
                self.db_path = str(resolved if str(resolved).endswith(".db") else resolved / "nexus_shield.db")
            else:
                self.db_path = str(resolve_test_contained_path(os.path.join("shield", "nexus_shield.db")))
        else:
            shield_dir = os.environ.get("NEXUS_SHIELD_DIR") or os.environ.get("NEXUS_SHIELD_DEVICES_DB") or os.environ.get("NEXUS_SHIELD_DEVICE_DB")
            if shield_dir:
                p = Path(shield_dir)
                self.db_path = str(p if str(p).endswith(".db") else p / "nexus_shield.db")
            else:
                self.db_path = str(DEFAULT_DEVICE_DB_PATH)

        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_conn(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        try:
            with self._get_conn() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS shield_trusted_devices (
                        device_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        vendor_id TEXT,
                        product_id TEXT,
                        trust_level TEXT NOT NULL,
                        enrolled_at TEXT NOT NULL,
                        enrolled_by TEXT NOT NULL,
                        label TEXT,
                        notes TEXT,
                        updated_at TEXT NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS shield_device_trust_audit (
                        id TEXT PRIMARY KEY,
                        device_id TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        action TEXT NOT NULL,
                        previous_level TEXT,
                        new_level TEXT,
                        timestamp_utc TEXT NOT NULL,
                        reason TEXT
                    )
                """)
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to initialize trusted devices table: {e}", exc_info=True)

    def enroll_device(
        self,
        device_id: str,
        name: str,
        vendor_id: Optional[str] = None,
        product_id: Optional[str] = None,
        label: Optional[str] = None,
        enrolled_by: str = "owner",
        notes: Optional[str] = None
    ) -> Tuple[bool, str, Optional[TrustedDeviceRecord]]:
        """Enrolls a USB device into the trusted registry."""
        if not device_id:
            return False, "Device identifier is required", None

        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""
        dev_rec = TrustedDeviceRecord(
            device_id=device_id,
            name=name or "Unknown Device",
            vendor_id=vendor_id,
            product_id=product_id,
            trust_level="TRUSTED",
            enrolled_at=now_iso,
            enrolled_by=enrolled_by,
            label=label or name,
            notes=notes
        )

        try:
            with self._get_conn() as conn:
                # Query previous state
                cur = conn.execute("SELECT trust_level FROM shield_trusted_devices WHERE device_id = ?", (device_id,))
                row = cur.fetchone()
                prev_level = row["trust_level"] if row else "UNKNOWN"

                conn.execute("""
                    INSERT INTO shield_trusted_devices 
                    (device_id, name, vendor_id, product_id, trust_level, enrolled_at, enrolled_by, label, notes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(device_id) DO UPDATE SET
                        name = excluded.name,
                        trust_level = 'TRUSTED',
                        label = excluded.label,
                        notes = excluded.notes,
                        updated_at = excluded.updated_at
                """, (
                    dev_rec.device_id, dev_rec.name, dev_rec.vendor_id, dev_rec.product_id,
                    dev_rec.trust_level, dev_rec.enrolled_at, dev_rec.enrolled_by,
                    dev_rec.label, dev_rec.notes, now_iso
                ))

                audit_id = f"aud_{uuid.uuid4().hex[:12]}"
                conn.execute("""
                    INSERT INTO shield_device_trust_audit
                    (id, device_id, actor, action, previous_level, new_level, timestamp_utc, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    audit_id, device_id, enrolled_by, "ENROLL_TRUSTED",
                    prev_level, "TRUSTED", now_iso, notes or "Owner enrollment"
                ))
                conn.commit()

            return True, "Device successfully enrolled as TRUSTED", dev_rec
        except Exception as e:
            logger.error(f"Failed to enroll device {device_id}: {e}")
            return False, str(e), None

    def revoke_device(
        self,
        device_id: str,
        revoked_by: str = "owner",
        reason: Optional[str] = None
    ) -> Tuple[bool, str]:
        """Revokes trust for a device, marking it REVOKED in the registry."""
        if not device_id:
            return False, "Device identifier is required"

        now_iso = _format_iso_utc(datetime.now(timezone.utc)) or ""
        try:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT trust_level FROM shield_trusted_devices WHERE device_id = ?", (device_id,))
                row = cur.fetchone()
                if not row:
                    return False, f"Device '{device_id}' is not enrolled in trust registry"

                prev_level = row["trust_level"]
                conn.execute("""
                    UPDATE shield_trusted_devices
                    SET trust_level = 'REVOKED', updated_at = ?
                    WHERE device_id = ?
                """, (now_iso, device_id))

                audit_id = f"aud_{uuid.uuid4().hex[:12]}"
                conn.execute("""
                    INSERT INTO shield_device_trust_audit
                    (id, device_id, actor, action, previous_level, new_level, timestamp_utc, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    audit_id, device_id, revoked_by, "REVOKE_TRUST",
                    prev_level, "REVOKED", now_iso, reason or "Owner revocation"
                ))
                conn.commit()

            return True, f"Device '{device_id}' trust revoked"
        except Exception as e:
            logger.error(f"Failed to revoke device {device_id}: {e}")
            return False, str(e)

    def get_device_trust_level(self, device_id: str) -> str:
        """Returns TRUSTED, REVOKED, or UNKNOWN."""
        if not device_id:
            return "UNKNOWN"
        try:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT trust_level FROM shield_trusted_devices WHERE device_id = ?", (device_id,))
                row = cur.fetchone()
                if row:
                    return str(row["trust_level"]).upper()
        except Exception:
            pass
        return "UNKNOWN"

    def is_device_trusted(self, device_id: str) -> bool:
        """Returns True only if device is explicitly marked TRUSTED."""
        return self.get_device_trust_level(device_id) == "TRUSTED"

    def list_trusted_devices(self) -> List[TrustedDeviceRecord]:
        """Returns all enrolled devices."""
        records: List[TrustedDeviceRecord] = []
        try:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT * FROM shield_trusted_devices ORDER BY name ASC")
                for r in cur.fetchall():
                    records.append(TrustedDeviceRecord(
                        device_id=r["device_id"],
                        name=r["name"],
                        vendor_id=r["vendor_id"],
                        product_id=r["product_id"],
                        trust_level=r["trust_level"],
                        enrolled_at=r["enrolled_at"],
                        enrolled_by=r["enrolled_by"],
                        label=r["label"],
                        notes=r["notes"]
                    ))
        except Exception as e:
            logger.error(f"Failed to list trusted devices: {e}")
        return records

    def get_audit_trail(self, device_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns audit trail for device trust operations, optionally filtered by device_id."""
        audit: List[Dict[str, Any]] = []
        try:
            with self._get_conn() as conn:
                if device_id:
                    cur = conn.execute(
                        "SELECT * FROM shield_device_trust_audit WHERE device_id = ? ORDER BY timestamp_utc DESC, rowid DESC LIMIT ?",
                        (device_id, limit)
                    )
                else:
                    cur = conn.execute(
                        "SELECT * FROM shield_device_trust_audit ORDER BY timestamp_utc DESC, rowid DESC LIMIT ?",
                        (limit,)
                    )
                for r in cur.fetchall():
                    audit.append(dict(r))
        except Exception as e:
            logger.error(f"Failed to query trust audit trail: {e}")
        return audit


# Global Singleton Manager (safely guarded if unconfigured in test environments)
try:
    trusted_device_manager = TrustedDeviceManager()
except RuntimeError:
    trusted_device_manager = None
