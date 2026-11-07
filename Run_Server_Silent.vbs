Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strPath = fso.GetParentFolderName(WScript.ScriptFullName)

strPython = "python"
If fso.FileExists(strPath & "\.venv\Scripts\python.exe") Then
    strPython = strPath & "\.venv\Scripts\python.exe"
ElseIf fso.FileExists(strPath & "\venv\Scripts\python.exe") Then
    strPython = strPath & "\venv\Scripts\python.exe"
End If

' Run watchdog invisibly in background (0 = hide window, False = don't wait)
WshShell.CurrentDirectory = strPath
WshShell.Run """" & strPython & """ -u """ & strPath & "\scripts\run_server_watchdog.py""", 0, False
