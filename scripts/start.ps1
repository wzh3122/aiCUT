param([switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Start-Process -FilePath python -ArgumentList @("-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $root -WindowStyle Hidden -PassThru
$frontend = Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "dev", "--", "--host", "127.0.0.1") -WorkingDirectory (Join-Path $root "frontend") -WindowStyle Hidden -PassThru
Write-Host "ClipMatch AI started: http://127.0.0.1:5173"
Write-Host "Press Ctrl+C to stop both services."
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:5173" }
try { Wait-Process -Id $backend.Id,$frontend.Id } finally { Stop-Process -Id $backend.Id,$frontend.Id -Force -ErrorAction SilentlyContinue }

