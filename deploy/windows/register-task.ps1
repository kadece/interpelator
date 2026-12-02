# Rejestruje cotygodniowe zadanie Harmonogramu: Interpelacje-Warszawa-Update.
# Użycie: powershell -ExecutionPolicy Bypass -File deploy\windows\register-task.ps1 [-Day Monday] [-At 05:17] [-Disabled]
# Zadanie działa, gdy użytkownik jest zalogowany (bez zapisywania hasła); termin przegapiony
# przy wyłączonym komputerze nadrabia po włączeniu (StartWhenAvailable).
param(
    [string]$Day = "Monday",
    [string]$At = "05:17",
    [switch]$Disabled
)

$Name = "Interpelacje-Warszawa-Update"
$Vbs = Join-Path $PSScriptRoot "run-hidden.vbs"

$action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$Vbs`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6) `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Co tydzien: nowe interpelacje Rady m.st. Warszawy z BIP -> Mistral -> docs/ -> GitHub Pages. Log: %LOCALAPPDATA%\interpelacje-warszawa\update.log" `
    -Force | Out-Null
if ($Disabled) { Disable-ScheduledTask -TaskName $Name | Out-Null }
Get-ScheduledTask -TaskName $Name | Select-Object TaskName, State
(Get-ScheduledTaskInfo -TaskName $Name).NextRunTime
