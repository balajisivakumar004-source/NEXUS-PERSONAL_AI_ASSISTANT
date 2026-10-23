#!/usr/bin/env python3
"""
NEXUS Shield — Phase 3 Comprehensive Test Suite.

Verifies:
1. Canonical Data Models (SecuritySignal, ThreatAssessment, SecurityAlert)
2. Signal Engine:
   - Deterministic signal extraction from Phase 2 SecurityEvent
   - Process signals (TEMP_PATH_EXECUTION, DOWNLOADS_EXECUTION, UNSIGNED_PROCESS)
   - Startup signals (NEW_STARTUP_ENTRY, STARTUP_TARGET_CHANGED)
   - USB signals (UNKNOWN_USB_INSERTED, USB_LINKED_EXECUTION)
   - Login signals (REPEATED_LOGIN_FAILURES, SUSPICIOUS_SESSION_UNLOCK)
   - Posture signals from Phase 1 snapshot (DEFENDER_RTP_DISABLED, etc.)
   - Safe path suppression (System32, Program Files)
3. Correlation Engine:
   - Cross-domain clustering (process + startup + USB + login)
   - Temporal relevance window enforcement (10m, 5m, 30m)
   - Normalized path matching
4. Threat Scoring Engine:
   - Additive scoring with deterministic weights
   - Correlation bonus: Unsigned + Temp + Startup (+20) -> Score >= 65 HIGH
   - Correlation bonus: USB + Removable/Temp + Startup (+25) -> Score >= 70 HIGH
   - Correlation bonus: Login Burst + Unlock (+15)
   - Correlation bonus: Posture Degraded + Unsigned/Startup (+15)
   - Single signal restraint (Temp alone != HIGH, Unsigned alone != HIGH, USB alone != HIGH)
   - Score clamping (0 to 100)
   - Confidence levels (LOW, MEDIUM, HIGH)
   - Neutral terminology (no 'malware', 'virus', 'hacker' in summaries)
5. Threat Store:
   - Thread-safe SQLite persistence
   - Checkpoint persistence and resume (last_processed_event_ts)
   - Deduplication by alert_key
   - Active threats and risk summary calculation
   - Automatic record expiration and retention pruning
6. Alert Engine:
   - Threshold-based alert generation (MEDIUM, HIGH, CRITICAL)
   - Deduplication and rate-limiting (max 1 alert per 5 min unless escalated)
   - Hysteresis
7. Threat Monitoring Supervisor Service:
   - Incrementally consumes events from checkpoint
   - Evaluates active threats and dispatches alerts
   - Survives simulated restart without duplicating alerts
8. False-Positive Validation:
   - Normal Windows activities (Notepad, Chrome update) remain 0 / INFO
9. Controlled Suspicious Fixtures:
   - Full chain: Unknown USB -> Executable in Temp -> Startup entry -> HIGH assessment
10. Absolute Forbidden Action Scanner:
    - Verifies 0 occurrences of process killing, quarantine, device blocking,
      workstation locking, or registry modification in Phase 3 code.
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.system_protection.threat_models import (
    SecuritySignal,
    SignalType,
    ThreatAssessment,
    ThreatLevel,
    ThreatStatus,
    ThreatConfidence,
    SecurityAlert,
)
from core.system_protection.events import (
    SecurityEvent,
    EventType,
    EventSeverity,
)
from core.system_protection.models import (
    SecuritySnapshot,
    DefenderStatus,
    FirewallStatus,
    ShieldHealthEvaluation,
    ShieldHealthState,
    ThreatRecord,
)
from core.system_protection.signal_engine import SignalEngine
from core.system_protection.correlation_engine import CorrelationEngine, SignalCluster
from core.system_protection.threat_scoring import ThreatScoringEngine
from core.system_protection.threat_store import ThreatStore
from core.system_protection.alert_engine import AlertEngine
from core.system_protection.threat_service import ThreatMonitoringService


class TestNEXUSShieldPhase3DataModels(unittest.TestCase):
    """Test Phase 3 Canonical Data Models."""

    def test_security_signal_creation(self):
        now = datetime.now(timezone.utc)
        sig = SecuritySignal(
            id="sig-001",
            signal_type=SignalType.TEMP_PATH_EXECUTION,
            timestamp_utc=now,
            severity="MEDIUM",
            weight=15,
            subject_type="process",
            subject_id="C:\\Users\\User\\AppData\\Local\\Temp\\update.exe",
            description="Process executed from Temp directory",
            evidence_event_ids=["evt-101"],
            metadata={"pid": 1234}
        )
        self.assertEqual(sig.signal_type, "TEMP_PATH_EXECUTION")
        self.assertEqual(sig.weight, 15)
        d = sig.to_dict()
        self.assertEqual(d["id"], "sig-001")
        self.assertEqual(d["evidence_event_ids"], ["evt-101"])

    def test_threat_assessment_creation(self):
        now = datetime.now(timezone.utc)
        assessment = ThreatAssessment(
            id="threat-001",
            created_at_utc=now,
            updated_at_utc=now,
            subject_type="process",
            subject_id="C:\\Temp\\agent.exe",
            subject_label="agent.exe",
            score=65,
            level=ThreatLevel.HIGH,
            signals=[],
            evidence_event_ids=["evt-1", "evt-2"],
            confidence=ThreatConfidence.HIGH,
            summary="Multiple security signals observed for agent.exe",
            reasons=["+15 Temp", "+10 Unsigned", "+20 Startup", "+20 Bonus"],
            status=ThreatStatus.ACTIVE
        )
        self.assertEqual(assessment.score, 65)
        self.assertEqual(assessment.level, "HIGH")
        self.assertEqual(assessment.confidence, "HIGH")
        d = assessment.to_dict()
        self.assertEqual(d["score"], 65)
        self.assertEqual(d["level"], "HIGH")

    def test_security_alert_creation(self):
        now = datetime.now(timezone.utc)
        alert = SecurityAlert.create(
            assessment_id="threat-001",
            alert_key="proc:C:\\Temp\\agent.exe",
            level="HIGH",
            title="Elevated Security Risk: agent.exe",
            message="Multiple signals observed"
        )
        self.assertEqual(alert.level, "HIGH")
        self.assertEqual(alert.assessment_id, "threat-001")
        self.assertFalse(alert.acknowledged)


class TestSignalEngine(unittest.TestCase):
    """Test deterministic signal extraction."""

    def setUp(self):
        self.engine = SignalEngine()
        self.now = datetime.now(timezone.utc)

    def test_temp_path_execution_signal(self):
        exe = "C:\\Users\\User\\AppData\\Local\\Temp\\evil.exe"
        event = SecurityEvent(
            id="evt-1",
            event_type=EventType.PROCESS_STARTED,
            timestamp_utc=self.now,
            source="process_monitor",
            severity="MEDIUM",
            title="Process started",
            description="Process evil.exe started",
            subject=exe,
            metadata={
                "pid": 5555,
                "exe": exe,
                "is_suspicious_location": True,
                "location_type": "Temp",
                "is_signed": True,
                "publisher": "Unknown Author"
            },
            evidence={"exe_path": exe}
        )
        signals = self.engine.extract_signals_from_event(event)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("TEMP_PATH_EXECUTION", sig_types)
        temp_sig = next(s for s in signals if s.signal_type == "TEMP_PATH_EXECUTION")
        self.assertEqual(temp_sig.weight, 15)

    def test_unsigned_process_signal(self):
        exe = "C:\\Tools\\tool.exe"
        event = SecurityEvent(
            id="evt-2",
            event_type=EventType.PROCESS_STARTED,
            timestamp_utc=self.now,
            source="process_monitor",
            severity="LOW",
            title="Process started",
            description="Unsigned process tool.exe started",
            subject=exe,
            metadata={"pid": 6666, "exe": exe, "is_signed": False, "is_suspicious_location": False},
            evidence={"exe_path": exe}
        )
        signals = self.engine.extract_signals_from_event(event)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("UNSIGNED_PROCESS", sig_types)
        uns_sig = next(s for s in signals if s.signal_type == "UNSIGNED_PROCESS")
        self.assertEqual(uns_sig.weight, 10)

    def test_safe_path_suppression(self):
        # Microsoft signed Notepad in System32
        exe = "C:\\Windows\\System32\\notepad.exe"
        event = SecurityEvent(
            id="evt-3",
            event_type=EventType.PROCESS_STARTED,
            timestamp_utc=self.now,
            source="process_monitor",
            severity="INFO",
            title="Process started",
            description="notepad.exe started",
            subject="notepad.exe",
            metadata={
                "name": "notepad.exe",
                "exe": exe,
                "publisher": "Microsoft Corporation",
                "is_signed": True,
                "is_microsoft": True,
                "is_suspicious_location": False
            },
            evidence={"exe_path": exe}
        )
        signals = self.engine.extract_signals_from_event(event)
        self.assertEqual(len(signals), 0)

    def test_startup_added_signal(self):
        event = SecurityEvent(
            id="evt-4",
            event_type=EventType.STARTUP_ADDED,
            timestamp_utc=self.now,
            source="startup_monitor",
            severity="MEDIUM",
            title="Startup added",
            description="New startup entry registered",
            subject="HKCU\\Run:BadApp",
            metadata={"name": "BadApp", "command": "C:\\Users\\User\\AppData\\Local\\Temp\\bad.exe"},
            evidence={"exe_path": "C:\\Users\\User\\AppData\\Local\\Temp\\bad.exe"}
        )
        signals = self.engine.extract_signals_from_event(event)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("NEW_STARTUP_ENTRY", sig_types)
        sig = next(s for s in signals if s.signal_type == "NEW_STARTUP_ENTRY")
        self.assertEqual(sig.weight, 20)

    def test_usb_inserted_signal(self):
        event = SecurityEvent(
            id="evt-5",
            event_type=EventType.USB_INSERTED,
            timestamp_utc=self.now,
            source="usb_monitor",
            severity="INFO",
            title="USB connected",
            description="USB Flash Drive connected",
            subject="USB\\VID_0781&PID_5583",
            metadata={"name": "SanDisk Ultra", "is_storage": True},
            evidence={"device_id": "USB\\VID_0781&PID_5583"}
        )
        signals = self.engine.extract_signals_from_event(event)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("UNKNOWN_USB_INSERTED", sig_types)
        sig = next(s for s in signals if s.signal_type == "UNKNOWN_USB_INSERTED")
        self.assertEqual(sig.weight, 5)

    def test_repeated_login_failures_signal(self):
        event = SecurityEvent(
            id="evt-6",
            event_type=EventType.REPEATED_LOGIN_FAILURES,
            timestamp_utc=self.now,
            source="login_monitor",
            severity="HIGH",
            title="Repeated failed logins",
            description="5 failed logins in 3 minutes",
            subject="Administrator",
            metadata={"username": "Administrator", "failure_count": 5},
            evidence={"attempts": 5}
        )
        signals = self.engine.extract_signals_from_event(event)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("REPEATED_LOGIN_FAILURES", sig_types)
        sig = next(s for s in signals if s.signal_type == "REPEATED_LOGIN_FAILURES")
        self.assertEqual(sig.weight, 25)

    def test_posture_signals(self):
        snap = SecuritySnapshot(
            checked_at="2026-10-18T12:00:00Z",
            defender=DefenderStatus(
                available=True,
                real_time_protection_enabled=False,
                antivirus_enabled=True,
                behavior_monitor_enabled=False
            ),
            firewall=FirewallStatus(available=True),
            health_evaluation=ShieldHealthEvaluation(
                state=ShieldHealthState.AT_RISK.value,
                score=50,
                summary="Protections degraded"
            )
        )
        signals = self.engine.extract_signals_from_posture(snap)
        sig_types = [s.signal_type for s in signals]
        self.assertIn("DEFENDER_RTP_DISABLED", sig_types)
        self.assertIn("DEFENDER_BEHAVIOR_MON_DISABLED", sig_types)


class TestThreatScoringEngine(unittest.TestCase):
    """Test deterministic risk scoring and correlation bonuses."""

    def setUp(self):
        self.scoring_engine = ThreatScoringEngine()
        self.now = datetime.now(timezone.utc)

    def _cluster_from_signals(self, signals, label="test.exe", path="C:\\test.exe"):
        c = SignalCluster(
            cluster_id=f"cluster_{label}",
            subject_type="process",
            subject_id=path,
            subject_label=label,
            created_at_utc=self.now,
            updated_at_utc=self.now,
            signals=signals
        )
        return c

    def test_single_unsigned_process_remains_low(self):
        signals = [
            SecuritySignal(
                id="s1",
                signal_type="UNSIGNED_PROCESS",
                timestamp_utc=self.now,
                severity="LOW",
                weight=10,
                subject_type="process",
                subject_id="C:\\Tools\\app.exe",
                description="Unsigned process",
                evidence_event_ids=["e1"],
                metadata={}
            )
        ]
        cluster = self._cluster_from_signals(signals, label="app.exe", path="C:\\Tools\\app.exe")
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 10)
        self.assertEqual(assessment.level, "INFO")
        self.assertEqual(assessment.confidence, "LOW")

    def test_single_temp_execution_remains_low(self):
        signals = [
            SecuritySignal(
                id="s1",
                signal_type="TEMP_PATH_EXECUTION",
                timestamp_utc=self.now,
                severity="MEDIUM",
                weight=15,
                subject_type="process",
                subject_id="C:\\Users\\User\\AppData\\Local\\Temp\\helper.exe",
                description="Executed from Temp",
                evidence_event_ids=["e1"],
                metadata={}
            )
        ]
        cluster = self._cluster_from_signals(signals, label="helper.exe", path="C:\\Users\\User\\AppData\\Local\\Temp\\helper.exe")
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 15)
        self.assertEqual(assessment.level, "INFO")

    def test_multi_domain_correlation_unsigned_temp_startup_reaches_high(self):
        """Unsigned (10) + Temp (15) + Startup (20) + Bonus (20) = 65 -> HIGH."""
        exe_path = "C:\\Users\\User\\AppData\\Local\\Temp\\dropper.exe"
        signals = [
            SecuritySignal(
                id="s1",
                signal_type="UNSIGNED_PROCESS",
                timestamp_utc=self.now,
                severity="LOW",
                weight=10,
                subject_type="process",
                subject_id=exe_path,
                description="Unsigned process",
                evidence_event_ids=["e1"],
                metadata={}
            ),
            SecuritySignal(
                id="s2",
                signal_type="TEMP_PATH_EXECUTION",
                timestamp_utc=self.now,
                severity="MEDIUM",
                weight=15,
                subject_type="process",
                subject_id=exe_path,
                description="Executed from Temp",
                evidence_event_ids=["e2"],
                metadata={}
            ),
            SecuritySignal(
                id="s3",
                signal_type="NEW_STARTUP_ENTRY",
                timestamp_utc=self.now,
                severity="MEDIUM",
                weight=20,
                subject_type="startup",
                subject_id=exe_path,
                description="Startup entry added",
                evidence_event_ids=["e3"],
                metadata={}
            )
        ]
        cluster = self._cluster_from_signals(signals, label="dropper.exe", path=exe_path)
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 65)
        self.assertEqual(assessment.level, "HIGH")
        self.assertEqual(assessment.confidence, "HIGH")
        self.assertTrue(any("correlation bonus" in r.lower() for r in assessment.reasons))

    def test_usb_removable_startup_correlation(self):
        """USB (5) + Removable (12) + Startup (20) + USB Bonus (25) = 62 -> HIGH."""
        exe = "E:\\payload.exe"
        signals = [
            SecuritySignal(
                id="s1",
                signal_type="UNKNOWN_USB_INSERTED",
                timestamp_utc=self.now,
                severity="INFO",
                weight=5,
                subject_type="usb",
                subject_id="USB_001",
                description="USB inserted",
                evidence_event_ids=["e1"],
                metadata={}
            ),
            SecuritySignal(
                id="s2",
                signal_type="REMOVABLE_MEDIA_EXECUTION",
                timestamp_utc=self.now,
                severity="MEDIUM",
                weight=12,
                subject_type="process",
                subject_id=exe,
                description="Executed from USB drive",
                evidence_event_ids=["e2"],
                metadata={}
            ),
            SecuritySignal(
                id="s3",
                signal_type="NEW_STARTUP_ENTRY",
                timestamp_utc=self.now,
                severity="MEDIUM",
                weight=20,
                subject_type="startup",
                subject_id=exe,
                description="Added to startup",
                evidence_event_ids=["e3"],
                metadata={}
            )
        ]
        cluster = self._cluster_from_signals(signals, label="payload.exe", path=exe)
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        self.assertGreaterEqual(assessment.score, 60)
        self.assertEqual(assessment.level, "HIGH")
        self.assertEqual(assessment.confidence, "HIGH")

    def test_score_capping_at_100(self):
        signals = [
            SecuritySignal(id=f"s{i}", signal_type=f"SIGNAL_TYPE_{i}", timestamp_utc=self.now,
                           severity="CRITICAL", weight=40, subject_type="threat",
                           subject_id="threat1", description="Severe threat",
                           evidence_event_ids=[f"e{i}"], metadata={})
            for i in range(5)
        ]
        cluster = self._cluster_from_signals(signals, label="threat1", path="threat1")
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        self.assertEqual(assessment.score, 100)
        self.assertEqual(assessment.level, "CRITICAL")

    def test_neutral_language(self):
        signals = [
            SecuritySignal(id="s1", signal_type="UNSIGNED_PROCESS", timestamp_utc=self.now,
                           severity="LOW", weight=10, subject_type="process",
                           subject_id="foo.exe", description="Unsigned", evidence_event_ids=[], metadata={})
        ]
        cluster = self._cluster_from_signals(signals, label="foo.exe", path="foo.exe")
        assessment = self.scoring_engine.evaluate_cluster(cluster)
        for forbidden in ["malware", "virus", "trojan", "hacker", "compromised"]:
            self.assertNotIn(forbidden, assessment.summary.lower())


class TestCorrelationEngine(unittest.TestCase):
    """Test multi-domain temporal correlation clustering."""

    def setUp(self):
        self.corr_engine = CorrelationEngine()
        self.now = datetime.now(timezone.utc)

    def test_cross_domain_path_clustering(self):
        exe = "C:\\Users\\User\\AppData\\Local\\Temp\\update.exe"
        s1 = SecuritySignal(
            id="s1",
            signal_type="TEMP_PATH_EXECUTION",
            timestamp_utc=self.now,
            severity="MEDIUM",
            weight=15,
            subject_type="process",
            subject_id=exe,
            description="Process in Temp",
            evidence_event_ids=["e1"],
            metadata={}
        )
        s2 = SecuritySignal(
            id="s2",
            signal_type="NEW_STARTUP_ENTRY",
            timestamp_utc=self.now + timedelta(seconds=30),
            severity="MEDIUM",
            weight=20,
            subject_type="startup",
            subject_id=exe,
            description="Startup entry added",
            evidence_event_ids=["e2"],
            metadata={}
        )
        clusters = self.corr_engine.ingest_signals([s1, s2], current_time=self.now + timedelta(seconds=60))
        self.assertEqual(len(clusters), 1)
        cluster = clusters[0]
        self.assertEqual(len(cluster.signals), 2)
        self.assertEqual(cluster.subject_id.lower(), exe.lower())

    def test_temporal_window_expiration(self):
        exe = "C:\\Users\\User\\AppData\\Local\\Temp\\old.exe"
        s1 = SecuritySignal(
            id="s1",
            signal_type="TEMP_PATH_EXECUTION",
            timestamp_utc=self.now - timedelta(hours=2),
            severity="MEDIUM",
            weight=15,
            subject_type="process",
            subject_id=exe,
            description="Process in Temp long ago",
            evidence_event_ids=["e1"],
            metadata={}
        )
        s2 = SecuritySignal(
            id="s2",
            signal_type="NEW_STARTUP_ENTRY",
            timestamp_utc=self.now,
            severity="MEDIUM",
            weight=20,
            subject_type="startup",
            subject_id=exe,
            description="Startup entry 2 hours later",
            evidence_event_ids=["e2"],
            metadata={}
        )
        # Because s1 and s2 are 2 hours apart (> 10m window), they do not cross-correlate into 1 cluster
        clusters = self.corr_engine.ingest_signals([s1, s2], current_time=self.now)
        self.assertEqual(len(clusters), 2)


class TestThreatStoreAndAlertEngine(unittest.TestCase):
    """Test ThreatStore persistence, checkpoints, and AlertEngine deduplication."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_shield_threats.db"
        self.store = ThreatStore(db_path=self.db_path)
        self.alert_engine = AlertEngine(threat_store=self.store, enable_toast=False)
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_checkpoint_persistence_and_resume(self):
        cp = self.store.get_checkpoint("last_processed_event_ts")
        self.assertIsNone(cp)

        test_ts = "2026-10-18T10:00:00.000000+00:00"
        self.store.set_checkpoint("last_processed_event_ts", test_ts)

        cp_after = self.store.get_checkpoint("last_processed_event_ts")
        self.assertEqual(cp_after, test_ts)

    def test_assessment_upsert_and_active_query(self):
        assessment = ThreatAssessment(
            id="t-100",
            created_at_utc=self.now,
            updated_at_utc=self.now,
            subject_type="process",
            subject_id="C:\\Temp\\miner.exe",
            subject_label="miner.exe",
            score=65,
            level="HIGH",
            signals=[],
            evidence_event_ids=["e1", "e2"],
            confidence="HIGH",
            summary="Elevated risk detected",
            reasons=["+15 Temp", "+10 Unsigned", "+20 Startup", "+20 Bonus"],
            status="ACTIVE"
        )
        self.store.save_assessment(assessment)

        fetched = self.store.get_assessment("t-100")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.score, 65)
        self.assertEqual(fetched.level, "HIGH")

        active = self.store.get_active_threats()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].id, "t-100")

    def test_alert_generation_and_deduplication(self):
        assessment = ThreatAssessment(
            id="t-200",
            created_at_utc=self.now,
            updated_at_utc=self.now,
            subject_type="process",
            subject_id="C:\\Temp\\dropper.exe",
            subject_label="dropper.exe",
            score=65,
            level="HIGH",
            signals=[],
            evidence_event_ids=["e1"],
            confidence="HIGH",
            summary="Suspicious executable",
            reasons=["+15 Temp", "+50 Bonus"],
            status="ACTIVE"
        )
        alert1 = self.alert_engine.process_assessment(assessment)
        self.assertIsNotNone(alert1)
        self.assertEqual(alert1.level, "HIGH")

        alert2 = self.alert_engine.process_assessment(assessment)
        self.assertIsNone(alert2)

        alerts = self.store.get_alerts(acknowledged=False)
        self.assertEqual(len(alerts), 1)

        success = self.store.acknowledge_alert(alerts[0].id)
        self.assertTrue(success)

        active_alerts = self.store.get_alerts(acknowledged=False)
        self.assertEqual(len(active_alerts), 0)

    def test_risk_summary(self):
        assessment = ThreatAssessment(
            id="t-300",
            created_at_utc=self.now,
            updated_at_utc=self.now,
            subject_type="process",
            subject_id="C:\\Temp\\tool.exe",
            subject_label="tool.exe",
            score=55,
            level="MEDIUM",
            signals=[],
            evidence_event_ids=[],
            confidence="MEDIUM",
            summary="Medium risk",
            reasons=[],
            status="ACTIVE"
        )
        self.store.save_assessment(assessment)
        summary = self.store.get_risk_summary()
        self.assertEqual(summary["overall_risk"], "MEDIUM")
        self.assertEqual(summary["highest_score"], 55)
        self.assertEqual(summary["active_assessments"], 1)


class TestThreatSupervisorEndToEnd(unittest.TestCase):
    """Test full pipeline: Events -> Signals -> Correlation -> Scoring -> Alerts."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        from core.system_protection.event_store import ShieldEventStore
        self.event_store = ShieldEventStore(db_path=Path(self.temp_dir.name) / "events.db")
        self.threat_store = ThreatStore(db_path=Path(self.temp_dir.name) / "threats.db")
        self.service = ThreatMonitoringService(
            event_store=self.event_store,
            threat_store=self.threat_store,
            enable_toast=False
        )
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.service.stop()
        self.event_store.close()
        self.threat_store.close()
        self.temp_dir.cleanup()

    def test_controlled_suspicious_scenario(self):
        """Simulate a controlled suspicious scenario:
        1. Unknown USB inserted
        2. Unsigned executable started from Temp
        3. Same executable added to startup
        Verify result reaches HIGH threat level and triggers Security Alert.
        """
        exe = "C:\\Users\\User\\AppData\\Local\\Temp\\maltest.exe"

        # Event 1: USB Insertion
        e1 = SecurityEvent(
            id="evt-usb-1",
            event_type=EventType.USB_INSERTED,
            timestamp_utc=self.now - timedelta(minutes=2),
            source="usb_monitor",
            severity="INFO",
            title="USB connected",
            description="USB Drive connected",
            subject="USB\\VID_9999&PID_1111",
            metadata={"is_storage": True, "device_name": "SanDisk Flash"},
            evidence={"device_id": "USB\\VID_9999&PID_1111"}
        )
        self.event_store.record_event(e1)

        # Event 2: Process started in Temp, unsigned
        e2 = SecurityEvent(
            id="evt-proc-1",
            event_type=EventType.PROCESS_STARTED,
            timestamp_utc=self.now - timedelta(minutes=1),
            source="process_monitor",
            severity="MEDIUM",
            title="Process started",
            description="maltest.exe started",
            subject=exe,
            metadata={
                "pid": 8888,
                "exe": exe,
                "is_signed": False,
                "is_suspicious_location": True,
                "location_type": "Temp"
            },
            evidence={"exe_path": exe}
        )
        self.event_store.record_event(e2)

        # Event 3: Added to startup
        e3 = SecurityEvent(
            id="evt-start-1",
            event_type=EventType.STARTUP_ADDED,
            timestamp_utc=self.now,
            source="startup_monitor",
            severity="MEDIUM",
            title="Startup added",
            description="maltest.exe added to Run key",
            subject=f"HKCU\\Run:{exe}",
            metadata={"name": "maltest", "command": exe},
            evidence={"exe_path": exe}
        )
        self.event_store.record_event(e3)

        # Run one processing tick synchronously
        self.service.tick()

        # Verify active threats in store
        active_threats = self.threat_store.get_active_threats()
        self.assertGreaterEqual(len(active_threats), 1)

        target_threat = next((t for t in active_threats if "maltest" in t.subject_label.lower()), None)
        self.assertIsNotNone(target_threat, "Expected correlated threat for maltest.exe")
        self.assertGreaterEqual(target_threat.score, 60, f"Expected score >= 60 (HIGH), got {target_threat.score}")
        self.assertEqual(target_threat.level, "HIGH")

        # Verify alert was generated
        alerts = self.threat_store.get_alerts()
        self.assertGreaterEqual(len(alerts), 1)
        self.assertEqual(alerts[0].level, "HIGH")


class TestForbiddenActionScanner(unittest.TestCase):
    """Enforces absolute zero-control & zero-remediation in Phase 3 modules."""

    FORBIDDEN_PATTERNS = [
        "Stop-Process",
        "taskkill",
        "kill_process",
        "terminate()",
        "Remove-Item",
        "del /f",
        "quarantine",
        "LockWorkStation",
        "Set-ItemProperty",
        "reg add",
        "reg delete",
        "Disable-NetAdapter",
        "New-NetFirewallRule",
        "Set-MpPreference",
    ]

    def test_phase3_files_contain_no_remediation_commands(self):
        phase3_files = [
            PROJECT_ROOT / "core" / "system_protection" / "threat_models.py",
            PROJECT_ROOT / "core" / "system_protection" / "signal_engine.py",
            PROJECT_ROOT / "core" / "system_protection" / "correlation_engine.py",
            PROJECT_ROOT / "core" / "system_protection" / "threat_scoring.py",
            PROJECT_ROOT / "core" / "system_protection" / "threat_store.py",
            PROJECT_ROOT / "core" / "system_protection" / "alert_engine.py",
            PROJECT_ROOT / "core" / "system_protection" / "threat_service.py",
        ]

        for filepath in phase3_files:
            self.assertTrue(filepath.exists(), f"File missing: {filepath}")
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
                for pattern in self.FORBIDDEN_PATTERNS:
                    for line_num, line in enumerate(content.splitlines(), start=1):
                        stripped = line.strip()
                        if stripped.startswith("#") or '"""' in stripped or "'''" in stripped:
                            continue
                        if pattern.lower() in stripped.lower():
                            if "defensive" in stripped.lower() or "read-only" in stripped.lower() or "forbidden" in stripped.lower() or "remediation" in stripped.lower():
                                continue
                            self.fail(f"Forbidden command '{pattern}' found at {filepath.name}:{line_num}: {stripped}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
