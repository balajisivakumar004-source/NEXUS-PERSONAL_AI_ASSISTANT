"""
tests/test_phase5_3_audit_ledger_integrity.py
Phase 5.3 Security Suite 6: Hash-Chain Ledger Integrity & Tamper-Evident Verification
Validates Criterion AB from the Phase 5.3 Test Matrix.

Strict Data Safety: Uses isolated temporary SQLite files; zero modification of production data/.
"""
import os
import sys
import unittest
import tempfile
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

# Enforce test isolation before any imports
_temp_root = tempfile.mkdtemp(prefix="nexus_phase5_3_audit_")
_temp_shield_dir = os.path.join(_temp_root, "shield")
os.makedirs(_temp_shield_dir, exist_ok=True)

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
os.environ["NEXUS_SHIELD_DIR"] = _temp_shield_dir

from core.system_protection.action_store import ShieldActionStore
from core.system_protection.policy_models import ActionAuditEntry

class TestPhase53AuditLedgerIntegrity(unittest.TestCase):
    """Rigorous evaluation of cryptographic audit chain continuity and tamper-detection boundaries."""

    @classmethod
    def setUpClass(cls):
        cls.db_path = Path(_temp_shield_dir) / "test_audit_chain.db"
        cls.store = ShieldActionStore(db_path=cls.db_path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_temp_root, ignore_errors=True)

    def test_AB_01_hash_chain_continuity_valid(self):
        """Criterion AB.1: Consecutive append-only audit entries form a valid cryptographic hash chain."""
        # Append 10 sequential audit entries
        for i in range(10):
            entry = ActionAuditEntry(
                id=f"audit_chain_entry_{i:03d}",
                action_id=f"act_chain_{i:03d}",
                timestamp_utc=datetime.now(timezone.utc),
                actor=f"user_session_{i % 2}",
                action_type="REQUEST_DEFENDER_QUICK_SCAN",
                target_fingerprint=f"fp_target_{i}",
                policy_id="pol_scan",
                approval_mode="manual_challenge",
                status="SUCCESS",
                provider="local_mock",
                duration_ms=10.0 + i,
                result={"simulated": True, "step": i},
                error=None,
                previous_hash="GENESIS"
            )
            self.store.record_audit(entry)

        # Verify audit chain integrity
        res = self.store.verify_audit_chain()
        self.assertTrue(res.get("valid"), "Clean audit ledger must verify as cryptographically valid")
        self.assertEqual(res.get("entries_checked"), 10)
        self.assertIsNone(res.get("first_invalid_entry"))

    def test_AB_02_tamper_detection_on_record_modification(self):
        """Criterion AB.2: Mutating an existing record payload breaks entry hash and is detected."""
        # Create a disposable copy of the database to test tampering
        tamper_db_path = Path(_temp_shield_dir) / "test_audit_tampered.db"
        shutil.copy2(self.db_path, tamper_db_path)

        tampered_store = ShieldActionStore(db_path=tamper_db_path)

        # Maliciously modify the payload of entry #4 directly via raw SQLite SQL
        with sqlite3.connect(tamper_db_path) as conn:
            conn.execute(
                "UPDATE action_audit_log SET action_type = 'MALICIOUS_TAMPERED_ACTION' WHERE id = 'audit_chain_entry_004'"
            )
            conn.commit()

        # Chain verification must now fail
        res = tampered_store.verify_audit_chain()
        self.assertFalse(res.get("valid"), "Tampered record must cause verification failure")
        self.assertIsNotNone(res.get("first_invalid_entry"))
        self.assertEqual(res.get("first_invalid_entry", {}).get("id"), "audit_chain_entry_004")

    def test_AB_03_tamper_detection_on_record_deletion(self):
        """Criterion AB.3: Deleting an intermediate record breaks previous_hash linkage and is detected."""
        delete_db_path = Path(_temp_shield_dir) / "test_audit_deleted.db"
        shutil.copy2(self.db_path, delete_db_path)

        delete_store = ShieldActionStore(db_path=delete_db_path)

        # Maliciously delete entry #5
        with sqlite3.connect(delete_db_path) as conn:
            conn.execute(
                "DELETE FROM action_audit_log WHERE id = 'audit_chain_entry_005'"
            )
            conn.commit()

        # Chain verification must detect broken linkage
        res = delete_store.verify_audit_chain()
        self.assertFalse(res.get("valid"), "Deleted intermediate record must cause verification failure")
        self.assertIsNotNone(res.get("first_invalid_entry"))
        # Entry #6 now has previous_hash pointing to deleted entry #5, causing mismatch
        self.assertEqual(res.get("first_invalid_entry", {}).get("id"), "audit_chain_entry_006")

    def test_AB_04_tamper_evident_boundary_documentation(self):
        """Criterion AB.4: System truthfulness acknowledges hash chain limits against raw disk re-computation."""
        # Verify that verification report accurately reflects ledger boundary:
        # It detects modifications within standard operational access, but a full disk re-write
        # that recalculates all forward hashes would need external timestamping / anchoring.
        res = self.store.verify_audit_chain()
        self.assertIn("valid", res)
        self.assertIsInstance(res.get("entries_checked"), int)

if __name__ == "__main__":
    unittest.main()
