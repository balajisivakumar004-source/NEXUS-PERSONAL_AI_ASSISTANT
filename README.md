# NEXUS — Personal AI Assistant

[![Release](https://img.shields.io/badge/release-1.0.0--rc1-blue.svg)](https://github.com/balaji-project/NEXUS_project)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011%20(64--bit)-lightgrey.svg)](https://microsoft.com/windows)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Proprietary-red.svg)](#license)

NEXUS is an enterprise-grade, local-first Personal AI Assistant engineered for Windows 10 and 11 (64-bit). It integrates local conversational intelligence, intelligent memory retention, proactive security shield auditing, and local/cloud multi-provider failover routing with a responsive desktop HUD interface.

---

## Table of Contents

1. [Key Features](#key-features)
2. [System Requirements](#system-requirements)
3. [Clean Windows 11 Installation Guide](#clean-windows-11-installation-guide)
4. [Launching NEXUS](#launching-nexus)
5. [Local / Offline AI Model Setup (Ollama)](#local--offline-ai-model-setup-ollama)
6. [Repository Structure](#repository-structure)
7. [Health Checks & Validation](#health-checks--validation)
8. [Data Backup & Migration Protocol](#data-backup--migration-protocol)
9. [Security Architecture](#security-architecture)
10. [Troubleshooting Guide](#troubleshooting-guide)

---

## Key Features

- **Local-First Processing:** Runs entirely on `127.0.0.1` (loopback) with zero unauthenticated inbound network exposure.
- **Multi-Provider AI Fallback:** Dynamic routing across local LLM runners (e.g., Ollama) and external APIs with graceful failover.
- **Intelligent Memory System:** Long-term conversation memory and associative recall stored locally in structured JSON format.
- **NEXUS Shield Security:** Real-time threat detection, defensive request filtering, rate limiting, and persistent audit logging (`data/nexus_shield.db`).
- **Desktop Application Shell:** Dedicated frameless HUD window using Microsoft Edge or Google Chrome application mode (`--app=https://localhost:3000`).
- **Always-On Watchdog:** Self-healing background service supervisor that detects crashes and automatically revives the server.

---

## System Requirements

| Component | Minimum Specification | Recommended Specification |
| :--- | :--- | :--- |
| **Operating System** | Windows 10 64-bit (Build 19041+) | Windows 11 64-bit (Latest update) |
| **Python** | Python 3.10.x | Python 3.11.x or 3.12.x |
| **Processor** | 4 physical cores (x86_64) | 8 cores / 16 threads (AVX2 support) |
| **RAM** | 8 GB | 16 GB+ (Required for local LLM inference) |
| **Disk Space** | 2 GB free (Application & deps) | 20 GB+ free (if storing local models) |
| **Browser** | Microsoft Edge or Google Chrome | Microsoft Edge (Pre-installed on Win 10/11) |
| **Shell** | PowerShell 5.1 | Windows Terminal + PowerShell 7+ |

---

## Clean Windows 11 Installation Guide

Follow these steps to set up NEXUS from scratch on a clean Windows machine.

### Step 1: Open Terminal in Project Directory

Open **PowerShell** or **Windows Terminal** as your regular user and navigate to the project directory:

```powershell
cd C:\Users\<YourUsername>\Downloads\NEXUS_project
```

### Step 2: Create a Dedicated Virtual Environment

Create an isolated virtual environment (`.venv`) to ensure project dependencies do not interfere with system packages:

```powershell
python -m venv .venv
```

> **Note:** If `python` is not recognized, use the Windows Python launcher: `py -3 -m venv .venv`

### Step 3: Activate the Virtual Environment

Activate your virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

*If PowerShell displays an `Execution_Policies` restriction error, temporarily grant execution permissions for your current terminal session:*
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

*(For Command Prompt (`cmd.exe`), run: `.\.venv\Scripts\activate.bat`)*

### Step 4: Install Dependencies

Upgrade `pip` and install all required runtime dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Step 5: Configure Environment Variables

Create your local `.env` configuration file from the template:

```powershell
Copy-Item .env.example .env
```

Open `.env` in a text editor (e.g. `notepad .env`) and configure your preferences:
- `HOST`: Set to `127.0.0.1` (recommended, loopback only).
- `PORT`: Default is `3000`.
- `NEXUS_ENVIRONMENT`: Set to `production` or `development`.
- AI Provider Keys (optional if using local Ollama): `GROQ_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`.

---

## Launching NEXUS

NEXUS offers four operational launch modes depending on your workflow:

### Mode 1: Primary Desktop Application (Recommended)

Double-click `Launch_NEXUS_App.bat` in File Explorer, or run:

```cmd
.\Launch_NEXUS_App.bat
```

**What it does:**
1. Automatically discovers your Python interpreter (`.venv` -> `venv` -> `py -3` -> `python`).
2. Checks if the backend server is already running on port 3000.
3. If not running, launches `server/server.py` in the background and polls port 3000 until initialized.
4. Spawns the desktop HUD in dedicated app mode via Microsoft Edge or Google Chrome.

### Mode 2: Always-On Watchdog Service

To keep NEXUS running continuously with automatic crash recovery:

```cmd
.\Run_Server_Always.bat
```

This starts `scripts/run_server_watchdog.py` in a persistent console window. If the server process stops or encounters a fatal crash, the watchdog automatically restarts it.

### Mode 3: Silent Background Execution

To start the watchdog completely hidden in the background without keeping a console window open:

```cmd
wscript Run_Server_Silent.vbs
```

*(To stop the background server, locate the Python process in Windows Task Manager or run `netstat -ano | findstr :3000` and terminate the associated PID).*

### Mode 4: Direct Terminal Launch

For direct development, debugging, or logging output:

```powershell
.\.venv\Scripts\python.exe server/server.py
```

### First-Run Local TLS Provisioning & CA Trust

NEXUS runs strictly over HTTPS (`https://localhost:3000`). Before first launch, provision a local Root CA and SAN-scoped server certificate:

```powershell
.\.venv\Scripts\python.exe scripts/provision_local_tls.py
```

Record the printed `CA SHA-256 Fingerprint`. On first launch, `Launch_NEXUS_App.bat` verifies certificate validity, displays the CA fingerprint, and asks for your explicit consent before installing the CA into your Windows `CurrentUser\Root` store (`certutil -user -addstore Root data\tls\nexus-ca.crt`). Compare the displayed fingerprint against the value printed during provisioning.

To revoke local CA trust later or resolve a conflicting CA thumbprint:

```powershell
certutil -user -delstore Root <CA_SHA256_THUMBPRINT>
```

Once running, navigate to `https://localhost:3000` in any web browser.

---

## Local / Offline AI Model Setup (Ollama)

NEXUS is designed for local-first privacy and can run completely offline using [Ollama](https://ollama.com/).

### 1. Install Ollama
Download and install the official Windows installer from [ollama.com/download/windows](https://ollama.com/download/windows).

### 2. Verify Ollama Service
Ensure Ollama is running in your Windows system tray, or start it manually in PowerShell:
```powershell
ollama serve
```

### 3. Pull a Supported Model
Download your preferred local model. We recommend `llama3:latest` (or `mistral` / `phi3` for lower memory configurations):
```powershell
ollama pull llama3:latest
```

### 4. Configure NEXUS `.env`
In your `.env` file, ensure the following lines are set:
```env
OLLAMA_BASE_URL=http://localhost:11434
DEFAULT_MODEL=llama3:latest
```
When configured, NEXUS will direct inference queries to your local Ollama instance with zero external cloud dependencies.

---

## Repository Structure

```text
NEXUS_project/
├── Launch_NEXUS_App.bat       # Primary Windows launcher (auto-discovering, UI popup)
├── Run_Server_Always.bat      # Watchdog supervisor launcher with automatic respawn
├── Run_Server_Silent.vbs      # Silent background launcher (VBScript wrapper)
├── requirements.txt           # Production Python dependency manifest
├── .env.example               # Configuration template
├── ultron_hud.html            # Main frontend desktop HUD interface
├── core/                      # Application core architecture
│   ├── assistant.py           # Main assistant orchestration engine
│   ├── auth.py                # Authentication and session token validation
│   ├── memory/                # Structured associative memory manager
│   ├── providers/             # LLM provider routing and failover engine
│   ├── search/                # Web search and knowledge retrieval engines
│   └── shield_audit.py        # Threat analysis and defensive shield
├── server/                    # Backend server subsystem
│   ├── server.py              # Flask HTTP API & WebSocket endpoints
│   └── session_manager.py     # SQLite-backed persistent session store
├── services/                  # Auxiliary subsystem integrations
│   └── device_bridge.py       # Cross-device communication bridge
├── data/                      # Protected local persistent stores
│   ├── conversations.json     # Conversation interaction history
│   ├── nexus_memory.json      # Structured persistent user memory
│   ├── nexus_shield.db        # SQLite security telemetry & audit log
│   └── auth/                  # SQLite session token store
├── packaging/                 # Release packaging specifications
│   └── release_manifest.json  # Allowlist-based release manifest
├── scripts/                   # Operational, diagnostic, and validation scripts
│   ├── run_server_watchdog.py # Server process supervisor
│   ├── secure_data_backup.py  # Zero-loss datastore backup tool
│   └── validate_release_manifest.py # Packaging validator
├── tests/                     # Automated unit and integration test suite
└── docs/                      # Architectural and technical documentation
    └── DATABASE_MIGRATION_STRATEGY.md # SQLite schema migration architecture
```

---

## Health Checks & Validation

Verify your installation using the built-in diagnostic and test tooling:

### 1. Server Health Probe
While the server is running, probe the health endpoint:
```powershell
Invoke-RestMethod -Uri https://127.0.0.1:3000/api/health
```
*Expected response:* `{"status": "healthy", ...}`

### 2. Run Automated Regression Suite
Execute the unit and lifecycle regression tests:
```powershell
python -m unittest tests/test_phase5_4_fresh_process_lifecycle.py
python -m unittest tests/test_release_manifest.py
```

### 3. Validate Release Manifest
Ensure your installation conforms to the strict release packaging specification:
```powershell
python scripts/validate_release_manifest.py packaging/release_manifest.json
```

---

## Data Backup & Migration Protocol

NEXUS stores all user state locally in the `data/` directory.

### Pre-Update Backup
Before applying updates, switching branches, or performing maintenance, always create a secure backup:

```powershell
python scripts/secure_data_backup.py
```

This creates an isolated, timestamped snapshot of all four critical datastores in `backups/`:
- `data/conversations.json`
- `data/nexus_memory.json`
- `data/nexus_shield.db`
- `data/auth/sessions.db`

### Schema Evolution Strategy
For technical details regarding SQLite schema evolution, `PRAGMA user_version` tracking, and transactional migration protocols, refer to [DATABASE_MIGRATION_STRATEGY.md](docs/DATABASE_MIGRATION_STRATEGY.md).

---

## Security Architecture

- **Loopback Isolation:** The server binds strictly to `127.0.0.1` by default. Do not bind to `0.0.0.0` in untrusted networks.
- **Session Authentication:** All API interactions require valid session tokens managed through SQLite in `data/auth/sessions.db`.
- **NEXUS Shield:** All inbound commands pass through prompt injection filtering, payload sanitation, and rate limiting.
- **Environment Isolation:** Never commit `.env` or files containing secret API keys to version control. The release manifest validator strictly prohibits inclusion of credentials or sensitive datastores.

---

## Troubleshooting Guide

### 1. Port 3000 Already in Use
If another application or previous NEXUS instance is occupying port 3000:
```powershell
netstat -ano | findstr :3000
```
Identify the PID in the rightmost column and terminate it:
```powershell
Stop-Process -Id <PID> -Force
```

### 2. ModuleNotFoundError
If launching fails with `ModuleNotFoundError: No module named 'flask'` (or another package):
- Ensure your virtual environment is activated (`.\.venv\Scripts\Activate.ps1`).
- Re-run `pip install -r requirements.txt`.

### 3. PowerShell Script Execution Policy
If PowerShell blocks activating `.venv`:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

### 4. Python Version Unsupported
NEXUS requires Python 3.10 or higher. If you have an older version installed:
- Download and install Python 3.11 or 3.12 from [python.org](https://www.python.org/).
- Ensure "Add python.exe to PATH" is checked during installation.

---

## License

Copyright (c) 2026 NEXUS Project. All rights reserved.
Proprietary software for authorized evaluation and deployment.
