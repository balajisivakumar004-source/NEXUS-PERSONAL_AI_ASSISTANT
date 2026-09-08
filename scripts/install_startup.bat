@echo off
set "STARTUP_DIR=%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_FILE=%STARTUP_DIR%\UltronPCBridge.vbs"
set "BRIDGE_PATH=c:\Users\baiju\Downloads\ultron_project\server\pc_bridge.py"

echo Creating Windows startup script at:
echo %VBS_FILE%
echo.

echo Set WshShell = CreateObject("WScript.Shell") > "%VBS_FILE%"
echo WshShell.Run "python ""%BRIDGE_PATH%""", 0, False >> "%VBS_FILE%"

echo Success! Ultron PC Control Bridge will now start automatically in the background on Windows boot.
echo Log location: c:\Users\baiju\Downloads\ultron_project\data\pc_bridge.log
echo.
pause
