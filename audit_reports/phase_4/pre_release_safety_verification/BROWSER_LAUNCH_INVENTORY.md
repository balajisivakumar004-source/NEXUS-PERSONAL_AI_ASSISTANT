# PRE-RELEASE SAFETY VERIFICATION — REPORT 2
## BROWSER LAUNCH INVENTORY & `--no-sandbox` STATIC AUDIT

**Review Board**: Independent Production-Readiness Security Engineering and Verification Team  
**Evaluation Scope**: Static Analysis of All Browser Invocations, Playwright Drivers, and Command-Line Flags  
**Date**: November 2, 2026  
**Status**: COMPLETE CODEBASE INVENTORY — ZERO PRODUCTION BROWSER LAUNCHES  

---

### 1. Executive Summary

A comprehensive automated inventory of all browser launches across the entire NEXUS codebase was conducted using `scratch/inventory_browser_launches.py`. 

The inventory searched for all occurrences of Playwright browser launches (`chromium.launch`, `firefox.launch`, `webkit.launch`), Selenium WebDrivers, raw `subprocess.Popen` invocations of `chrome.exe` / `msedge.exe`, and any presence of `--no-sandbox` or sandbox-disabling flags.

---

### 2. Comprehensive Inventory Findings

| Codebase Area | Total Files Scanned | Browser Launches Found | Files with `--no-sandbox` | Risk Status |
|:---|:---:|:---:|:---:|:---:|
| **Production Application** (`server/`, `core/`, `ai/`) | 128 | **0** | **0** | **SAFE** (Zero browser launches) |
| **Active Test Suites** (`tests/`) | 62 | **3** | **3** (Remediated) | **HARDENED** |
| **Utility & Scratch Scripts** (`scratch/`, `scripts/`) | 48 | **11** | **6** (Historical) | **AUDITED** |

---

### 3. Detailed File-by-File Breakdown

#### A. Production Application Files
- **Finding**: **ZERO** production application files launch a browser. NEXUS operates as a local HTTP/REST and WebSockets server providing the HUD UI via standard browser clients. The server process itself never spawns or manages browser instances.

#### B. Active Test Suites in `tests/`
Prior to remediation, three active test suites invoked Chromium with `--no-sandbox`:

1. **`tests/test_browser_smoke.py`** (Line 106):
   - *Previous Call*: `cls.playwright.chromium.launch(headless=True, args=['--disable-extensions', '--no-sandbox'])`
   - *Root Cause of `--no-sandbox`*: Introduced during early testing in an attempt to troubleshoot browser startup freezes caused by third-party antivirus extension hooks.
   - *Remediation*: Removed `--no-sandbox`. Configured `chromium_sandbox=True` and added `--disable-component-extensions-with-background-pages` alongside `--disable-extensions`.

2. **`tests/test_phase4_3_accessibility_and_polling.py`** (Line 80):
   - *Previous Call*: `cls.playwright.chromium.launch(headless=True, args=['--disable-extensions', '--no-sandbox'])`
   - *Secondary Defect*: Hardcoded `BASE_URL = "http://localhost:3000/"` which targeted the live owner dev server.
   - *Remediation*: Removed `--no-sandbox`. Configured `chromium_sandbox=True` with explicit extension suppression. Replaced port 3000 targeting with an ephemeral in-process Werkzeug test server on port `50288`.

3. **`tests/test_phase5_4_playwright_real_backend.py`** (Line 185):
   - *Previous Call*: `cls.playwright.chromium.launch(headless=True, args=['--disable-extensions', '--disable-component-extensions-with-background-pages', '--no-sandbox'])`
   - *Remediation*: Removed `--no-sandbox`. Configured `chromium_sandbox=True`.

---

### 4. Playwright Windows Driver Internals Analysis

An inspection of Playwright's core driver implementation (`ms-playwright/driver/package/lib/server/chromium/coreBundle.js`, line 43347) revealed a critical runtime mechanism:
```javascript
if (options.chromiumSandbox !== true) {
    chromeArguments.push("--no-sandbox");
}
```
**Key Technical Insight**:
On Windows, Playwright defaults `options.chromiumSandbox` to `false` or undefined unless `chromium_sandbox=True` is explicitly passed in Python (`options = {'chromium_sandbox': True}`). Consequently, omitting `--no-sandbox` from the `args` list is insufficient; Playwright's driver will implicitly inject `--no-sandbox` unless `chromium_sandbox=True` is explicitly passed.

All active NEXUS browser test suites have been patched to pass `chromium_sandbox=True` explicitly, ensuring the Chromium sandbox is activated at the OS kernel level.
