"""
NEXUS Shield — Phase 2.2 Telemetry Performance & Status Profiler
Safely measures live Windows Defender and Firewall collection latency,
CPU usage, memory consumption, and data completeness.
"""

import os
import sys

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import time
import json
import psutil
from datetime import datetime, timezone

from core.system_protection.defender_monitor import DefenderMonitor
from core.system_protection.firewall_monitor import FirewallMonitor
from core.system_protection.service import SystemProtectionService


def profile_callable(name, fn, iterations=5):
    durations = []
    cpu_deltas = []
    process = psutil.Process(os.getpid())
    results = []

    print(f"\n--- Profiling {name} ({iterations} iterations) ---")
    for i in range(iterations):
        t0_cpu = process.cpu_times()
        t0 = time.perf_counter()
        res = fn()
        t1 = time.perf_counter()
        t1_cpu = process.cpu_times()

        dur_ms = (t1 - t0) * 1000.0
        cpu_user_ms = (t1_cpu.user - t0_cpu.user) * 1000.0
        cpu_sys_ms = (t1_cpu.system - t0_cpu.system) * 1000.0
        total_cpu_ms = cpu_user_ms + cpu_sys_ms

        durations.append(dur_ms)
        cpu_deltas.append(total_cpu_ms)
        results.append(res)
        print(f"  Iteration {i+1}: duration={dur_ms:.1f}ms, parent_cpu={total_cpu_ms:.1f}ms (user={cpu_user_ms:.1f}ms, sys={cpu_sys_ms:.1f}ms)")
        time.sleep(0.5)

    durations_sorted = sorted(durations)
    median_dur = durations_sorted[len(durations_sorted) // 2]
    min_dur = durations_sorted[0]
    max_dur = durations_sorted[-1]
    p95_idx = int(0.95 * len(durations_sorted))
    p95_dur = durations_sorted[min(p95_idx, len(durations_sorted) - 1)]

    avg_cpu = sum(cpu_deltas) / len(cpu_deltas)

    print(f"Summary for {name}:")
    print(f"  Min:    {min_dur:.1f} ms")
    print(f"  Median: {median_dur:.1f} ms")
    print(f"  P95:    {p95_dur:.1f} ms")
    print(f"  Max:    {max_dur:.1f} ms")
    print(f"  Avg Parent CPU: {avg_cpu:.1f} ms")

    return {
        "name": name,
        "iterations": iterations,
        "min_ms": round(min_dur, 2),
        "median_ms": round(median_dur, 2),
        "p95_ms": round(p95_dur, 2),
        "max_ms": round(max_dur, 2),
        "avg_parent_cpu_ms": round(avg_cpu, 2),
        "sample_result": results[-1]
    }


def main():
    print(f"Machine: Windows {sys.getwindowsversion().major}.{sys.getwindowsversion().minor}.{sys.getwindowsversion().build}")
    print(f"Python: {sys.version.split()[0]} ({'64-bit' if sys.maxsize > 2**32 else '32-bit'})")
    print(f"CPU count: {psutil.cpu_count(logical=True)} logical cores ({psutil.cpu_count(logical=False)} physical)")
    mem = psutil.virtual_memory()
    print(f"Memory: {mem.total / (1024**3):.1f} GB total, {mem.available / (1024**3):.1f} GB available")

    # 1. Profile DefenderMonitor alone
    def_mon = DefenderMonitor()
    def_stats = profile_callable("DefenderMonitor.collect()", lambda: def_mon.collect(), iterations=5)

    # 2. Profile FirewallMonitor alone
    fw_mon = FirewallMonitor()
    fw_stats = profile_callable("FirewallMonitor.collect()", lambda: fw_mon.collect(), iterations=5)

    # 3. Profile SystemProtectionService concurrent refresh
    svc = SystemProtectionService()
    svc_stats = profile_callable("SystemProtectionService.get_security_snapshot(force_refresh=True)", lambda: svc.get_security_snapshot(force_refresh=True), iterations=5)

    # 4. Profile Cached hit
    cached_stats = profile_callable("SystemProtectionService.get_security_snapshot(cached)", lambda: svc.get_security_snapshot(force_refresh=False), iterations=5)

    # Inspect sample results
    print("\n--- Live Defender Inspection ---")
    def_res = def_stats["sample_result"]
    print(f"Available: {def_res.available}")
    print(f"Status: {def_res.status}")
    print(f"Antivirus Enabled: {def_res.antivirus_enabled}")
    print(f"Real-Time Protection Enabled: {def_res.real_time_protection_enabled}")
    print(f"Antispyware Enabled: {def_res.antispyware_enabled}")
    print(f"Engine Version: {def_res.engine_version}")
    print(f"Signature Version: {def_res.signature_version}")
    print(f"Signature Updated At: {def_res.signature_updated_at}")
    print(f"Signature Age Hours: {def_res.signature_age_hours}")
    print(f"Last Quick Scan: {def_res.last_quick_scan_at}")
    print(f"Last Full Scan: {def_res.last_full_scan_at}")
    print(f"Error: {def_res.error}")

    print("\n--- Live Firewall Inspection ---")
    fw_res = fw_stats["sample_result"]
    print(f"Available: {fw_res.available}")
    print(f"Status: {fw_res.status}")
    print(f"Domain Enabled: {fw_res.domain_enabled}")
    print(f"Private Enabled: {fw_res.private_enabled}")
    print(f"Public Enabled: {fw_res.public_enabled}")
    print(f"Profiles count: {len(fw_res.profiles)}")
    for p in fw_res.profiles:
        print(f"  Profile: {p.profile}, Enabled={p.enabled}, Inbound={p.default_inbound_action}, Outbound={p.default_outbound_action}")
    print(f"Error: {fw_res.error}")

    print("\n--- Live Snapshot Inspection ---")
    snap_res = svc_stats["sample_result"]
    print(f"Overall Status: {snap_res.status}")
    print(f"Shield State: {snap_res.shield_state}")
    print(f"Shield Score: {snap_res.shield_score}")
    print(f"Timings: {snap_res.timings_ms}")

    # Output JSON summary for performance report
    perf_data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "defender": {
            "min_ms": def_stats["min_ms"],
            "median_ms": def_stats["median_ms"],
            "p95_ms": def_stats["p95_ms"],
            "max_ms": def_stats["max_ms"],
            "avg_parent_cpu_ms": def_stats["avg_parent_cpu_ms"],
        },
        "firewall": {
            "min_ms": fw_stats["min_ms"],
            "median_ms": fw_stats["median_ms"],
            "p95_ms": fw_stats["p95_ms"],
            "max_ms": fw_stats["max_ms"],
            "avg_parent_cpu_ms": fw_stats["avg_parent_cpu_ms"],
        },
        "concurrent_snapshot": {
            "min_ms": svc_stats["min_ms"],
            "median_ms": svc_stats["median_ms"],
            "p95_ms": svc_stats["p95_ms"],
            "max_ms": svc_stats["max_ms"],
            "avg_parent_cpu_ms": svc_stats["avg_parent_cpu_ms"],
        },
        "cached_hit": {
            "min_ms": cached_stats["min_ms"],
            "median_ms": cached_stats["median_ms"],
            "p95_ms": cached_stats["p95_ms"],
            "max_ms": cached_stats["max_ms"],
            "avg_parent_cpu_ms": cached_stats["avg_parent_cpu_ms"],
        }
    }
    with open("scripts/telemetry_baseline_results.json", "w") as f:
        json.dump(perf_data, f, indent=2)
    print("\nSaved baseline results to scripts/telemetry_baseline_results.json")


if __name__ == "__main__":
    main()
