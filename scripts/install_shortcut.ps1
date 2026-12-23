# Puts an "AI Forecaster" shortcut on the Desktop, or removes it with -Remove.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'AI Forecaster.lnk'
if ($Remove) {
    if (Test-Path $link) { Remove-Item $link; "Removed $link" }
    return
}
$python = Join-Path $root '.venv\Scripts\pythonw.exe'       # pythonw shows no console window
$app = Join-Path $root 'app.py'
foreach ($f in $python, $app) { if (-not (Test-Path $f)) { throw "Not found: $f" } }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$s.TargetPath = $python
$s.Arguments = "`"$app`""
$s.WorkingDirectory = $root
$s.IconLocation = "$(Join-Path $root 'assets\ai-forecaster.ico'),0"
$s.Description = 'See the forecasts, their reasoning and scores, or ask your own question'
$s.Save()
"Created $link"
