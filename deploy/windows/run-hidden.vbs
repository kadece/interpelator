' Interpelacje-Warszawa-Update: uruchamia scripts\update-windows.ps1 bez widocznego okna.
' Harmonogram zadan odpala: wscript.exe "<repo>\deploy\windows\run-hidden.vbs"
Set fso = CreateObject("Scripting.FileSystemObject")
repo = fso.GetParentFolderName(fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName)))
script = repo & "\scripts\update-windows.ps1"
Set sh = CreateObject("WScript.Shell")
' 0 = ukryte okno, True = czekaj (zadanie trwa tyle, co aktualizacja)
WScript.Quit sh.Run("powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & script & """", 0, True)
