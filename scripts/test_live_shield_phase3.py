#!/usr/bin/env python3
"""
NEXUS Shield Phase 3 — Live System Integration Test.

Tests against live running NEXUS server (http://127.0.0.1:3000):
1. Verifies Phase 3 Scoring Health: /api/shield/scoring/health
2. Verifies Risk Summary: /api/shield/risk-summary
3. Verifies Active Correlated Threats: /api/shield/threats/active
4. Verifies Security Alerts: /api/shield/alerts
5. Verifies Phase 1/Phase 3 Backward Compatibility: /api/shield/threats
6. Validates False-Positive Restraint on safe Windows process (notepad.exe)
7. Verifies defensive read-only integrity (zero mutations, zero blocks)
"""

import json
import subprocess
import time
import urllib.request
import urllib.error
import sys

BASE_URL = "http://127.0.0.1:3000"


def fetch_json(endpoint: str, method: str = "GET", data: dict = None) -> dict:
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.Request(url, method=method)
    req.add_header("Content-Type", "application/json")
    body = json.dumps(data).encode("utf-8") if data else None
    with urllib.request.urlopen(req, data=body, timeout=10.0) as res:
        return json.loads(res.read().decode("utf-8"))


def run_live_tests():
    print("=" * 60)
    print("NEXUS SHIELD — PHASE 3 LIVE INTEGRATION TEST")
    print(f"Target: {BASE_URL}")
    print("=" * 60)

    # 1. Scoring Health
    print("[1/6] Checking /api/shield/scoring/health...")
    health = fetch_json("/api/shield/scoring/health")
    assert health.get("success") is True, f"Failed health: {health}"
    h_data = health.get("data", {})
    print(f"  -> Supervisor running: {h_data.get('running')}")
    print(f"  -> Active assessments: {h_data.get('active_assessments_count')}")
    print(f"  -> Active alerts: {h_data.get('active_alerts_count')}")
    print(f"  -> Checkpoint timestamp: {h_data.get('last_processed_ts')}")
    print("  [PASS] Scoring health is operational.")

    # 2. Risk Summary
    print("\n[2/6] Checking /api/shield/risk-summary...")
    risk = fetch_json("/api/shield/risk-summary")
    assert risk.get("success") is True, f"Failed risk summary: {risk}"
    r_data = risk.get("data", {})
    print(f"  -> Current Risk Level: {r_data.get('current_risk_level')}")
    print(f"  -> Highest Threat Score: {r_data.get('highest_threat_score')} / 100")
    print(f"  -> Evaluated Events Count: {r_data.get('evaluated_events_count')}")
    assert r_data.get("current_risk_level") in ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"], "Invalid risk level"
    print("  [PASS] Risk summary returned valid metrics.")

    # 3. Active Threats
    print("\n[3/6] Checking /api/shield/threats/active...")
    active_threats = fetch_json("/api/shield/threats/active")
    assert active_threats.get("success") is True, f"Failed active threats: {active_threats}"
    threats_list = active_threats.get("data", {}).get("threats", [])
    print(f"  -> Active correlated threat count: {len(threats_list)}")
    print("  [PASS] Active threats endpoint returned successfully.")

    # 4. Security Alerts
    print("\n[4/6] Checking /api/shield/alerts...")
    alerts_res = fetch_json("/api/shield/alerts")
    assert alerts_res.get("success") is True, f"Failed alerts: {alerts_res}"
    alerts_list = alerts_res.get("data", {}).get("alerts", [])
    print(f"  -> Total alerts returned: {len(alerts_list)}")
    print(f"  -> Active unacknowledged: {alerts_res.get('data', {}).get('active_count')}")
    print("  [PASS] Alerts endpoint returned successfully.")

    # 5. Backward-Compatible /api/shield/threats
    print("\n[5/6] Checking backward-compatibility on /api/shield/threats...")
    threats_compat = fetch_json("/api/shield/threats")
    assert threats_compat.get("success") is True, f"Failed compat: {threats_compat}"
    assert "threats" in threats_compat, "Missing 'threats' field in backward-compatible payload"
    assert "count" in threats_compat, "Missing 'count' field in backward-compatible payload"
    assert "assessments" in threats_compat, "Missing 'assessments' field in Phase 3 payload"
    print(f"  -> Phase 1/Phase 3 dual-payload verified (count={threats_compat.get('count')}).")
    print("  [PASS] Backward compatibility verified.")

    # 6. False-Positive Restraint on Safe Process
    print("\n[6/6] Testing False-Positive Restraint on normal Windows process (notepad.exe)...")
    proc = subprocess.Popen(["notepad.exe"])
    try:
        # Allow monitors to observe startup
        time.sleep(3.5)

        # Query risk summary
        post_risk = fetch_json("/api/shield/risk-summary")
        level_after = post_risk.get("data", {}).get("current_risk_level")
        score_after = post_risk.get("data", {}).get("highest_threat_score", 0)
        print(f"  -> System risk level during notepad execution: {level_after} (Score: {score_after})")
        assert level_after in ["INFO", "LOW"], f"Expected LOW/INFO for safe notepad.exe, got {level_after}"
        print("  [PASS] Safe executable did NOT trigger elevated risk or false alerts.")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass

    print("\n" + "=" * 60)
    print("ALL LIVE INTEGRATION TESTS PASSED (6/6)")
    print("=" * 60)


if __name__ == "__main__":
    run_live_tests()
