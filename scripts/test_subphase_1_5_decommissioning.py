"""
NEXUS Enterprise Security Hardening — Phase 1: Sub-Phase 1.5
Test Suite: Legacy PC Control Decommissioning & Attack Surface Reduction
Verifies complete decommission of generic PC controls, process execution, screen capture,
volume/media manipulation, secondary bridge service, and phone companion execution,
while verifying that defensive telemetry and NEXUS Shield Phase 1-5 remain 100% functional.
"""

import os
import sys
import json
import time
import socket
import unittest
import urllib.request
import urllib.error

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

SERVER_BASE_URL = "http://127.0.0.1:3000"


class TestSubphase15Decommissioning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Authenticate via canonical session_manager to obtain valid Bearer session
        from core.auth import session_manager
        sid, csrf = session_manager.create_session("subphase15_tester", role="ADMIN")
        cls.session_id = sid
        cls.csrf_token = csrf
        cls.auth_headers = {
            "Authorization": f"Bearer {sid}",
            "Origin": "http://127.0.0.1:3000"
        }

    # -------------------------------------------------------------------------
    # 1. Direct LaptopController Decommissioning Tests
    # -------------------------------------------------------------------------
    def test_01_direct_controller_execute_action_decommissioned(self):
        """Verify laptop_controller.execute_action immediately fails closed for all actions."""
        from laptop_controller.laptop_controller import laptop_controller

        actions_to_test = ["lock", "sleep", "volume_up", "volume_down", "mute", "play_pause", "screenshot", "arbitrary_cmd"]
        for act in actions_to_test:
            res = laptop_controller.execute_action(act)
            self.assertFalse(res.get("success", True), f"execute_action({act}) should fail")
            self.assertEqual(res.get("status"), "decommissioned")
            self.assertEqual(res.get("code"), 410)
            self.assertIn("decommissioned", res.get("error", "").lower())

    def test_02_direct_controller_open_app_decommissioned(self):
        """Verify laptop_controller.open_app fails closed without spawning binaries."""
        from laptop_controller.laptop_controller import laptop_controller

        apps_to_test = ["notepad", "cmd", "powershell", "calculator", "chrome", "explorer"]
        for app in apps_to_test:
            res = laptop_controller.open_app(app)
            self.assertFalse(res.get("success", True), f"open_app({app}) should fail")
            self.assertEqual(res.get("status"), "decommissioned")
            self.assertEqual(res.get("code"), 410)
            self.assertIn("decommissioned", res.get("error", "").lower())

    def test_03_direct_controller_capture_screenshot_decommissioned(self):
        """Verify laptop_controller.capture_screenshot returns decommissioned and no image data."""
        from laptop_controller.laptop_controller import laptop_controller

        res = laptop_controller.capture_screenshot()
        self.assertFalse(res.get("success", True))
        self.assertEqual(res.get("status"), "decommissioned")
        self.assertNotIn("image_data", res)

    def test_04_direct_controller_audio_disarmed(self):
        """Verify laptop_controller audio methods are completely disarmed."""
        from laptop_controller.laptop_controller import laptop_controller

        res = laptop_controller._control_audio("volume_up")
        self.assertFalse(res.get("success", True))
        self.assertEqual(res.get("status"), "decommissioned")

    def test_05_direct_controller_allowlisted_apps_empty(self):
        """Verify laptop_controller.get_allowlisted_apps returns empty list."""
        from laptop_controller.laptop_controller import laptop_controller

        apps = laptop_controller.get_allowlisted_apps()
        self.assertEqual(apps, [], "No applications should be allowlisted for launching")

    # -------------------------------------------------------------------------
    # 2. Live HTTP PC Control Decommissioning Tests
    # -------------------------------------------------------------------------
    def test_06_live_http_pc_action_fails_closed(self):
        """Verify POST /api/pc/action returns HTTP 403 with decommissioned status."""
        url = f"{SERVER_BASE_URL}/api/pc/action"
        payload = json.dumps({"action": "screenshot"}).encode("utf-8")
        headers = dict(self.auth_headers)
        headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.fail(f"Expected 403, got {resp.status}")
        except urllib.error.HTTPError as err:
            self.assertEqual(err.code, 403)
            data = json.loads(err.read().decode("utf-8"))
            self.assertFalse(data.get("success", True))
            self.assertTrue(data.get("contained", False))
            self.assertEqual(data.get("status"), "decommissioned")

    def test_07_live_http_pc_open_app_fails_closed(self):
        """Verify POST /api/pc/open-app returns HTTP 403 with decommissioned status."""
        url = f"{SERVER_BASE_URL}/api/pc/open-app"
        payload = json.dumps({"app": "notepad"}).encode("utf-8")
        headers = dict(self.auth_headers)
        headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.fail(f"Expected 403, got {resp.status}")
        except urllib.error.HTTPError as err:
            self.assertEqual(err.code, 403)
            data = json.loads(err.read().decode("utf-8"))
            self.assertFalse(data.get("success", True))
            self.assertTrue(data.get("contained", False))
            self.assertEqual(data.get("status"), "decommissioned")

    def test_08_live_http_pc_apps_decommissioned(self):
        """Verify GET /api/pc/apps returns count 0 and status decommissioned."""
        url = f"{SERVER_BASE_URL}/api/pc/apps"
        req = urllib.request.Request(url, headers=self.auth_headers, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data.get("success", False))
            self.assertEqual(data.get("status"), "decommissioned")
            self.assertEqual(data.get("count"), 0)
            self.assertEqual(data.get("apps"), [])

    # -------------------------------------------------------------------------
    # 3. Safe Read-Only Defensive Telemetry Preserved
    # -------------------------------------------------------------------------
    def test_09_live_http_read_only_telemetry_intact(self):
        """Verify GET /api/pc/telemetry returns genuine host telemetry."""
        url = f"{SERVER_BASE_URL}/api/pc/telemetry"
        req = urllib.request.Request(url, headers=self.auth_headers, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data.get("connected", False))
            self.assertIn("cpu", data)
            self.assertIn("ram", data)
            self.assertIn("storage", data)
            self.assertIn("hostname", data)
            self.assertIn("os", data)

    def test_10_live_http_pc_status_intact(self):
        """Verify GET /api/pc/status returns ONLINE status."""
        url = f"{SERVER_BASE_URL}/api/pc/status"
        req = urllib.request.Request(url, headers=self.auth_headers, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data.get("status"), "ONLINE")
            self.assertTrue(data.get("connected", False))

    def test_11_live_http_pc_processes_intact(self):
        """Verify GET /api/pc/processes returns process list without command-line exposure."""
        url = f"{SERVER_BASE_URL}/api/pc/processes?limit=5"
        req = urllib.request.Request(url, headers=self.auth_headers, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data.get("success", False))
            self.assertIsInstance(data.get("processes"), list)
            if data.get("processes"):
                proc = data["processes"][0]
                self.assertIn("pid", proc)
                self.assertIn("name", proc)
                self.assertNotIn("cmdline", proc)

    # -------------------------------------------------------------------------
    # 4. Secondary PC Bridge Decommissioning & Retirement
    # -------------------------------------------------------------------------
    def test_12_bridge_port_3001_not_listening(self):
        """Verify TCP port 3001 is closed and not listening on localhost."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        result = s.connect_ex(("127.0.0.1", 3001))
        s.close()
        self.assertNotEqual(result, 0, "Port 3001 should NOT be listening (connection must fail)")

    def test_13_bridge_endpoints_disarmed(self):
        """Verify force_kill_ultron in pc_bridge is disarmed and fails closed."""
        from server.pc_bridge import force_kill_ultron
        res = force_kill_ultron()
        self.assertFalse(res, "force_kill_ultron must return False and perform no action")

    # -------------------------------------------------------------------------
    # 5. AI Tool & Intent Routing Decommissioning Advisories
    # -------------------------------------------------------------------------
    def test_14_ai_tool_routing_decommissioned_advisory(self):
        """Verify device_router intercepts PC control requests and provides defensive guidance."""
        from core.intent.intent_router import intent_router
        from task_router.device_router import device_router

        test_commands = [
            "open notepad",
            "launch calculator",
            "turn up volume",
            "take a screenshot",
            "lock pc",
            "sleep pc"
        ]
        for cmd in test_commands:
            route_res = intent_router.route(cmd)
            self.assertTrue(route_res.get("deterministic"), f"Command '{cmd}' must be deterministic")
            intent_obj = route_res.get("intentObj", {})
            action_res = device_router.execute_action(cmd, intent_obj)
            self.assertEqual(action_res.get("status"), "decommissioned")
            self.assertIn("decommissioned", action_res.get("reply", "").lower())
            self.assertIn("shield", action_res.get("reply", "").lower())

    def test_15_ai_intent_recognizer_and_router_pc_controls(self):
        """Verify intent recognizer maps workstation commands to pc_control."""
        from core.intent.intent_recognizer import intent_recognizer

        res_vol = intent_recognizer.recognize("turn up volume")
        self.assertEqual(res_vol.get("intent"), "pc_control")
        self.assertEqual(res_vol.get("target"), "volume_up")

        res_shot = intent_recognizer.recognize("take a screenshot")
        self.assertEqual(res_shot.get("intent"), "pc_control")
        self.assertEqual(res_shot.get("target"), "screenshot")

        res_lock = intent_recognizer.recognize("lock workstation")
        self.assertEqual(res_lock.get("intent"), "pc_control")
        self.assertEqual(res_lock.get("target"), "lock")

    def test_16_phone_companion_routes_deferred(self):
        """Verify phone companion execution returns deferred advisory."""
        from core.intent.intent_router import intent_router
        from task_router.device_router import device_router

        route_res = intent_router.route("call John on phone")
        self.assertTrue(route_res.get("deterministic"))
        exec_res = device_router.execute_action("call John on phone", route_res["intentObj"])
        self.assertEqual(exec_res.get("status"), "deferred")
        self.assertIn("deferred", exec_res.get("reply", "").lower())

    # -------------------------------------------------------------------------
    # 6. Defensive Shield System Unimpaired
    # -------------------------------------------------------------------------
    def test_17_shield_phase1_to_phase5_unimpaired(self):
        """Verify NEXUS Shield defensive endpoints remain completely functional."""
        shield_endpoints = [
            "/api/shield/status",
            "/api/shield/health",
            "/api/shield/threats",
            "/api/shield/events"
        ]
        for ep in shield_endpoints:
            url = f"{SERVER_BASE_URL}{ep}"
            req = urllib.request.Request(url, headers=self.auth_headers, method="GET")
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200, f"Endpoint {ep} failed")
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIsInstance(data, dict)


if __name__ == "__main__":
    unittest.main()
