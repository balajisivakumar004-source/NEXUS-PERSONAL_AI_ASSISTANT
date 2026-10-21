@echo off
title NEXUS AI Assistant
cd /d "%~dp0"

echo [NEXUS] Initializing NEXUS Desktop Application...

:: Set Python Path
set "PYTHON_EXE=python"
if exist "C:\Python314\python.exe" set "PYTHON_EXE=C:\Python314\python.exe"

:: Check if server is running on port 3000
netstat -ano | findstr :3000 >nul 2>&1
if %errorlevel% neq 0 (
    echo [NEXUS] Starting NEXUS Backend Server...
    start /b "" "%PYTHON_EXE%" -u server/server.py
    timeout /t 2 /nobreak >nul
)

:: Sub-Phase 1.3: PC Bridge is contained for security hardening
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
