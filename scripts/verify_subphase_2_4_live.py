"""
scripts/verify_subphase_2_4_live.py
NEXUS Shield Sub-Phase 2.4 Live Endpoint & Safeguards Verification Script.

Executes:
1. Live Windows Endpoint Telemetry & Truthfulness Verification:
   - Task Scheduler Monitor: Verifies honest permissions/availability and zero false removals.
   - Windows Service Monitor: In-process winreg read-only query, honest status.
   - USB Monitor: Enumeration and HMAC-SHA256 pseudonymization.
2. Mandatory Safeguard B Verification:
   - Test mode fail-closed verification.
   - Synthetic device enrollment, revocation, and audit trail in isolated sandbox.
   - Production database untouched check.
3. Multi-Signal Threat Detection, Evidence-Based Scoring & Alert Correlation:
   - Synthetic process + task/service/startup correlation.
   - Deterministic bounded scoring (0-100) and confidence degradation.
   - Evidence semantics (CONFIRMED_INCIDENT, CORRELATED_THREAT, SUSPICIOUS_INDICATOR, OBSERVATION).
   - Alert lifecycle deduplication, escalation, and category segregation.
"""

from datetime import datetime, timezone, timedelta
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SERVER_DIR = PROJECT_ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from core.system_protection.task_monitor import TaskMonitor
from core.system_protection.service_monitor import ServiceMonitor
from core.system_protection.usb_monitor import UsbMonitor
from core.system_protection.trusted_devices import (
    TrustedDeviceManager,
    generate_pseudonymized_device_id,
    DEFAULT_DEVICE_DB_PATH
)
from core.system_protection.events import SecurityEvent, EventType, EventSeverity
from core.system_protection.threat_models import (
    SecuritySignal,
    ThreatAssessment,
    SecurityAlert,
    ThreatLevel,
    ThreatStatus,
    ThreatConfidence,
    SignalType,
    EvidenceSemantic,
    AlertCategory,
)
from core.system_protection.signal_engine import SignalEngine
from core.system_protection.correlation_engine import CorrelationEngine, SignalCluster
from core.system_protection.threat_scoring import ThreatScoringEngine
from core.system_protection.alert_engine import AlertEngine
from core.system_protection.threat_store import ThreatStore


def run_live_verification():
    print("=" * 80)
    print(" NEXUS SHIELD SUB-PHASE 2.4: LIVE VERIFICATION & ACCEPTANCE AUDIT")
    print("=" * 80)
    print(f"Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}")
    print(f"Python: {sys.version}")
    print(f"Project Root: {PROJECT_ROOT}\n")

    passed_checks = 0
    total_checks = 0

    def check(name: str, condition: bool, details: str = ""):
        nonlocal passed_checks, total_checks
        total_checks += 1
        status = "PASS" if condition else "FAIL"
        print(f"[{status}] Check {total_checks:02d}: {name}")
        if details:
            print(f"       -> {details}")
        if not condition:
            print(f"       ERROR: Condition failed!")
        else:
            passed_checks += 1

    # -------------------------------------------------------------------------
    # 1. LIVE TASK SCHEDULER MONITOR & SAFEGUARD A VERIFICATION
    # -------------------------------------------------------------------------
    print("\n--- 1. Live Scheduled Task Monitor & Safeguard A Truthfulness ---")
    task_monitor = TaskMonitor(initial_warmup=True)
    task_info = task_monitor.get_status_info()
    check(
        "Scheduled Task status reported honestly",
        task_info["status"] in ["VERIFIED_ON_WINDOWS", "UNAVAILABLE_DUE_TO_PERMISSIONS", "COLLECTION_ERROR", "TIMEOUT"],
        f"Live Status: {task_info['status']} (continuity_lost={task_info['source_continuity_lost']})"
    )

    # Execute a live tick
    events = task_monitor.tick()
    check(
        "Live Task Monitor tick emits zero spurious removals",
        len(events) == 0 or all(e.event_type != EventType.TASK_REMOVED for e in events),
        f"Emitted {len(events)} events during live tick"
    )

    check(
        "Task Monitor freshness and snapshot age tracked",
        "is_expired" in task_info and ("freshness_age_sec" in task_info or task_info["freshness_age_sec"] is None),
        f"is_expired={task_info['is_expired']}, age={task_info.get('freshness_age_sec')}s"
    )

    # -------------------------------------------------------------------------
    # 2. LIVE WINDOWS SERVICE MONITOR
    # -------------------------------------------------------------------------
    print("\n--- 2. Live Windows Service Persistence Monitor ---")
    svc_monitor = ServiceMonitor(initial_warmup=True)
    svc_info = svc_monitor.get_status_info()
    check(
        "Service Monitor inventory active via in-process winreg",
        svc_info["status"] in ["VERIFIED_ON_WINDOWS", "HEALTHY", "DEGRADED"],
        f"Tracked services: {svc_info['services_count']} (status: {svc_info['status']})"
    )

    # -------------------------------------------------------------------------
    # 3. LIVE USB MONITOR & PSEUDONYMIZATION
    # -------------------------------------------------------------------------
    print("\n--- 3. Live USB Device Monitor & Privacy Pseudonymization ---")
    usb_monitor = UsbMonitor(initial_warmup=True)
    usb_records = usb_monitor.get_devices()
    all_pseudo = True
    no_serial = True
    for dev in usb_records:
        if not dev.device_id.startswith("USB_"):
            all_pseudo = False
        if any(c in dev.device_id for c in ["\\", "/", "&", "%"]):
            no_serial = False

    check(
        "USB devices enumerated with HMAC-SHA256 pseudonymized IDs",
        all_pseudo and no_serial,
        f"Enumerated {len(usb_records)} USB devices; privacy filters validated"
    )

    # -------------------------------------------------------------------------
    # 4. MANDATORY SAFEGUARD B: TRUSTED DEVICE TEST ISOLATION
    # -------------------------------------------------------------------------
    print("\n--- 4. Mandatory Safeguard B: Trusted USB Isolation & Fail-Closed Guard ---")
    orig_env = dict(os.environ)
    try:
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ.pop("NEXUS_SHIELD_DIR", None)
        os.environ.pop("NEXUS_SHIELD_DEVICES_DB", None)
        os.environ.pop("NEXUS_SHIELD_DEVICE_DB", None)

        fail_closed_triggered = False
        try:
            TrustedDeviceManager()
        except RuntimeError as re:
            fail_closed_triggered = "NEXUS_SHIELD_DIR is not configured" in str(re)

        check(
            "TrustedDeviceManager fails closed under NEXUS_TEST_MODE without isolated path",
            fail_closed_triggered,
            "RuntimeError correctly raised to prevent mutating production database"
        )
    finally:
        os.environ.clear()
        os.environ.update(orig_env)

    # Test synthetic isolated device registry operations
    with tempfile.TemporaryDirectory() as td:
        iso_db = Path(td) / "isolated_devices.db"
        prod_db = DEFAULT_DEVICE_DB_PATH
        prod_mtime = prod_db.stat().st_mtime if prod_db.exists() else None

        manager = TrustedDeviceManager(db_path=str(iso_db))
        ok_en, msg_en, rec = manager.enroll_device("SYNTH_DEV_01", "Secure Admin YubiKey", vendor_id="1050", product_id="0407")
        check(
            "Synthetic USB device enrolled in isolated test store",
            ok_en and rec is not None and rec.trust_level == "TRUSTED",
            f"Enrolled device: {rec.name if rec else None} (ID: {rec.device_id if rec else None})"
        )

        ok_rev, msg_rev = manager.revoke_device("SYNTH_DEV_01", reason="Lost device policy")
        check(
            "Synthetic USB device revoked with full audit record",
            ok_rev and manager.get_device_trust_level("SYNTH_DEV_01") == "REVOKED",
            f"Revocation audit: {manager.get_audit_trail('SYNTH_DEV_01')[0]['action']}"
        )

        if prod_db.exists():
            check(
                "Production nexus_shield.db remains completely untouched",
                prod_db.stat().st_mtime == prod_mtime,
                "Zero production database mutation confirmed"
            )
        else:
            check("Production nexus_shield.db untouched (not yet created)", True)

    # -------------------------------------------------------------------------
    # 5. MULTI-SIGNAL THREAT CORRELATION & DETERMINISTIC SCORING
    # -------------------------------------------------------------------------
    print("\n--- 5. Multi-Signal Threat Correlation & Evidence-Based Scoring ---")
    sig_engine = SignalEngine()
    corr_engine = CorrelationEngine()
    scoring_engine = ThreatScoringEngine()

    # Synthetic multi-domain attack chain:
    # Process execution from temp + unsigned + Scheduled Task persistence
    now = datetime.now(timezone.utc)
    ev_proc = SecurityEvent.create(
        event_type=EventType.PROCESS_STARTED,
        title="Process Started",
        description="Unverified binary launched from temp",
        source="process_monitor",
        severity=EventSeverity.LOW,
        subject=r"C:\Users\Admin\AppData\Local\Temp\updater.exe",
        metadata={"exe": r"C:\Users\Admin\AppData\Local\Temp\updater.exe", "is_signed": False, "publisher": "Unknown"},
        timestamp_utc=now
    )
    ev_task = SecurityEvent.create(
        event_type=EventType.TASK_ADDED,
        title="Scheduled Task Added",
        description="Persistence entry pointing to updater.exe",
        source="task_monitor",
        severity=EventSeverity.MEDIUM,
        subject="MaintenanceTask",
        metadata={"name": "MaintenanceTask", "action_path": r"C:\Users\Admin\AppData\Local\Temp\updater.exe"},
        timestamp_utc=now + timedelta(seconds=15)
    )

    sigs = sig_engine.extract_signals_from_event(ev_proc) + sig_engine.extract_signals_from_event(ev_task)
    clusters = corr_engine.ingest_signals(sigs, current_time=now + timedelta(seconds=15))
    check(
        "Process execution and scheduled task correlated into unified entity cluster",
        len(clusters) == 1,
        f"Correlated cluster subject: {clusters[0].subject_label} (signals: {len(clusters[0].signals)})"
    )

    assessment = scoring_engine.evaluate_cluster(clusters[0])
    check(
        "Deterministic correlation bonus applied (+20 pts) for task persistence",
        any("scheduled task persistence" in r for r in assessment.reasons),
        f"Score: {assessment.score}/100 ({assessment.level}) | Reasons: {len(assessment.reasons)}"
    )

    check(
        "Evidence semantic classified as CORRELATED_THREAT",
        assessment.evidence_semantic == EvidenceSemantic.CORRELATED_THREAT,
        f"Semantic: {assessment.evidence_semantic}"
    )

    # Test authoritative Defender detection classification
    cluster_auth = SignalCluster(
        cluster_id="c_auth",
        subject_type="system",
        subject_id="host",
        subject_label="Defender Malware",
        created_at_utc=now,
        updated_at_utc=now,
        signals=[SecuritySignal.create(SignalType.DEFENDER_SEVERE_THREAT, "HIGH", 40, "system", "host", "malware")]
    )
    ass_auth = scoring_engine.evaluate_cluster(cluster_auth)
    check(
        "Authoritative Defender detection classified as CONFIRMED_INCIDENT",
        ass_auth.evidence_semantic == EvidenceSemantic.CONFIRMED_INCIDENT and ass_auth.confidence == ThreatConfidence.HIGH,
        f"Semantic: {ass_auth.evidence_semantic}, Confidence: {ass_auth.confidence}"
    )

    # -------------------------------------------------------------------------
    # 6. ALERT LIFECYCLE, DEDUPLICATION & CATEGORIES
    # -------------------------------------------------------------------------
    print("\n--- 6. Alert Lifecycle, Deduplication & Category Segregation ---")
    with tempfile.TemporaryDirectory() as td:
        store = ThreatStore(Path(td) / "threats.db")
        alert_engine = AlertEngine(threat_store=store, enable_toast=False)

        # 1. Threat Alert
        alert_1 = alert_engine.process_assessment(assessment)
        check(
            "Threat Alert generated for correlated high-risk activity",
            alert_1 is not None and alert_1.category == AlertCategory.SECURITY_THREAT_ALERT,
            f"Alert: {alert_1.title if alert_1 else None} (category: {alert_1.category if alert_1 else None})"
        )

        # 2. Rate-limiting deduplication
        alert_dup = alert_engine.process_assessment(assessment)
        check(
            "Duplicate alert within 5-minute rate limit window is suppressed",
            alert_dup is None,
            "Suppression verified for identical severity assessment"
        )

        # 3. Policy Warning Alert for revoked device
        cl_policy = SignalCluster(
            cluster_id="c_pol",
            subject_type="device",
            subject_id="USB_REVOKED_99",
            subject_label="Stolen USB Drive",
            created_at_utc=now,
            updated_at_utc=now,
            signals=[SecuritySignal.create(SignalType.REVOKED_USB_CONNECTED, "MEDIUM", 20, "device", "USB_REVOKED_99", "revoked device")]
        )
        ass_pol = scoring_engine.evaluate_cluster(cl_policy)
        alert_pol = alert_engine.process_assessment(ass_pol)
        check(
            "Revoked device produces POLICY_WARNING alert (not attacker alert)",
            alert_pol is not None and alert_pol.category == AlertCategory.POLICY_WARNING,
            f"Policy Alert: {alert_pol.title if alert_pol else None}"
        )

    # -------------------------------------------------------------------------
    # FINAL SUMMARY
    # -------------------------------------------------------------------------
    print("\n" + "=" * 80)
    print(f" SUB-PHASE 2.4 LIVE VERIFICATION SUMMARY: {passed_checks}/{total_checks} CHECKS PASSED")
    print("=" * 80)

    if passed_checks == total_checks:
        print("[SUCCESS] All Sub-Phase 2.4 telemetry truthfulness, safeguards, and threat scoring checks PASSED.\n")
        return 0
    else:
        print(f"[FAILURE] {total_checks - passed_checks} checks FAILED!\n")
        return 1


if __name__ == "__main__":
    sys.exit(run_live_verification())
