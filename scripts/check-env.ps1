# ==============================================================
# TransitionProof - check that the required tools are installed
# Usage (from the project root):
#     powershell -ExecutionPolicy Bypass -File .\scripts\check-env.ps1
# ==============================================================

$ErrorActionPreference = "Continue"

function Test-Tool {
    param(
        [string]$Name,
        [string]$Command,
        [string]$VersionArgs
    )

    $exe = Get-Command $Command -ErrorAction SilentlyContinue
    if (-not $exe) {
        Write-Host ("[FAIL] {0,-8} not found on PATH" -f $Name) -ForegroundColor Red
        return $false
    }

    try {
        $version = (& $Command $VersionArgs 2>&1 | Select-Object -First 1).ToString().Trim()

        # Keep the output readable: drop the duplicated tool name and the
        # long "from C:\..." suffix that pip prints.
        if ($Name -eq "Python" -and $version -like "Python *") { $version = $version.Substring(7) }
        if ($version -match "^(.*?) from ") { $version = $Matches[1] }
        if ($version.Length -gt 60) { $version = $version.Substring(0, 60) + "..." }

        Write-Host ("[PASS] {0,-8} {1}" -f $Name, $version) -ForegroundColor Green
        return $true
    }
    catch {
        Write-Host ("[WARN] {0,-8} found but version could not be read" -f $Name) -ForegroundColor Yellow
        return $true
    }
}

Write-Host ""
Write-Host "TransitionProof - toolchain check" -ForegroundColor Cyan
Write-Host ("=" * 60)

$results = @()
$results += Test-Tool -Name "Python" -Command "python" -VersionArgs "--version"
$results += Test-Tool -Name "pip"    -Command "pip"    -VersionArgs "--version"
$results += Test-Tool -Name "Node"   -Command "node"   -VersionArgs "--version"
$results += Test-Tool -Name "npm"    -Command "npm"    -VersionArgs "--version"
$results += Test-Tool -Name "git"    -Command "git"    -VersionArgs "--version"

# Docker is optional in Phase 1 - it is only needed in Phase 14.
$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
    Test-Tool -Name "Docker" -Command "docker" -VersionArgs "--version" | Out-Null
}
else {
    Write-Host "[WARN] Docker   not installed (optional until Phase 14)" -ForegroundColor Yellow
}

Write-Host ("=" * 60)

$missing = ($results | Where-Object { $_ -eq $false }).Count
if ($missing -gt 0) {
    Write-Host "$missing required tool(s) missing. Install them, then open a NEW terminal." -ForegroundColor Red
    exit 1
}

Write-Host "All required tools are installed." -ForegroundColor Green
exit 0
