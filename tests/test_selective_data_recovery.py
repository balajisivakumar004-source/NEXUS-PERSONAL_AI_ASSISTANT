"""
tests/test_selective_data_recovery.py
Verifies safe, granular, and non-destructive selective data recovery.
Ensures zero modification to production user data and confirms pre-restore safety snapshots.
"""

import unittest
import os
import sys
import tempfile
import shutil
import json

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scripts import selective_data_recovery


class TestSelectiveDataRecovery(unittest.TestCase):
    def setUp(self):
        # Create an isolated sandbox environment
        self.sandbox_dir = tempfile.mkdtemp(prefix="nexus_recovery_sandbox_")
        self.mock_backup_dir = os.path.join(self.sandbox_dir, "backup")
        self.mock_dest_root = os.path.join(self.sandbox_dir, "target_env")
        
        # Setup mock backup structure
        os.makedirs(os.path.join(self.mock_backup_dir, "data", "vault"), exist_ok=True)
        
        # 1. Backup conversations.json
        with open(os.path.join(self.mock_backup_dir, "data", "conversations.json"), "w") as f:
            json.dump({"backup_session": {"messages": [{"content": "backup msg"}]}}, f)
            
        # 2. Backup schedule.json
        with open(os.path.join(self.mock_backup_dir, "data", "schedule.json"), "w") as f:
            json.dump({"backup_schedule": []}, f)

        # 3. Backup vault file
        with open(os.path.join(self.mock_backup_dir, "data", "vault", "doc1.txt"), "w") as f:
            f.write("backup vault doc")

        # 4. Backup manifest
        with open(os.path.join(self.mock_backup_dir, "backup_manifest.json"), "w") as f:
            json.dump({"created_at": "2026-10-23T12:00:00Z"}, f)

        # 5. Backup postgres dump
        with open(os.path.join(self.mock_backup_dir, "postgres_dump.json"), "w") as f:
            json.dump({"tables": {"conversations": [1, 2, 3], "messages": [1, 2, 3, 4]}}, f)

        # Setup mock destination structure (simulating active live environment)
        os.makedirs(os.path.join(self.mock_dest_root, "data", "vault"), exist_ok=True)
        with open(os.path.join(self.mock_dest_root, "data", "conversations.json"), "w") as f:
            json.dump({"current_active_session": {"messages": [{"content": "live current msg"}]}}, f)
        with open(os.path.join(self.mock_dest_root, "data", "schedule.json"), "w") as f:
            json.dump({"current_active_schedule": ["task1"]}, f)

    def tearDown(self):
        if os.path.exists(self.sandbox_dir):
            shutil.rmtree(self.sandbox_dir, ignore_errors=True)

    def test_dry_run_does_not_modify_any_files(self):
        """Test dry run previews recovery without modifying destination files."""
        res = selective_data_recovery.perform_selective_recovery(
            backup_dir=self.mock_backup_dir,
            target_subsystem="conversations",
            destination_root=self.mock_dest_root,
            dry_run=True,
            create_safety_snapshot=False
        )
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["dry_run"])

        # Assert destination file was NOT touched
        with open(os.path.join(self.mock_dest_root, "data", "conversations.json"), "r") as f:
            data = json.load(f)
        self.assertIn("current_active_session", data)
        self.assertNotIn("backup_session", data)

    def test_selective_recovery_restores_only_target_subsystem(self):
        """Test restoring 'schedule' updates ONLY schedule.json, leaving conversations untouched."""
        res = selective_data_recovery.perform_selective_recovery(
            backup_dir=self.mock_backup_dir,
            target_subsystem="schedule",
            destination_root=self.mock_dest_root,
            dry_run=False,
            create_safety_snapshot=True
        )
        self.assertEqual(res["status"], "SUCCESS")

        # 1. schedule.json MUST have been restored from backup
        with open(os.path.join(self.mock_dest_root, "data", "schedule.json"), "r") as f:
            data = json.load(f)
        self.assertIn("backup_schedule", data)
        self.assertNotIn("current_active_schedule", data)

        # 2. conversations.json MUST NOT have been touched!
        with open(os.path.join(self.mock_dest_root, "data", "conversations.json"), "r") as f:
            data = json.load(f)
        self.assertIn("current_active_session", data)
        self.assertNotIn("backup_session", data)

        # 3. Safety snapshot MUST exist
        self.assertIsNotNone(res["safety_snapshot"])
        self.assertTrue(os.path.exists(res["safety_snapshot"]))

    def test_postgres_selective_verification(self):
        """Test postgres subsystem verification mode."""
        res = selective_data_recovery.perform_selective_recovery(
            backup_dir=self.mock_backup_dir,
            target_subsystem="postgres",
            destination_root=self.mock_dest_root,
            dry_run=True
        )
        self.assertEqual(res["status"], "DRY_RUN_PASS")
        self.assertEqual(res["records"]["conversations"], 3)
        self.assertEqual(res["records"]["messages"], 4)


if __name__ == "__main__":
    unittest.main()
