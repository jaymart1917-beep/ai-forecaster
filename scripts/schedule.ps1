# Turns the daily run on, or off with -Remove. Needs no administrator rights.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'AI Forecaster Daily'
$wake = 'AI Forecaster Wake'
if ($Remove) {
    Get-ScheduledTask -TaskName $name, $wake -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false
    "Removed '$name'. Your forecasts and records are untouched."
    return
}
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\pythonw.exe'       # pythonw shows no window
if (-not (Test-Path $python)) { throw "Not found: $python" }
$action = New-ScheduledTaskAction -Execute $python -Argument '-m forecaster daily' -WorkingDirectory $root
# Starts every 5 minutes, so it begins soon after the PC is turned on or a game is closed. The program itself decides if anything is due, see forecaster\daily.py.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 8) -Priority 5
$user = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$about = 'Checks results and locks 5 new AI forecasts a day. Research only.'
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $user -Description $about -Force | Out-Null
# Wakes a hibernating PC at 9:00 (DAILY_HOUR in forecaster\config.py). It cannot turn on a PC that was shut down.
$morning = New-ScheduledTaskTrigger -Daily -At '9:00'
$settings.WakeToRun = $true
Register-ScheduledTask -TaskName $wake -Action $action -Trigger $morning -Settings $settings -Principal $user -Description "Wakes the PC from hibernation for the daily run. $about" -Force | Out-Null
"'$name' is on. Next check: $((Get-ScheduledTaskInfo -TaskName $name).NextRunTime)"
