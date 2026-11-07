@echo off
title NEXUS AI Assistant
cd /d "%~dp0"

echo [NEXUS] Initializing NEXUS Desktop Application...

:: 1. Detect Python Interpreter (portable discovery)
set "PYTHON_EXE="

:: Priority 1: Project virtual environment (.venv) with Flask
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import sys, flask; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        goto :python_ready
    )
)

:: Priority 2: Project virtual environment (venv) with Flask
if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" -c "import sys, flask; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
        goto :python_ready
    )
)

:: Priority 3: Windows Python Launcher (py -3) with Flask
py -3 -c "import sys, flask; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_ready
    )
)

:: Priority 4: System PATH python with Flask
python -c "import sys, flask; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('python -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_ready
    )
)

:: Priority 5: Fallback to any detected Python 3.10+ without Flask (warn user)
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        goto :python_warn_deps
    )
)
if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
        goto :python_warn_deps
    )
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_warn_deps
    )
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('python -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_warn_deps
    )
)

echo [NEXUS ERROR] Python 3.10+ was not detected on this system.
echo [NEXUS ERROR] Please install Python 3.10 or higher (https://www.python.org/)
echo [NEXUS ERROR] or configure a virtual environment at .venv
exit /b 1

:python_warn_deps
echo [NEXUS WARNING] Required dependencies (Flask) are missing in: %PYTHON_EXE%
echo [NEXUS WARNING] Please run: "%PYTHON_EXE%" -m pip install -r requirements.txt

:python_ready

:: 2. Check if server is running on port 3000 using strict regex for LISTENING state
netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [NEXUS] Backend server is already running on port 3000.
    goto :launch_ui
)

echo [NEXUS] Starting NEXUS Backend Server using %PYTHON_EXE%...
start "NEXUS Backend Server" "%PYTHON_EXE%" -u server/server.py
echo [NEXUS] Waiting for backend server to initialize on port 3000...
for /L %%i in (1,1,45) do (
    netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul 2>&1
    if not errorlevel 1 goto :server_ready
    ping 127.0.0.1 -n 2 >nul
)

echo [NEXUS ERROR] Backend server failed to initialize on port 3000 within timeout.
exit /b 1

:server_ready
echo [NEXUS] Server is ready and listening on port 3000.

:launch_ui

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
