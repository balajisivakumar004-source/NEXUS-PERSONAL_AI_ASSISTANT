"""
scripts/dependency_security_audit.py
Automated Dependency Security & Supply Chain Vulnerability Auditor for NEXUS.
Queries the official OSV.dev (Open Source Vulnerabilities / PyPA) database
for known CVEs, GHSA advisories, severity classifications, and remediation steps.
"""

import sys
import os
import json
import urllib.request
import urllib.error
import re

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def get_installed_packages():
    """Retrieve installed packages and versions via pip or importlib."""
    try:
        from importlib.metadata import distributions
        packages = {}
        for dist in distributions():
            name = dist.metadata["Name"].lower()
            packages[name] = dist.version
        return packages
    except Exception as e:
        print(f"[WARN] Error reading importlib distributions: {e}")
        return {}


def query_osv_vulnerabilities(package_name, version):
    """Query OSV.dev API for known vulnerabilities for a specific PyPI package version."""
    url = "https://api.osv.dev/v1/query"
    payload = json.dumps({
        "package": {
            "name": package_name,
            "ecosystem": "PyPI"
        },
        "version": version
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "NEXUS-Security-Auditor/1.7"}
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            vulns = data.get("vulns", [])
            return vulns
    except urllib.error.URLError as e:
        return {"error": f"Network error querying OSV: {e}"}
    except Exception as e:
        return {"error": f"Exception querying OSV: {e}"}


def audit_dependencies():
    print("=" * 68)
    print(" NEXUS DEPENDENCY SECURITY AUDIT (OSV.dev / PyPA Database)")
    print("=" * 68)

    req_file = os.path.join(PROJECT_ROOT, "requirements.txt")
    if not os.path.exists(req_file):
        print(f"[ERROR] requirements.txt not found at {req_file}")
        return

    with open(req_file, 'r', encoding='utf-8') as f:
        req_lines = [line.strip() for line in f if line.strip() and not line.startswith('#')]

    installed = get_installed_packages()
    print(f"Total installed packages detected in environment: {len(installed)}")

    audit_results = []
    vulnerable_count = 0
    clean_count = 0
    network_errors = 0

    target_packages = [
        "flask", "flask-cors", "requests", "psutil", "python-dotenv",
        "google-genai", "pydantic", "urllib3", "schedule", "pypdf",
        "python-docx", "openpyxl", "xlrd", "pillow", "psycopg", "psycopg-binary",
        "werkzeug", "jinja2", "cryptography"
    ]

    for pkg in target_packages:
        version = installed.get(pkg)
        if not version:
            print(f"[-] {pkg:20} NOT INSTALLED")
            audit_results.append({
                "package": pkg,
                "version": "Not Installed",
                "status": "NOT_INSTALLED",
                "advisories": []
            })
            continue

        print(f"[*] Auditing {pkg:18} (v{version})...", end=" ", flush=True)
        res = query_osv_vulnerabilities(pkg, version)

        if isinstance(res, dict) and "error" in res:
            print(f"[ERROR: {res['error']}]")
            network_errors += 1
            audit_results.append({
                "package": pkg,
                "version": version,
                "status": "AUDIT_INCOMPLETE",
                "reason": res["error"],
                "advisories": []
            })
        elif len(res) == 0:
            print("[CLEAN - 0 Advisories]")
            clean_count += 1
            audit_results.append({
                "package": pkg,
                "version": version,
                "status": "PASS",
                "advisories": []
            })
        else:
            print(f"[VULNERABILITIES DETECTED: {len(res)}]")
            vulnerable_count += 1
            advisories = []
            for v in res:
                advisories.append({
                    "id": v.get("id"),
                    "summary": v.get("summary", "No summary provided"),
                    "details": v.get("details", "")[:120] + "..." if v.get("details") else "",
                    "severity": v.get("database_specific", {}).get("severity", "UNKNOWN")
                })
            audit_results.append({
                "package": pkg,
                "version": version,
                "status": "VULNERABLE",
                "advisories": advisories
            })

    print("\n" + "=" * 68)
    print(f" AUDIT SUMMARY: {clean_count} Clean | {vulnerable_count} Vulnerable | {network_errors} Incomplete")
    print("=" * 68)

    # Save results json
    out_file = os.path.join(PROJECT_ROOT, "audit_reports", "phase_1", "subphase_1_7", "audit_raw.json")
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(audit_results, f, indent=2)
    print(f"Audit output written to: {out_file}")
    return audit_results


if __name__ == "__main__":
    audit_dependencies()
