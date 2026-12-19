# Rejestruje comiesieczne zadanie Harmonogramu: Interpelacje-Dzielnice-Update.
# Użycie: powershell -ExecutionPolicy Bypass -File deploy\windows\register-task-dzielnice.ps1 `
#             [-Day 1] [-At 06:00] [-MaxProcess 750] [-Since "2026-01-01"] [-Do "2026-12-31"] [-Disabled]
# Zadanie działa, gdy użytkownik jest zalogowany; termin przegapiony nadrabia po włączeniu.
# Uruchamia skrypt ukryty (run-hidden-dzielnice.vbs -> scripts\update-dzielnice.ps1).
# Faze OCR (Since/Do/MaxProcess) ustawia sie zgodnie z tabela w README ("Harmonogram OCR") -
# parametry trafiaja do akcji zadania, wiec zmiane fazy robi sie przez ponowna rejestracje.
param(
    [int]$Day = 1,
    [string]$At = "06:00",
    [int]$MaxProcess = 750,
    [string]$Since = "",
    [string]$Do = "",
    [switch]$Disabled
)

$Name = "Interpelacje-Dzielnice-Update"
$Vbs = Join-Path $PSScriptRoot "run-hidden-dzielnice.vbs"

$vbsArgs = "-MaxProcess $MaxProcess"
if ($Since) { $vbsArgs += " -Since $Since" }
if ($Do) { $vbsArgs += " -Do $Do" }
$action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$Vbs`" $vbsArgs"

# "co miesiac" = trigger jednorazowy z powtarzaniem co 30 dni, start w wybrany dzien miesiaca
$start = Get-Date -Hour ($At.Split(":")[0]) -Minute ($At.Split(":")[1]) -Second 0
while ($start.Day -ne $Day -or $start -le (Get-Date)) { $start = $start.AddDays(1) }
# Uwaga: [TimeSpan]::MaxValue generuje Duration=P99999999DT23H59M59S, ktore Harmonogram
# zadan odrzuca (0x80041318 - wartosc spoza zakresu XML). 3650 dni (10 lat) przechodzi;
# zadanie i tak rejestruje sie ponownie przy zmianie fazy OCR (README).
$trigger = New-ScheduledTaskTrigger -Once -At $start `
    -RepetitionInterval (New-TimeSpan -Days 30) -RepetitionDuration ([TimeSpan]::FromDays(3650))

# 8 h zamiast 4 h: przy trybie „do oporu" (duz y MaxProcess) partia OCR + pelny pass
# metadanych (~1 h) musza sie zmiescic w limicie wykonania zadania.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 8) `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Co miesiac: metadane 18 rad dzielnic z BIP -> partia OCR (faza z README) -> docs/ -> GitHub Pages. Log: %LOCALAPPDATA%\interpelacje-warszawa\dzielnice.log" `
    -Force | Out-Null
if ($Disabled) { Disable-ScheduledTask -TaskName $Name | Out-Null }
Get-ScheduledTask -TaskName $Name | Select-Object TaskName, State
(Get-ScheduledTaskInfo -TaskName $Name).NextRunTime
