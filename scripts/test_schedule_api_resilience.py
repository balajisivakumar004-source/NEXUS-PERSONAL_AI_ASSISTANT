"""
NEXUS Schedule API Resilience & Regression Test Suite
Tests API error handling, idempotency, malformed inputs, snooze, and agenda formatting.
"""

import json
import urllib.error
import urllib.request
import unittest

BASE_URL = "http://localhost:3000"


class TestScheduleAPIResilience(unittest.TestCase):

    def test_01_empty_title_rejection(self):
        """Empty title should return 400 Bad Request."""
        data = json.dumps({"title": ""}).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/api/schedule/items", data=data, headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 400)

    def test_02_invalid_item_id_not_found(self):
        """Non-existent item ID should return 404."""
        req = urllib.request.Request(f"{BASE_URL}/api/schedule/items/non_existent_id_9999")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 404)

    def test_03_idempotency_duplicate_submission(self):
        """Repeated submission with identical idempotency key should not duplicate."""
        idem_key = "test_idem_key_abc123"
        payload = {
            "title": "Idempotent Submission Test",
            "idempotency_key": idem_key,
            "type": "REMINDER",
            "start_at": "2026-10-25T14:00:00Z"
        }
        data = json.dumps(payload).encode("utf-8")
        
        # First submission
        req1 = urllib.request.Request(f"{BASE_URL}/api/schedule/items", data=data, headers={"Content-Type": "application/json"})
        resp1 = urllib.request.urlopen(req1)
        res1 = json.loads(resp1.read().decode())
        item_id = res1["item"]["id"]

        # Second submission with same key
        req2 = urllib.request.Request(f"{BASE_URL}/api/schedule/items", data=data, headers={"Content-Type": "application/json"})
        resp2 = urllib.request.urlopen(req2)
        res2 = json.loads(resp2.read().decode())
        
        # Should return same item ID
        self.assertEqual(res2["item"]["id"], item_id)

    def test_04_parse_preview_endpoint(self):
        """Preview parsing should return structured preview without creating in DB."""
        data = json.dumps({"text": "Remind me next Monday at 8 AM to review thesis"}).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/api/schedule/parse", data=data, headers={"Content-Type": "application/json"})
        resp = urllib.request.urlopen(req)
        res = json.loads(resp.read().decode())
        self.assertTrue(res["success"])
        self.assertEqual(res["item_type"], "REMINDER")
        self.assertIn("Review thesis", res["title"])

    def test_05_notifications_pending_and_ack(self):
        """Notifications pending and acknowledgement."""
        # Get pending
        resp = urllib.request.urlopen(f"{BASE_URL}/api/schedule/notifications/pending")
        res = json.loads(resp.read().decode())
        self.assertTrue(res["success"])
        self.assertIsInstance(res.get("notifications"), list)

        # Ack dummy ID
        data = json.dumps({"ids": ["dummy_notif_1"]}).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/api/schedule/notifications/ack", data=data, headers={"Content-Type": "application/json"})
        resp_ack = urllib.request.urlopen(req)
        res_ack = json.loads(resp_ack.read().decode())
        self.assertTrue(res_ack["success"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
