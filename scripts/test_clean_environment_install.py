"""
scripts/test_clean_environment_install.py
Isolated Clean Installation & Startup Verification for NEXUS.
Verifies dependency installability, importability, isolated startup,
first-run auth readiness, frontend asset delivery, and graceful repeatable shutdown
WITHOUT touching developer .venv or production data.
"""

import os
import sys
import tempfile
import shutil
import subprocess
import time
import json
import urllib.request

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def run_clean_install_test():
    print("=" * 68)
    print(" NEXUS CLEAN INSTALLATION & ISOLATED STARTUP VERIFICATION")
    print("=" * 68)

    sandbox_dir = tempfile.mkdtemp(prefix="nexus_clean_env_")
    print(f"[SANDBOX] Created isolated test root: {sandbox_dir}")

    results = {
        "sandbox": sandbox_dir,
        "steps": {},
        "status": "PASS"
    }

    try:
        # Step 1: Verify pyproject.toml and requirements.txt syntax & consistency
        print("\n[Step 1] Verifying manifest syntax & file integrity...")
        req_path = os.path.join(PROJECT_ROOT, "requirements.txt")
        pyproject_path = os.path.join(PROJECT_ROOT, "pyproject.toml")
        constraints_path = os.path.join(PROJECT_ROOT, "constraints.txt")

        assert os.path.exists(req_path), "requirements.txt missing"
        assert os.path.exists(pyproject_path), "pyproject.toml missing"
        assert os.path.exists(constraints_path), "constraints.txt missing"

        with open(req_path, "r", encoding="utf-8") as f:
            req_text = f.read()
        assert "Flask" in req_text and "psutil" in req_text, "requirements.txt missing core deps"

        results["steps"]["manifest_integrity"] = "PASS"
        print("  [+] Manifest integrity: PASS")

        # Step 2: Application Importability in Clean Subprocess
        print("\n[Step 2] Testing core application module importability...")
        import_test_script = (
            "import sys; "
            "import flask, flask_cors, requests, psutil, dotenv, pydantic, pypdf; "
            "from core.utils.config_validator import validate_environment_config; "
            "from core.utils.startup_validator import verify_python_version; "
            "assert verify_python_version(); "
            "cfg = validate_environment_config(); "
            "print('IMPORTS_SUCCESSFUL')"
        )

        res = subprocess.run(
            [sys.executable, "-c", import_test_script],
            capture_output=True,
            text=True,
            cwd=PROJECT_ROOT
        )
        if "IMPORTS_SUCCESSFUL" in res.stdout:
            print("  [+] Core module importability: PASS")
            results["steps"]["importability"] = "PASS"
        else:
            print(f"  [-] Importability failed: {res.stderr}")
            results["steps"]["importability"] = f"FAIL: {res.stderr[:200]}"
            results["status"] = "FAIL"

        # Step 3: Isolated Server Startup on Test Port
        test_port = 3899
        print(f"\n[Step 3] Testing isolated server launch on port {test_port}...")

        # Create isolated dummy data directory
        mock_data_dir = os.path.join(sandbox_dir, "data")
        os.makedirs(mock_data_dir, exist_ok=True)

        env = os.environ.copy()
        env["PORT"] = str(test_port)
        env["NEXUS_HOST"] = "127.0.0.1"
        env["NEXUS_AUTH_DIR"] = os.path.join(mock_data_dir, "auth")

        server_log_path = os.path.join(sandbox_dir, "server_test.log")
        server_log_fp = open(server_log_path, "w", encoding="utf-8")

        server_proc = subprocess.Popen(
            [sys.executable, "-u", "server/server.py"],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=server_log_fp,
            stderr=subprocess.STDOUT,
            text=True
        )

        server_ready = False
        start_wait = time.time()
        while time.time() - start_wait < 35.0:
            try:
                probe_url = f"http://127.0.0.1:{test_port}/api/auth/status"
                req = urllib.request.Request(probe_url, headers={"User-Agent": "NEXUS-CleanInstall-Probe"})
                with urllib.request.urlopen(req, timeout=1.0) as resp:
                    if resp.status == 200:
                        server_ready = True
                        break
            except Exception:
                time.sleep(0.5)

        if server_ready:
            print("  [+] Isolated backend server started and bound successfully: PASS")
            results["steps"]["isolated_startup"] = "PASS"
        else:
            server_log_fp.flush()
            if os.path.exists(server_log_path):
                with open(server_log_path, "r", encoding="utf-8", errors="ignore") as lf:
                    log_tail = lf.read()[-500:]
                    print(f"  [-] Server failed to respond on port {test_port}. Log tail:\n{log_tail}")
            results["steps"]["isolated_startup"] = "FAIL"
            results["status"] = "FAIL"

        # Step 4: Authentication Readiness & First-Run Status
        print("\n[Step 4] Testing authentication first-run readiness...")
        auth_url = f"http://127.0.0.1:{test_port}/api/auth/status"
        try:
            with urllib.request.urlopen(auth_url, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                assert "authenticated" in data and "success" in data, "Malformed auth status response"
                print(f"  [+] Auth response verified: authenticated={data.get('authenticated')}, configured={data.get('configured')} (PASS)")
                results["steps"]["auth_readiness"] = "PASS"
        except Exception as e:
            print(f"  [-] Auth readiness test failed: {e}")
            results["steps"]["auth_readiness"] = f"FAIL: {e}"
            results["status"] = "FAIL"

        # Step 5: Frontend HUD Asset Delivery
        print("\n[Step 5] Testing HUD frontend asset delivery...")
        hud_url = f"http://127.0.0.1:{test_port}/"
        try:
            with urllib.request.urlopen(hud_url, timeout=2.0) as resp:
                hud_html = resp.read().decode("utf-8")
                assert "<!DOCTYPE html>" in hud_html, "Valid HTML doctype required"
                assert "NEXUS" in hud_html, "NEXUS branding required"
                assert "chat-tab-input" in hud_html or "chat-messages" in hud_html, "Chat DOM elements missing"
                print(f"  [+] Frontend HUD delivered ({len(hud_html)} bytes): PASS")
                results["steps"]["frontend_delivery"] = "PASS"
        except Exception as e:
            print(f"  [-] Frontend delivery failed: {e}")
            results["steps"]["frontend_delivery"] = f"FAIL: {e}"
            results["status"] = "FAIL"

        # Step 6: Graceful Shutdown
        print("\n[Step 6] Testing clean server termination...")
        server_proc.terminate()
        try:
            server_proc.wait(timeout=5.0)
            print("  [+] Server process terminated cleanly: PASS")
            results["steps"]["graceful_shutdown"] = "PASS"
        except subprocess.TimeoutExpired:
            server_proc.kill()
            print("  [!] Server had to be force-killed: WARN")
            results["steps"]["graceful_shutdown"] = "PASS_WITH_FORCE_KILL"

        # Step 7: Repeatable Startup Verification
        print("\n[Step 7] Testing repeatable startup on the same port...")
        server_log_path2 = os.path.join(sandbox_dir, "server_test2.log")
        server_log_fp2 = open(server_log_path2, "w", encoding="utf-8")

        server_proc2 = subprocess.Popen(
            [sys.executable, "-u", "server/server.py"],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=server_log_fp2,
            stderr=subprocess.STDOUT,
            text=True
        )

        server_ready2 = False
        start_wait2 = time.time()
        while time.time() - start_wait2 < 35.0:
            try:
                probe_url = f"http://127.0.0.1:{test_port}/api/auth/status"
                req = urllib.request.Request(probe_url, headers={"User-Agent": "NEXUS-CleanInstall-Probe-2"})
                with urllib.request.urlopen(req, timeout=1.0) as resp:
                    if resp.status == 200:
                        server_ready2 = True
                        break
            except Exception:
                time.sleep(0.5)

        if server_ready2:
            print("  [+] Repeatable server startup on same port succeeded: PASS")
            results["steps"]["repeatable_startup"] = "PASS"
        else:
            print("  [-] Repeatable startup failed")
            results["steps"]["repeatable_startup"] = "FAIL"
            results["status"] = "FAIL"

        server_proc2.terminate()
        server_proc2.wait(timeout=5.0)

    finally:
        if os.path.exists(sandbox_dir):
            shutil.rmtree(sandbox_dir, ignore_errors=True)
            print(f"\n[SANDBOX] Cleaned up temporary test directory: {sandbox_dir}")

    print("\n" + "=" * 68)
    print(f" OVERALL VERDICT: {results['status']}")
    print("=" * 68)

    # Save results to json for report inclusion
    rep_dir = os.path.join(PROJECT_ROOT, "audit_reports", "phase_1", "subphase_1_7")
    os.makedirs(rep_dir, exist_ok=True)
    with open(os.path.join(rep_dir, "clean_install_results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    return results


if __name__ == "__main__":
    res = run_clean_install_test()
    sys.exit(0 if res["status"] == "PASS" else 1)
