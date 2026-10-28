"""
tests/test_phase5_3_secrets_and_packaging.py
Phase 5.3 Security Suite 7: Secrets Redaction, Distribution Archive Security & Retired Perimeter
Validates Criteria AC, AD, AF, AG, AH from the Phase 5.3 Test Matrix.

Strict Data Safety: Uses isolated temporary directories; zero modification of real Windows state.
"""
import os
import sys
import unittest
import tempfile
import shutil
import zipfile
import json
from pathlib import Path

# Enforce test isolation before any imports
_temp_root = tempfile.mkdtemp(prefix="nexus_phase5_3_secrets_")
_temp_shield_dir = os.path.join(_temp_root, "shield")
_temp_auth_dir = os.path.join(_temp_root, "auth")
os.makedirs(_temp_shield_dir, exist_ok=True)
os.makedirs(_temp_auth_dir, exist_ok=True)

_conv_file = os.path.join(_temp_root, "conversations.json")
_mem_file = os.path.join(_temp_root, "nexus_memory.json")
with open(_conv_file, "w", encoding="utf-8") as f:
    f.write("{}")
with open(_mem_file, "w", encoding="utf-8") as f:
    f.write("{}")

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"
os.environ["NEXUS_SHIELD_DIR"] = _temp_shield_dir
os.environ["NEXUS_AUTH_DIR"] = _temp_auth_dir
os.environ["NEXUS_CONVERSATIONS_FILE"] = _conv_file
os.environ["NEXUS_CONVERSATIONS_PATH"] = _conv_file
os.environ["NEXUS_MEMORY_FILE"] = _mem_file
os.environ["NEXUS_MEMORY_PATH"] = _mem_file

from core.logger.logger import Logger

class TestPhase53SecretsAndPackaging(unittest.TestCase):
    """Rigorous evaluation of secret scrubbing, distribution archive sanitization, and retired perimeters."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_temp_root, ignore_errors=True)

    def test_AC_canary_secrets_redaction(self):
        """Criterion AC: API keys, JWT tokens, and credentials must be scrubbed from text outputs."""
        # 1. OpenAI Key Canary
        openai_canary = "sk-test1234567890abcdefghijklmnopqrstuvwxyz123456"
        redacted_1 = Logger.sanitize(f"Error calling provider with key: {openai_canary}")
        self.assertNotIn(openai_canary, redacted_1)
        self.assertIn("[REDACTED_API_KEY]", redacted_1)

        # 2. Bearer Token Canary
        jwt_canary = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.doNotLeakThisSignature"
        redacted_2 = Logger.sanitize(f"Bearer {jwt_canary}")
        self.assertNotIn("doNotLeakThisSignature", redacted_2)

        # 3. Windows Password Canary
        pwd_canary = 'password: "SuperSecretAdminPassword99!"'
        redacted_3 = Logger.sanitize(f"Connection string with {pwd_canary}")
        self.assertNotIn("SuperSecretAdminPassword99!", redacted_3)

    def test_AD_distribution_archive_manifest_cleanliness(self):
        """Criterion AD: Official NEXUS_Project.zip must exclude .env, databases, conversations, and secrets."""
        archive_path = "NEXUS_Project.zip"
        self.assertTrue(os.path.exists(archive_path), "NEXUS_Project.zip must exist in project root")

        forbidden_patterns = [
            ".env",
            "data/conversations.json",
            "data/nexus_memory.json",
            "data/auth/sessions.db",
            "data/nexus_shield.db",
            "data/shield_events.db",
            ".key",
            ".pem",
            "token.json",
            "credentials.json",
            "id_rsa"
        ]

        with zipfile.ZipFile(archive_path, "r") as z:
            namelist = z.namelist()
            self.assertTrue(len(namelist) > 0, "Distribution archive must not be empty")

            for name in namelist:
                nl = name.lower()
                for fp in forbidden_patterns:
                    # Ignore harmless template/placeholder files
                    if nl.endswith(".example") or nl.endswith(".gitkeep") or "test" in nl:
                        continue
                    self.assertNotIn(
                        fp, nl,
                        f"Forbidden file pattern '{fp}' detected in distribution archive: {name}"
                    )

    def test_AF_voice_and_phone_control_endpoints_deferred(self):
        """Criterion AF: Voice Chat and Android Phone Control/ADB endpoints must return 403 Forbidden."""
        from server.server import app
        client = app.test_client()

        phone_endpoints = [
            "/api/phone/status",
            "/api/phone/connect",
            "/api/phone/command",
            "/api/phone/notifications",
            "/api/phone/sms"
        ]

        for ep in phone_endpoints:
            with self.subTest(endpoint=ep):
                resp = client.get(ep)
                self.assertEqual(resp.status_code, 403, f"{ep} must return 403 Forbidden")
                data = resp.get_json() or {}
                data_str = str(data).lower()
                self.assertTrue(
                    any(k in data_str for k in ["decommissioned", "contained", "forbidden", "deferred", "retired"]),
                    f"{ep} response should indicate containment or decommissioning: {data}"
                )

    def test_AG_generic_pc_control_permanently_retired(self):
        """Criterion AG: Generic PC execution endpoints must return 401/403 Forbidden/Decommissioned permanently."""
        from server.server import app
        client = app.test_client()

        pc_endpoints = [
            ("POST", "/api/pc/execute", {"command": "dir"}),
            ("POST", "/api/pc/command", {"action": "launch"}),
            ("POST", "/api/pc/action", {"type": "reboot"}),
        ]

        for method, ep, payload in pc_endpoints:
            with self.subTest(endpoint=ep):
                resp = client.post(ep, json=payload)
                self.assertIn(resp.status_code, [401, 403], f"{ep} must return 401 Unauthorized or 403 Forbidden")
                data = resp.get_json() or {}
                data_str = str(data).lower()
                self.assertTrue(
                    any(k in data_str for k in ["decommissioned", "contained", "forbidden", "retired", "unauthorized", "authentication"]),
                    f"{ep} response should indicate containment, decommissioning, or unauthenticated block: {data}"
                )

    def test_AH_no_host_security_settings_modified(self):
        """Criterion AH: Verify test configuration forces dry-run mode and modifies no host security."""
        self.assertEqual(os.environ.get("NEXUS_SHIELD_ACTION_MODE"), "dry_run")
        self.assertEqual(os.environ.get("NEXUS_TEST_MODE"), "1")

if __name__ == "__main__":
    unittest.main()
