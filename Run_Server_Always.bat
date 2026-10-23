@echo off
title NEXUS Always-On Server Watchdog
cd /d "%~dp0"

echo ============================================================
echo   NEXUS AI - ALWAYS-ON SERVER WATCHDOG
echo ============================================================
echo [NEXUS] Starting continuous server watchdog...
echo [NEXUS] The server will automatically restart if stopped.
echo ============================================================

set "PYTHON_EXE=python"
if exist "C:\Python314\python.exe" set "PYTHON_EXE=C:\Python314\python.exe"

"%PYTHON_EXE%" -u scripts/run_server_watchdog.py
pause
