# Windows: right-click > "Run with PowerShell", or run .\start.ps1 in a terminal.
# Creates .venv on first run, installs requirements, starts the app and opens the browser.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$port = if ($env:PORT) { $env:PORT } else { "8000" }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    $py = Get-Command python -ErrorAction SilentlyContinue
    if (-not $py) { Write-Host "Python 3.10+ is required: https://www.python.org/downloads/ (tick 'Add to PATH')." -ForegroundColor Red; exit 1 }
    Write-Host "First run: creating .venv and installing requirements (1-2 minutes)..."
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
    .\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
} elseif ((Get-Item requirements.txt).LastWriteTime -gt (Get-Item .venv\Scripts\python.exe).LastWriteTime) {
    .\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
}

Write-Host "Job Hunt Autopilot running at http://localhost:$port  (Ctrl+C to stop)" -ForegroundColor Green
if (-not $env:NO_BROWSER) { Start-Job -ScriptBlock { param($p) Start-Sleep 3; Start-Process "http://localhost:$p" } -ArgumentList $port | Out-Null }
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $port
