"""
tests/test_phase7_shield_hardening.py
Isolated Regression & Security Test Suite for Phase 7: NEXUS Shield Hardening (SHD-01..SHD-05).

All tests use isolated TemporaryDirectory / DatastoreProtectionHarness storage and mocked
host-security subprocess calls. Zero production datastores, .env secrets, or live
Defender/Firewall operations are accessed.
"""
import contextlib
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["FREE_ONLY_MODE"] = "true"

from core.system_protection.action_executor import (
    ActionExecutor,
    MockSecurityActionProvider,
    WindowsSecurityActionProvider,
)
from core.system_protection.action_store import ShieldActionStore
from core.system_protection.approval_service import ApprovalService
from core.system_protection.challenge_manager import ChallengeManager
from core.system_protection.event_store import ShieldEventStore
from core.system_protection.policy_models import (
    ActionAuditEntry,
    ActionAuthorizationLevel,
    ActionStatus,
    DefensiveActionRequest,
    DefensiveActionType,
    SecurityPolicy,
)
from core.system_protection.signal_engine import SignalEngine


class TestSHD01DefenderRemediationScope(unittest.TestCase):
    def test_01_live_provider_remediation_fails_closed_without_powershell(self):
        with patch("core.system_protection.action_executor.subprocess.run") as mock_run:
            provider = WindowsSecurityActionProvider()
            res = provider.request_remediation("12345")
            mock_run.assert_not_called()
            self.assertFalse(res["success"])
            self.assertEqual(res["provider"], "windows_defender")
            self.assertEqual(res["status"], "REMEDIATION_UNAVAILABLE")
            self.assertEqual(res["exit_code"], 404)

            res_all = provider.request_remediation("all")
            mock_run.assert_not_called()
            self.assertFalse(res_all["success"])
            self.assertEqual(res_all["status"], "REMEDIATION_UNAVAILABLE")

    def test_02_dry_run_and_mock_provider_remain_compatible(self):
        with tempfile.TemporaryDirectory() as td:
            action_store = ShieldActionStore(db_path=os.path.join(td, "shield.db"))
            event_store = ShieldEventStore(db_path=os.path.join(td, "shield.db"))
            mock_prov = MockSecurityActionProvider()
            mock_prov.add_active_detection("det-99")
            executor = ActionExecutor(
                action_store=action_store,
                event_store=event_store,
                provider=mock_prov,
                mode="dry_run",
            )
            req = DefensiveActionRequest(
                id="act_dry_01",
                assessment_id="assess_01",
                policy_id="policy_defender_remediation",
                action_type=DefensiveActionType.REQUEST_DEFENDER_REMEDIATION,
                target_type="defender_detection",
                target_id="det-99",
                target_path=None,
                target_hash=None,
                requested_at_utc=datetime.now(timezone.utc),
                status=ActionStatus.APPROVED,
                requires_approval=True,
                evidence={"threat_id": "det-99"},
            )
            self.assertTrue(action_store.create_action_request(req))
            out = executor.execute_action(req, actor="owner")
            self.assertEqual(out.status, ActionStatus.DRY_RUN_COMPLETED)


class TestSHD02AuditChainIntegrity(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.td.name, "shield.db")
        self.store = ShieldActionStore(db_path=self.db_path)

    def tearDown(self):
        self.td.cleanup()

    def _make_entry(self, entry_id: str, action_id: str = "act_1") -> ActionAuditEntry:
        return ActionAuditEntry(
            id=entry_id,
            action_id=action_id,
            timestamp_utc=datetime.now(timezone.utc),
            actor="owner",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_fingerprint="system",
            policy_id="policy_defender_scan",
            approval_mode=ActionAuthorizationLevel.USER_APPROVAL_REQUIRED,
            status=ActionStatus.DRY_RUN_COMPLETED,
            provider="dry_run_simulation",
            duration_ms=1.0,
            result={"ok": True},
            error=None,
        )

    def test_03_empty_audit_distinguishes_no_actions_vs_truncated(self):
        empty_res = self.store.verify_audit_chain()
        self.assertTrue(empty_res["valid"])
        self.assertEqual(empty_res["status"], "EMPTY_NO_ACTIONS")

        # Pending/proposed/awaiting actions alone do not trigger truncation
        req_pending = DefensiveActionRequest(
            id="act_pend",
            assessment_id="a1",
            policy_id="policy_defender_scan",
            action_type=DefensiveActionType.REQUEST_DEFENDER_QUICK_SCAN,
            target_type="system",
            target_id="system",
            target_path=None,
            target_hash=None,
            requested_at_utc=datetime.now(timezone.utc),
            status=ActionStatus.AWAITING_APPROVAL,
            requires_approval=True,
            evidence={"k": "v"},
        )
        self.assertTrue(self.store.create_action_request(req_pending))
        still_ok = self.store.verify_audit_chain()
        self.assertTrue(still_ok["valid"])
        self.assertEqual(still_ok["status"], "EMPTY_NO_ACTIONS")

        # Completed/executed action with empty audit log -> AUDIT_LOG_TRUNCATED
        self.assertTrue(self.store.update_action_status("act_pend", ActionStatus.APPROVED))
        self.assertTrue(self.store.update_action_status("act_pend", ActionStatus.EXECUTING))
        self.assertTrue(self.store.update_action_status("act_pend", ActionStatus.SUCCEEDED))
        trunc_res = self.store.verify_audit_chain()
        self.assertFalse(trunc_res["valid"])
        self.assertEqual(trunc_res["status"], "AUDIT_LOG_TRUNCATED")
        self.assertEqual(trunc_res["first_invalid_entry"]["reason"], "EMPTY_AUDIT_WITH_ACTIONS")

    def test_04_valid_chain_and_tamper_detection_and_no_startup_reseal(self):
        self.store.record_audit(self._make_entry("aud_1"))
        self.store.record_audit(self._make_entry("aud_2"))
        valid_res = self.store.verify_audit_chain()
        self.assertTrue(valid_res["valid"])
        self.assertEqual(valid_res["status"], "VERIFIED")
        self.assertEqual(valid_res["entries_checked"], 2)

        # Clear entry_hash to simulate tampering/legacy unhashed row; restart must NOT reseal it
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute("UPDATE action_audit_log SET entry_hash = '' WHERE id = 'aud_2'")

        restarted = ShieldActionStore(db_path=self.db_path)
        missing_res = restarted.verify_audit_chain()
        self.assertFalse(missing_res["valid"])
        self.assertEqual(missing_res["status"], "ENTRY_HASH_MISSING")

        # Verify row was not repaired/resealed on disk
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute("SELECT entry_hash FROM action_audit_log WHERE id = 'aud_2'").fetchone()
            self.assertEqual(row[0], "")

    def test_05_altered_and_disconnected_hash_rejected(self):
        self.store.record_audit(self._make_entry("aud_a"))
        self.store.record_audit(self._make_entry("aud_b"))

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute("UPDATE action_audit_log SET actor = 'attacker' WHERE id = 'aud_a'")
        res_tamper = self.store.verify_audit_chain()
        self.assertFalse(res_tamper["valid"])
        self.assertEqual(res_tamper["status"], "ENTRY_HASH_MISMATCH")

        # Verify aud_b disconnect when aud_a is valid
        db2_path = os.path.join(self.td.name, "shield2.db")
        store2 = ShieldActionStore(db_path=db2_path)
        store2.record_audit(self._make_entry("aud_1"))
        store2.record_audit(self._make_entry("aud_2"))
        with contextlib.closing(sqlite3.connect(db2_path)) as conn:
            with conn:
                conn.execute("UPDATE action_audit_log SET previous_hash = 'wrong_prev' WHERE id = 'aud_2'")
        res_disc = store2.verify_audit_chain()
        self.assertFalse(res_disc["valid"])
        self.assertEqual(res_disc["status"], "PREVIOUS_HASH_MISMATCH")


class TestSHD03KnownSafeBinarySuppression(unittest.TestCase):
    def setUp(self):
        self.engine = SignalEngine()
        self.env_patch = patch.dict(
            os.environ,
            {
                "SystemRoot": r"C:\Windows",
                "ProgramFiles": r"C:\Program Files",
                "ProgramFiles(x86)": r"C:\Program Files (x86)",
            },
        )
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()

    def test_06_trusted_system32_and_program_files_vs_risky_paths(self):
        with patch.object(SignalEngine, "_has_symlink_component", return_value=False), \
             patch("core.system_protection.signal_engine.os.path.islink", return_value=False):
            # Permitted SystemRoot dirs with Microsoft publisher
            self.assertTrue(self.engine.is_known_safe("svchost.exe", r"C:\Windows\System32\svchost.exe", "Microsoft Windows", True))
            self.assertTrue(self.engine.is_known_safe("cmd.exe", r"C:\Windows\SysWOW64\cmd.exe", "Microsoft Corporation", True))
            self.assertTrue(self.engine.is_known_safe("app.exe", r"C:\Windows\WinSxS\x86\app.exe", "Microsoft", True))

            # Non-Microsoft signed binary under System32 -> NOT suppressed
            self.assertFalse(self.engine.is_known_safe("tool.exe", r"C:\Windows\System32\tool.exe", "ThirdParty Corp", True))

            # Risky/writable Windows subdirs -> NOT suppressed
            for risky in [
                r"C:\Windows\Tasks\evil.exe",
                r"C:\Windows\Tracing\evil.exe",
                r"C:\Windows\Temp\evil.exe",
                r"C:\Windows\System32\Tasks\evil.exe",
                r"C:\Windows\System32\spool\drivers\evil.exe",
            ]:
                self.assertFalse(self.engine.is_known_safe("evil.exe", risky, "Microsoft Corporation", True))

            # Sibling prefix and traversal -> NOT suppressed
            self.assertFalse(self.engine.is_known_safe("fake.exe", r"C:\Windows_fake\System32\fake.exe", "Microsoft", True))
            self.assertFalse(self.engine.is_known_safe("trav.exe", r"C:\Windows\System32\..\..\Users\evil.exe", "Microsoft", True))

            # Program Files requires signed + valid publisher
            self.assertTrue(self.engine.is_known_safe("app.exe", r"C:\Program Files\Vendor\app.exe", "Vendor Inc", True))
            self.assertFalse(self.engine.is_known_safe("app.exe", r"C:\Program Files\Vendor\app.exe", "Unknown publisher", True))
            self.assertFalse(self.engine.is_known_safe("app.exe", r"C:\Program Files\Vendor\app.exe", "Vendor Inc", False))

    def test_07_malformed_env_and_symlink_or_junction_rejected(self):
        with patch.dict(os.environ, {"SystemRoot": "relative\\win", "ProgramFiles": ""}, clear=False):
            self.assertFalse(self.engine.is_known_safe("svchost.exe", r"C:\Windows\System32\svchost.exe", "Microsoft", True))

        with patch.object(SignalEngine, "_has_symlink_component", return_value=True):
            self.assertFalse(self.engine.is_known_safe("svchost.exe", r"C:\Windows\System32\svchost.exe", "Microsoft", True))

        # Real symlink test if OS privileges allow creating symlinks in temp dir
        with tempfile.TemporaryDirectory() as td:
            real_dir = Path(td) / "real_sys32"
            real_dir.mkdir()
            target_exe = real_dir / "svchost.exe"
            target_exe.write_bytes(b"MZ")
            link_dir = Path(td) / "System32"
            try:
                os.symlink(real_dir, link_dir, target_is_directory=True)
            except OSError:
                # Non-elevated Windows without Developer Mode cannot create symlinks;
                # deterministic _has_symlink_component check above verifies symlink/reparse rejection.
                return
            with patch.dict(os.environ, {"SystemRoot": td}):
                self.assertFalse(
                    self.engine.is_known_safe("svchost.exe", str(link_dir / "svchost.exe"), "Microsoft", True)
                )


class TestSHD04MissingSessionAuthorization(unittest.TestCase):
    def test_08_challenge_approve_reject_fail_closed_and_accept_valid_session(self):
        from tests.datastore_guard import DatastoreProtectionHarness

        with DatastoreProtectionHarness():
            from server.server import app

            for path in [
                "/api/shield/actions/act_1/challenge",
                "/api/shield/actions/act_1/approve",
                "/api/shield/actions/act_1/reject",
            ]:
                for bad_session in [
                    None,
                    {"session_id": "s1"},
                    {"username": "owner"},
                    {"username": ""},
                ]:
                    with patch("server.blueprints.shield.get_request_session", return_value=(bad_session, "cookie")):
                        with patch("core.system_protection.threat_monitoring_service") as mock_svc:
                            with app.test_request_context(path, method="POST", json={"challenge_token": "tok"}):
                                if path.endswith("/challenge"):
                                    from server.blueprints.shield import api_shield_action_challenge
                                    resp, code = api_shield_action_challenge("act_1")
                                elif path.endswith("/approve"):
                                    from server.blueprints.shield import api_shield_action_approve
                                    resp, code = api_shield_action_approve("act_1")
                                else:
                                    from server.blueprints.shield import api_shield_action_reject
                                    resp, code = api_shield_action_reject("act_1")
                                self.assertEqual(code, 401)
                                self.assertFalse(resp.get_json()["success"])
                                mock_svc.request_approval_challenge.assert_not_called()
                                mock_svc.approve_action.assert_not_called()
                                mock_svc.reject_action.assert_not_called()

            # Valid session_id and session_hash reach threat_monitoring_service
            for valid_sess in [
                {"username": "owner", "session_id": "sid_1"},
                {"username": "owner", "session_hash": "shash_1"},
            ]:
                with patch("server.blueprints.shield.get_request_session", return_value=(valid_sess, "cookie")):
                    with patch("core.system_protection.threat_monitoring_service") as mock_svc:
                        mock_svc.request_approval_challenge.return_value = (True, "raw_tok", {"challenge_id": "c1", "expires_at_utc": "2099-01-01T00:00:00Z"}, "ok")
                        with app.test_request_context("/api/shield/actions/act_1/challenge", method="POST"):
                            from server.blueprints.shield import api_shield_action_challenge
                            resp, code = api_shield_action_challenge("act_1")
                            self.assertEqual(code, 200)
                            self.assertTrue(resp.get_json()["success"])

    def test_08b_shield_status_owner_only_authorization_matrix(self):
        from tests.datastore_guard import DatastoreProtectionHarness

        with DatastoreProtectionHarness():
            from server.server import app

            client = app.test_client()

            # Case 1: Unauthenticated -> 401, no telemetry collection
            with patch("core.system_protection.system_protection_service.get_security_snapshot") as mock_snap:
                resp = client.get("/api/shield/status")
                self.assertEqual(resp.status_code, 401)
                mock_snap.assert_not_called()

            # Case 2: Non-OWNER roles (USER, DEVELOPER) -> 403, no telemetry collection
            for role in ("USER", "DEVELOPER"):
                non_owner = {"username": f"user_{role.lower()}", "role": role, "session_id": f"sid_{role.lower()}"}
                with patch("core.auth.decorators.get_request_session", return_value=(non_owner, "cookie")), \
                     patch("server.server.get_request_session", return_value=(non_owner, "cookie")), \
                     patch("core.system_protection.system_protection_service.get_security_snapshot") as mock_snap:
                    resp = client.get("/api/shield/status")
                    self.assertEqual(resp.status_code, 403, f"Expected 403 for role={role}, got {resp.status_code}")
                    mock_snap.assert_not_called()

            # Case 3: OWNER (role="ADMIN") -> 200 with snapshot structure, called once
            owner_sess = {"username": "owner", "role": "ADMIN", "session_id": "sid_owner"}
            mock_snapshot = MagicMock()
            mock_snapshot.status = "success"
            mock_snapshot.cache_hit = False
            mock_snapshot.checked_at = "2026-12-02T00:00:00Z"
            mock_snapshot.timings_ms = {"rate_limited": False}
            mock_snapshot.to_dict.return_value = {
                "health_evaluation": {"score": 100},
                "recent_threats": [],
                "defender": {},
                "firewall": {},
            }
            with patch("core.auth.decorators.get_request_session", return_value=(owner_sess, "cookie")), \
                 patch("server.server.get_request_session", return_value=(owner_sess, "cookie")), \
                 patch("core.system_protection.system_protection_service.get_security_snapshot", return_value=mock_snapshot) as mock_snap:
                resp = client.get("/api/shield/status")
                self.assertEqual(resp.status_code, 200)
                body = resp.get_json()
                self.assertTrue(body["success"])
                self.assertEqual(body["status"], "success")
                self.assertIn("data", body)
                mock_snap.assert_called_once()


class TestSHD05AuditIdentifierUniqueness(unittest.TestCase):
    def test_09_all_five_audit_prefixes_unique_within_same_second(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "shield.db")
            action_store = ShieldActionStore(db_path=db_path)
            event_store = ShieldEventStore(db_path=db_path)
            mock_prov = MockSecurityActionProvider()
            executor = ActionExecutor(action_store=action_store, event_store=event_store, provider=mock_prov, mode="dry_run")
            chal_mgr = ChallengeManager(action_store=action_store)
            approval_svc = ApprovalService(action_store=action_store, executor=executor, challenge_mgr=chal_mgr)

            fixed_now = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)

            def _make_req(req_id: str) -> DefensiveActionRequest:
                req = DefensiveActionRequest(
                    id=req_id,
                    assessment_id="assess_1",
                    policy_id="policy_defender_scan",
                    action_type=DefensiveActionType.REQUEST_DEFENDER_CUSTOM_SCAN,
                    target_type="system",
                    target_id="system",
                    target_path=None,
                    target_hash=None,
                    requested_at_utc=fixed_now,
                    status=ActionStatus.PROPOSED,
                    requires_approval=True,
                    evidence={"ev": 1},
                )
                self.assertTrue(action_store.create_action_request(req))
                return req

            with patch("core.system_protection.approval_service._iso_now", return_value=fixed_now):
                # 1. audit_chal_ (2x same second, same action)
                r1 = _make_req("act_same_001")
                ok1, tok1, _, _ = approval_svc.request_approval_challenge(r1.id, "sess1", "owner")
                ok2, _, _, _ = approval_svc.request_approval_challenge(r1.id, "sess1", "owner")
                self.assertTrue(ok1 and ok2)

                # 2. audit_appr_ & audit_ (approve + execute in same second)
                ok_appr, _, _ = approval_svc.approve_action(r1.id, tok1, "sess1", "owner")
                self.assertTrue(ok_appr)

                # 3. audit_toctou_ (TOCTOU failure when policy disabled)
                r2 = _make_req("act_same_002")
                ok3, tok3, _, _ = approval_svc.request_approval_challenge(r2.id, "sess1", "owner")
                self.assertTrue(ok3)
                action_store.set_policy_enabled("policy_defender_scan", False)
                ok_toc, _, _ = approval_svc.approve_action(r2.id, tok3, "sess1", "owner")
                self.assertFalse(ok_toc)

                # 4. audit_rej_ (reject twice across distinct requests in same second)
                r3 = _make_req("act_same_003")
                ok_rej, _, _ = approval_svc.reject_action(r3.id, "nope", "sess1", "owner")
                self.assertTrue(ok_rej)

            history = action_store.get_audit_history(limit=50)
            ids = [e.id for e in history]
            self.assertEqual(len(ids), len(set(ids)))
            for expected_prefix in ("audit_chal_", "audit_appr_", "audit_toctou_", "audit_rej_", "audit_act_same"):
                self.assertTrue(any(i.startswith(expected_prefix) for i in ids), f"Missing prefix {expected_prefix} in {ids}")


if __name__ == "__main__":
    unittest.main()
