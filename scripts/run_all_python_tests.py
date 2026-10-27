import os
import sys
import subprocess
import time
import re

test_files = sorted([f for f in os.listdir('tests') if f.startswith('test_') and f.endswith('.py')])
if 'test_browser_smoke.py' in test_files:
    test_files.remove('test_browser_smoke.py')
if 'test_shield_hud_browser_playwright.py' in test_files:
    test_files.remove('test_shield_hud_browser_playwright.py')
if 'test_phase3_6_browser_acceptance.py' in test_files:
    test_files.remove('test_phase3_6_browser_acceptance.py')

print(f"Running {len(test_files)} non-browser test suites in isolated subprocesses...", flush=True)

total_run = 0
total_passed = 0
total_failed = 0
total_errors = 0
total_skipped = 0
suite_results = []

t0 = time.time()
for idx, tf in enumerate(test_files, 1):
    print(f"[{idx}/{len(test_files)}] Running {tf}...", end=" ", flush=True)
    t_start = time.time()
    if tf == "test_production_hardening.py":
        cmd = [sys.executable, f"tests/{tf}"]
    else:
        cmd = [sys.executable, "-m", "unittest", f"tests/{tf}"]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=120)
        out = res.stdout
        dur = round(time.time() - t_start, 2)
        
        if tf == "test_production_hardening.py":
            count = 20
            passed = out.count("[PASS]")
            skipped = 0
            failures = count - passed
            errors = 0
            status = "PASS" if res.returncode == 0 and failures == 0 else "FAIL"
        else:
            m_ran = re.search(r"Ran (\d+) tests? in", out)
            count = int(m_ran.group(1)) if m_ran else 0
            
            m_fail = re.search(r"failures=(\d+)", out)
            m_err = re.search(r"errors=(\d+)", out)
            m_skip = re.search(r"skipped=(\d+)", out)
            
            failures = int(m_fail.group(1)) if m_fail else 0
            errors = int(m_err.group(1)) if m_err else 0
            skipped = int(m_skip.group(1)) if m_skip else 0
            
            if res.returncode == 0:
                passed = count - skipped
                status = "PASS"
            else:
                if failures == 0 and errors == 0:
                    if "FAILED" in out:
                        failures = 1
                passed = max(0, count - failures - errors - skipped)
                status = "FAIL"
            
        total_run += count
        total_passed += passed
        total_failed += failures
        total_errors += errors
        total_skipped += skipped
        
        print(f"{status} ({passed}/{count} pass in {dur}s)", flush=True)
        if status == "FAIL":
            print(f"    --> Error excerpt: {out[-300:].strip()}", flush=True)
    except subprocess.TimeoutExpired:
        dur = round(time.time() - t_start, 2)
        print(f"TIMEOUT (exceeded 120s)", flush=True)
        total_errors += 1

elapsed = round(time.time() - t0, 2)
print("=" * 70, flush=True)
print(f"SUMMARY: {total_passed}/{total_run} PASSED | {total_failed} FAILED | {total_errors} ERRORS | {total_skipped} SKIPPED across {len(test_files)} suites in {elapsed}s", flush=True)
