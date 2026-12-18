Write-Host "Starting BijliGuard Backend (port 8000) and Frontend (port 5173)..." -ForegroundColor Cyan

$root = $PSScriptRoot
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"
$venvPython = Join-Path $backendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Virtual environment not found. Running setup.ps1 first..." -ForegroundColor Yellow
    & (Join-Path $root "setup.ps1")
}

$localAuthSecret = $env:LOCAL_AUTH_SECRET
if (-not $localAuthSecret) {
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $localAuthSecret = [Convert]::ToBase64String($bytes)
}

$backendCmd = "Set-Location '$backendDir'; `$env:AWS_MODE='local'; `$env:LOCAL_AUTH_ENABLED='true'; `$env:LOCAL_AUTH_SECRET='$localAuthSecret'; & '.\.venv\Scripts\python.exe' -m uvicorn app:app --reload --port 8000"
$frontendCmd = "Set-Location '$frontendDir'; npm run dev"

Start-Process powershell -ArgumentList "-NoExit", "-Command", $backendCmd
Start-Process powershell -ArgumentList "-NoExit", "-Command", $frontendCmd

Write-Host "Open http://localhost:5173 in your browser once both servers start." -ForegroundColor Green
