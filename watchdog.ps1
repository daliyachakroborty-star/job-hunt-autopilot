# Restarts Job Hunt Autopilot if it is not answering. Run every few minutes by the Windows task "Job Hunt Autopilot watchdog".
$port = if ($env:PORT) { $env:PORT } else { "8000" }
try { Invoke-WebRequest "http://127.0.0.1:$port/healthz" -UseBasicParsing -TimeoutSec 10 | Out-Null; exit 0 } catch {}
$busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($busy) { exit 0 }  # something is still starting up on the port; check again next time
$log = Join-Path $PSScriptRoot "data\watchdog.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
Add-Content $log "$(Get-Date -Format s) app was down - restarting"
$env:NO_BROWSER = "1"
$start = Join-Path $PSScriptRoot "start.ps1"
Start-Process powershell.exe -WindowStyle Hidden -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$start`""
