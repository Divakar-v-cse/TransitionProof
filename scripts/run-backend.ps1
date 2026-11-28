# ==============================================================
# TransitionProof - run the FastAPI backend (development)
#
# What it does:
#   - checks that the virtual environment exists
#   - starts uvicorn with --reload (restarts on file save)
#
# Usage (from the project root):
#     powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
#     powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1 -Port 8001
#
# Stop the server with Ctrl+C.
# ==============================================================

param(
    [int]$Port = 8000,
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir  = Join-Path $projectRoot "backend"
$venvPython  = Join-Path $backendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Virtual environment not found." -ForegroundColor Red
    Write-Host "Run this first:" -ForegroundColor Yellow
    Write-Host "    powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1"
    exit 1
}

Write-Host ""
Write-Host "Starting TransitionProof API" -ForegroundColor Cyan
Write-Host "  Swagger UI : http://127.0.0.1:$Port/docs" -ForegroundColor Green
Write-Host "  Health     : http://127.0.0.1:$Port/health" -ForegroundColor Green
Write-Host "  Service    : http://127.0.0.1:$Port/" -ForegroundColor Green
Write-Host "  Stop with Ctrl+C" -ForegroundColor Yellow
Write-Host ""

$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port")
if (-not $NoReload) { $uvicornArgs += "--reload" }

Push-Location $backendDir
try {
    & $venvPython @uvicornArgs
}
finally {
    Pop-Location
}
