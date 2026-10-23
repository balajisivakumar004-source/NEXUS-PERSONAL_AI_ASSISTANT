# NEXUS AI ASSISTANT — PLATFORM COMPATIBILITY ASSESSMENT
## Phase 1 | Sub-Phase 1.7: Operating Systems, Runtimes & Hardware Requirements

- **Report ID**: `NEXUS-AUDIT-1.7-COMPAT-010`
- **Sub-Phase**: 1.7 — Reproducible Dependencies, Secure Startup & Windows Installation Reliability
- **Generated**: October 23, 2026
- **Status**: VERIFIED & CERTIFIED

---

## 1. Executive Summary

This assessment defines the supported operating systems, Python interpreter versions, Node.js runtimes, and minimum hardware baselines for running the NEXUS AI Enterprise Workstation. Sub-Phase 1.7 validated complete functionality on Windows 11 Build 26300 and verified backward compatibility with Windows 10 (21H2+) and Windows Server 2022.

---

## 2. Operating System Compatibility Matrix

| Operating System | Architecture | Support Tier | Shield Integration Level | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Windows 11 (22H2–24H2 / Insider Build 26300+)** | x86_64 / ARM64 | **Tier 1 (Primary)** | Full Support (Phases 1–5) | Primary development and validation baseline. Full Defender WMI/PowerShell integration. |
| **Windows 10 (21H2–22H2)** | x86_64 | **Tier 1 (Supported)** | Full Support (Phases 1–5) | Fully supported. Uses identical Windows Defender WMI queries (`Get-MpComputerStatus`). |
| **Windows Server 2022 / 2025** | x86_64 | **Tier 2 (Supported)** | Full Support | Requires Desktop Experience or PowerShell 5.1+ for Windows Defender telemetry. |
| **macOS / Linux** | x86_64 / aarch64 | **Tier 3 (Core AI Only)** | Decommissioned / Mocked | Core Flask API and AI Brain operate; Windows-specific Shield monitors mock or gracefully disable. |

---

## 3. Runtime & Tooling Compatibility

### 3.1 Python Matrix
- **Minimum Requirement**: Python `>= 3.10`
- **Recommended**: Python `3.11` or `3.12` (64-bit CPython)
- **Verified**: Python `3.14.4` (Current live hardening environment)
- **Interpreter Architecture**: 64-bit AMD64 or ARM64. 32-bit Python is unsupported due to memory address space limits in document vectorization and Three.js asset streaming.

### 3.2 Node.js & npm Matrix
- **Minimum Requirement**: Node.js `>= 18.0.0` (LTS)
- **Current Development Environment**: Node.js `v24.18.0` / npm `11.16.0`
- **Role**: Build validation (`scripts/validate_frontend.js`) and structural testing (`scripts/test_frontend.js`). No runtime server dependency on Node.js.

### 3.3 Database Engines
- **SQLite 3**: Built into Python standard library (`>= 3.37.0` recommended for strict table and JSON support).
- **PostgreSQL**: Optional for high-volume enterprise conversation history. Tested against PostgreSQL 16, 17, and 18 (`PostgreSQL 18.3 x86_64-windows` verified).

---

## 4. Hardware System Requirements

| Resource | Minimum Specification | Recommended Specification |
| :--- | :--- | :--- |
| **CPU** | 2 Physical Cores (2.0 GHz x86_64 or ARM64) | 4+ Cores (3.0 GHz+ Intel Core i5/i7, AMD Ryzen, or Snapdragon X Elite) |
| **RAM** | 4 GB | 8 GB – 16 GB (Supports in-memory vector cache & multiple HUD sessions) |
| **Disk Space** | 500 MB (Application + Core Dependencies) | 5 GB+ (Document vault & extensive conversation history) |
| **Network** | Broadband Internet connection (Outbound port 443 for AI & Search APIs) | Low-latency broadband (< 50ms to Gemini / Groq endpoints) |
| **Display** | 1280 x 720 resolution | 1920 x 1080 or higher (Full WebGL Three.js HUD support) |

---

## 5. Compatibility Verification Summary

- **Windows 11 Build 26300**: **CERTIFIED**
- **Python 3.10 – 3.14**: **CERTIFIED**
- **Node.js 18 – 24**: **CERTIFIED**
- **Localhost Loopback Security**: **ENFORCED**
