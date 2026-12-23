# Turns the daily run on, or off with -Remove. Needs no administrator rights.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'AI Forecaster Daily'
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    "Removed '$name'. Your forecasts and records are untouched."
    return
}
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\pythonw.exe'       # pythonw shows no window
if (-not (Test-Path $python)) { throw "Not found: $python" }
$action = New-ScheduledTaskAction -Execute $python -Argument '-m forecaster daily' -WorkingDirectory $root
# Starts every 30 minutes. The program itself decides if anything is due, see forecaster\daily.py.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 30)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 8) -Priority 5
$user = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$about = 'Checks results and locks 5 new AI forecasts a day. Research only.'
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $user -Description $about -Force | Out-Null
"'$name' is on. Next check: $((Get-ScheduledTaskInfo -TaskName $name).NextRunTime)"
