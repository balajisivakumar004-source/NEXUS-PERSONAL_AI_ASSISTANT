@echo off
title NEXUS AI Assistant
cd /d "%~dp0"

echo [NEXUS] Initializing NEXUS Desktop Application...

:: 1. Detect Python Interpreter (prefer local virtual environment if present)
set "PYTHON_EXE=python"
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
) else if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
) else if exist "C:\Python314\python.exe" (
    set "PYTHON_EXE=C:\Python314\python.exe"
)

:: 2. Check if server is running on port 3000 using strict regex for LISTENING state
netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul 2>&1
if %errorlevel% neq 0 (
    echo [NEXUS] Starting NEXUS Backend Server...
    start /b "" "%PYTHON_EXE%" -u server/server.py
    timeout /t 3 /nobreak >nul
) else (
    echo [NEXUS] Backend server is already running on port 3000.
)

:: 3. Sub-Phase 1.3: PC Bridge is contained for security hardening
:: Not spawned automatically by default to prevent secondary unauthenticated listeners.

echo [NEXUS] Launching Standalone Desktop App Window...

if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" (
    start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --app="http://localhost:3000" --window-size=1360,860
) else if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --app="http://localhost:3000" --window-size=1360,860
) else (
    start http://localhost:3000
)

echo [NEXUS] Application is now running!
