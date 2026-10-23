"""
Unit and integration tests for Research Depth Synchronization, Server Validation,
and Response Metadata Consistency.
"""
import sys
import os
import json
import unittest
import requests

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.research.research_engine import ResearchEngine


class TestDepthSynchronizationAndValidation(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()
        self.base_url = "http://localhost:3000"

    def test_determine_effective_depth_standard_not_downgraded(self):
        """Verify standard depth is not silently downgraded to quick when quotas are low/0."""
        self.engine.last_fetch_quota_remaining = 0
        self.engine.last_search_quota_remaining = 0
        
        eff_depth, warnings, degraded, reason = self.engine.determine_effective_depth("standard")
        self.assertEqual(eff_depth, "standard")
        self.assertFalse(degraded)
        self.assertIsNone(reason)

    def test_determine_effective_depth_deep(self):
        """Verify deep depth is preserved."""
        eff_depth, warnings, degraded, reason = self.engine.determine_effective_depth("deep")
        self.assertEqual(eff_depth, "deep")
        self.assertFalse(degraded)
        self.assertIsNone(reason)

    def test_determine_effective_depth_quick(self):
        """Verify quick depth is preserved."""
        eff_depth, warnings, degraded, reason = self.engine.determine_effective_depth("quick")
        self.assertEqual(eff_depth, "quick")
        self.assertFalse(degraded)
        self.assertIsNone(reason)

    def test_determine_effective_depth_invalid_fallback(self):
        """Verify invalid depth strings fallback gracefully."""
        eff_depth, warnings, degraded, reason = self.engine.determine_effective_depth("super_deep")
        self.assertEqual(eff_depth, "standard")
        self.assertTrue(degraded)
        self.assertIn("Invalid requested depth", reason)

    def test_server_validation_invalid_depth_returns_400(self):
        """Verify Flask endpoint rejects invalid depth with HTTP 400 and preserves requestId."""
        try:
            res = requests.post(
                f"{self.base_url}/api/research",
                json={
                    "question": "test query",
                    "depth": "invalid_depth_123",
                    "requestId": "test-req-999"
                },
                timeout=10
            )
            self.assertEqual(res.status_code, 400)
            data = res.json()
            self.assertFalse(data.get("success"))
            self.assertEqual(data.get("requestId"), "test-req-999")
            self.assertIn("Invalid research depth", data.get("error", ""))
        except requests.exceptions.ConnectionError:
            self.skipTest("Flask server is not running on port 3000")

    def test_server_validation_missing_question_returns_400(self):
        """Verify missing question returns HTTP 400."""
        try:
            res = requests.post(
                f"{self.base_url}/api/research",
                json={"depth": "standard"},
                timeout=10
            )
            self.assertEqual(res.status_code, 400)
            data = res.json()
            self.assertFalse(data.get("success"))
        except requests.exceptions.ConnectionError:
            self.skipTest("Flask server is not running on port 3000")


if __name__ == "__main__":
    unittest.main()
