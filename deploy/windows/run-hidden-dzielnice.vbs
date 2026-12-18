' Interpelacje-Dzielnice-Update: uruchamia scripts\update-dzielnice.ps1 bez widocznego okna.
' Harmonogram zadan odpala: wscript.exe "<repo>\deploy\windows\run-hidden-dzielnice.vbs" [argumenty skryptu]
' Wszystkie argumenty sa przekazywane dalej do update-dzielnice.ps1 (np. -MaxProcess 750 -Since 2026-01-01).
Set fso = CreateObject("Scripting.FileSystemObject")
repo = fso.GetParentFolderName(fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName)))
script = repo & "\scripts\update-dzielnice.ps1"
args = ""
For i = 0 To WScript.Arguments.Count - 1
    args = args & " """ & WScript.Arguments.Item(i) & """"
Next
Set sh = CreateObject("WScript.Shell")
' 0 = ukryte okno, True = czekaj (zadanie trwa tyle, co aktualizacja)
WScript.Quit sh.Run("powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & script & """" & args, 0, True)
