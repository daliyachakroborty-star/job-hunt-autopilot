# Windows: start Job Hunt Autopilot automatically (hidden) every time you log in.
#   .\autostart.ps1            install
#   .\autostart.ps1 -Remove    uninstall
# It adds a shortcut to your Startup folder; nothing needs admin rights.
param([switch]$Remove)
$ErrorActionPreference = "Stop"
$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "Job Hunt Autopilot.lnk"

if ($Remove) {
    if (Test-Path $link) { Remove-Item $link; Write-Host "Autostart removed." } else { Write-Host "Autostart was not installed." }
    exit 0
}

$script = Join-Path $PSScriptRoot "start.ps1"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = "powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"`$env:NO_BROWSER='1'; & '$script'`""
$s.WorkingDirectory = $PSScriptRoot
$s.WindowStyle = 7
$s.Description = "Job Hunt Autopilot (http://localhost:8000)"
$s.Save()
Write-Host "Autostart installed: the app will start hidden at every login. Open http://localhost:8000 to use it." -ForegroundColor Green
Write-Host "Turn Autopilot on in the dashboard; while it is on the PC will not go to sleep."
