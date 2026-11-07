@echo off
title NEXUS Always-On Server Watchdog
cd /d "%~dp0"

echo ============================================================
echo   NEXUS AI - ALWAYS-ON SERVER WATCHDOG
echo ============================================================
echo [NEXUS] Starting continuous server watchdog...
echo [NEXUS] The server will automatically restart if stopped.
echo ============================================================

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

:: Priority 5: Fallback to any detected Python 3.10+ without Flask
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
pause
exit /b 1

:python_warn_deps
echo [NEXUS WARNING] Required dependencies (Flask) are missing in: %PYTHON_EXE%
echo [NEXUS WARNING] Please run: "%PYTHON_EXE%" -m pip install -r requirements.txt

:python_ready

"%PYTHON_EXE%" -u scripts/run_server_watchdog.py
pause
