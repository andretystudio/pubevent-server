Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "d:\score"
WshShell.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""d:\score\start_pubevent.ps1""", 0, False
