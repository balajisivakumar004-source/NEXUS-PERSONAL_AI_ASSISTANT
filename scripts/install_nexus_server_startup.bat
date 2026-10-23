@echo off
setlocal
cd /d "%~dp0.."
set "PROJECT_DIR=%CD%"
set "STARTUP_DIR=%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_FILE=%STARTUP_DIR%\NEXUS_AlwaysOnServer.vbs"

echo ============================================================
echo   NEXUS AI - Install Server to Windows Startup
echo ============================================================
echo Target Startup file: %VBS_FILE%
echo Project Directory:   %PROJECT_DIR%
echo.

(
echo Set WshShell = CreateObject^("WScript.Shell"^)
echo Set fso = CreateObject^("Scripting.FileSystemObject"^)
echo strPath = "%PROJECT_DIR%"
echo strPython = "python"
echo If fso.FileExists^("C:\Python314\python.exe"^) Then
echo     strPython = "C:\Python314\python.exe"
echo End If
echo WshShell.CurrentDirectory = strPath
echo WshShell.Run """" ^& strPython ^& """ -u """ ^& strPath ^& "\scripts\run_server_watchdog.py""", 0, False
) > "%VBS_FILE%"

if exist "%VBS_FILE%" (
    echo [SUCCESS] NEXUS Server has been added to Windows Startup!
    echo The server will now automatically start in the background whenever Windows boots.
) else (
    echo [ERROR] Failed to create startup file in %STARTUP_DIR%
)

echo.
pause
