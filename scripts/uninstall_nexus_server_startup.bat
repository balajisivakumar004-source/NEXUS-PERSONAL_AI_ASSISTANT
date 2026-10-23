@echo off
set "STARTUP_DIR=%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_FILE=%STARTUP_DIR%\NEXUS_AlwaysOnServer.vbs"

echo ============================================================
echo   NEXUS AI - Remove Server from Windows Startup
echo ============================================================
if exist "%VBS_FILE%" (
    del "%VBS_FILE%"
    echo [SUCCESS] Removed %VBS_FILE%
) else (
    echo [INFO] No startup entry found at %VBS_FILE%
)
echo.
pause
