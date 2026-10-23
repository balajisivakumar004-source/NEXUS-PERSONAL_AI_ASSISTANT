# NEXUS AI ASSISTANT — DEPENDENCY INVENTORY REPORT
## Phase 1 | Sub-Phase 1.7: Reproducible Dependencies & Supply Chain Integrity

- **Report ID**: `NEXUS-AUDIT-1.7-DEP-INV-001`
- **Sub-Phase**: 1.7 — Reproducible Dependencies, Secure Startup & Windows Installation Reliability
- **Generated**: October 23, 2026
- **Status**: VERIFIED & COMPLETE

---

## 1. Executive Summary

This inventory documents all direct and transitive runtime and development dependencies for the NEXUS AI Assistant. Prior to Sub-Phase 1.7, several dependencies in `requirements.txt` and `package.json` were unpinned, loosely constrained, or unused (phantom dependencies). Sub-Phase 1.7 established deterministic version pinning, created clear separation between production and development dependencies, eliminated unused direct packages, and aligned package manifests across `requirements.txt`, `requirements-dev.txt`, `constraints.txt`, `pyproject.toml`, `setup.cfg`, and `package.json`.

---

## 2. Python Dependency Manifests

### 2.1 Direct Production Dependencies (`requirements.txt`)

All production dependencies are pinned with explicit upper boundaries or exact versions to ensure reproducible installations across developer workstations and production Windows hosts.

| Package Name | Pinned Version / Constraint | Purpose in NEXUS | License | Direct / Transitive |
| :--- | :--- | :--- | :--- | :--- |
| **Flask** | `==3.0.3` | Core HTTP/REST API server and route handling | BSD-3-Clause | Direct |
| **Werkzeug** | `==3.0.3` | WSGI utility library, HTTP request/response routing | BSD-3-Clause | Transitive (Flask) |
| **google-genai** | `==0.1.1` | Google Gemini AI provider integration | Apache-2.0 | Direct |
| **google-auth** | `>=2.29.0,<3.0.0` | Authentication client for Google Cloud / Gemini APIs | Apache-2.0 | Transitive (Google) |
| **requests** | `==2.32.3` | Synchronous HTTP client for external AI and search APIs | Apache-2.0 | Direct |
| **urllib3** | `==2.2.2` | Low-level HTTP transport with connection pooling | MIT | Transitive (Requests) |
| **psutil** | `==6.0.0` | Windows system process and hardware telemetry monitoring | BSD-3-Clause | Direct |
| **python-dotenv**| `==1.0.1` | Local `.env` configuration file loader | BSD-3-Clause | Direct |
| **pillow** | `==10.4.0` | Image processing, thumbnailing, and document OCR support | HPND | Direct |
| **pypdf** | `==4.3.1` | Document vault PDF text extraction and indexing | BSD-3-Clause | Direct |
| **pytesseract** | `==0.3.10` | Optional OCR image text extraction wrapper | Apache-2.0 | Direct (Optional) |
| **tavily-python**| `==0.3.3` | Tavily search API client for real-time web grounding | MIT | Direct |

### 2.2 Unused Dependencies Decommissioned

During our static AST import audit across all Python files in the repository:
- `schedule>=1.2.0` was present in legacy `requirements.txt`.
- Verification showed that NEXUS uses its own internal scheduling engine implemented in `core/schedule/scheduler_engine.py` using standard library `threading.Timer` and SQLite persistence.
- `schedule` was never imported directly anywhere in the project.
- **Action Taken**: Removed `schedule` from `requirements.txt` and `pyproject.toml` to minimize attack surface and supply chain exposure.

### 2.3 Development & Test Dependencies (`requirements-dev.txt`)

Test runners, linters, and vulnerability auditors are separated from the production runtime manifest:

| Package Name | Version / Constraint | Purpose | License |
| :--- | :--- | :--- | :--- |
| **pytest** | `>=8.0.0` | Python automated test runner | MIT |
| **pytest-cov** | `>=5.0.0` | Test code coverage reporting | MIT |
| **flake8** | `>=7.0.0` | Style guide enforcement and static linting | MIT |
| **black** | `>=24.3.0` | Deterministic code formatting | MIT |
| **pip-audit** | `>=2.7.0` | Automated vulnerability auditing for Python packages | Apache-2.0 |

### 2.4 Constraints Specification (`constraints.txt`)

`constraints.txt` provides strict build locks for deterministic installation in CI/CD pipelines and isolated environments, ensuring transitive packages (such as `certifi`, `idna`, `charset-normalizer`, `pydantic`) resolve identically across all builds.

---

## 3. Node.js & Frontend Dependency Inventory

### 3.1 Architecture Overview

NEXUS utilizes a high-performance local web HUD (`ultron_hud.html`, `jarvis_ui.html`, `phone_companion.html`) rendered via vanilla modern ES6+ JavaScript, HTML5, CSS3, and browser-cached CDN scripts. The Node.js layer is used exclusively for build orchestration, asset verification, and static frontend testing.

### 3.2 Purged Phantom Packages (`package.json`)

The legacy `package.json` included 9 unreferenced server-side Node.js packages (`express`, `@anthropic-ai/sdk`, `ws`, `tesseract.js`, `mammoth`, `pdf-parse`, `acorn`, `cors`, `dotenv`). None of these were used by the Flask backend or served frontend.
- **Action Taken**: All 9 phantom packages were removed. `package.json` dependencies now strictly match actual build and test requirements with **zero production npm dependencies**, eliminating 100% of Node supply chain exposure.

### 3.3 Frontend Script Manifest

```json
{
  "name": "nexus-ai-workstation",
  "version": "2.4.0",
  "description": "NEXUS AI Enterprise Workstation & Assistant",
  "private": true,
  "scripts": {
    "start": "python server/server.py",
    "build": "node scripts/validate_frontend.js",
    "test": "node scripts/test_frontend.js"
  }
}
```

---

## 4. Verification & Audit Conclusions

1. **Manifest Parity**: `requirements.txt`, `pyproject.toml`, and `setup.cfg` declare identical dependency sets.
2. **Deterministic Builds**: Pinned dependencies prevent sudden breaking changes from upstream semantic versioning drift.
3. **Attack Surface Minimization**: Removed all phantom dependencies from Python and Node.js manifests.
4. **License Compliance**: All runtime dependencies use permissive open-source licenses (MIT, BSD-3-Clause, Apache-2.0, HPND). No copyleft (GPL) code is linked.
