# ==============================================================
# TransitionProof - one-time backend setup (Windows PowerShell)
#
# What it does:
#   1. creates backend\.venv (an isolated Python environment)
#   2. installs the dependencies from requirements-dev.txt
#   3. creates .env from .env.example and fills in a random SECRET_KEY
#   4. runs check_setup.py to prove everything works
#
# Usage (from the project root):
#     powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1
# ==============================================================

$ErrorActionPreference = "Stop"

# Resolve paths from the script location, so it works from any folder.
$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir  = Join-Path $projectRoot "backend"
$venvDir     = Join-Path $backendDir ".venv"
$venvPython  = Join-Path $venvDir "Scripts\python.exe"
$envFile     = Join-Path $projectRoot ".env"
$envExample  = Join-Path $projectRoot ".env.example"

Write-Host ""
Write-Host "TransitionProof backend setup" -ForegroundColor Cyan
Write-Host ("=" * 60)

# --- 1. virtual environment -------------------------------------
if (Test-Path $venvPython) {
    Write-Host "[SKIP] Virtual environment already exists: $venvDir" -ForegroundColor Yellow
}
else {
    Write-Host "[1/4] Creating virtual environment..." -ForegroundColor Cyan
    python -m venv $venvDir
    Write-Host "      Created $venvDir" -ForegroundColor Green
}

# --- 2. dependencies --------------------------------------------
Write-Host "[2/4] Installing dependencies (this can take 1-2 minutes)..." -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r (Join-Path $backendDir "requirements-dev.txt") --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "Dependency installation failed. Scroll up for the pip error." -ForegroundColor Red
    exit 1
}
Write-Host "      Dependencies installed." -ForegroundColor Green

# --- 3. .env file ------------------------------------------------
if (Test-Path $envFile) {
    Write-Host "[3/4] .env already exists - left unchanged." -ForegroundColor Yellow
}
else {
    Write-Host "[3/4] Creating .env with a random SECRET_KEY..." -ForegroundColor Cyan
    $secret = & $venvPython -c "import secrets; print(secrets.token_urlsafe(48))"
    $content = Get-Content -Raw -Encoding UTF8 $envExample
    $content = $content -replace "SECRET_KEY=change-me-generate-a-real-random-key", "SECRET_KEY=$secret"
    Set-Content -Path $envFile -Value $content -Encoding UTF8 -NoNewline
    Write-Host "      Created .env (never commit this file)." -ForegroundColor Green
}

# --- 4. verify ---------------------------------------------------
Write-Host "[4/4] Running the environment self-check..." -ForegroundColor Cyan
Push-Location $backendDir
try {
    & $venvPython "check_setup.py"
    $code = $LASTEXITCODE
}
finally {
    Pop-Location
}

Write-Host ("=" * 60)
if ($code -eq 0) {
    Write-Host "Phase 1 backend setup complete." -ForegroundColor Green
    Write-Host "Activate the environment with:" -ForegroundColor Cyan
    Write-Host "    .\backend\.venv\Scripts\Activate.ps1"
}
else {
    Write-Host "Self-check reported blocking problems (see FAIL lines above)." -ForegroundColor Red
}
exit $code
