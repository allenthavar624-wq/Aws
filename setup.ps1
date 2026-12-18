$ErrorActionPreference = "Stop"

Write-Host "=== BijliGuard PC Setup (Windows) ===" -ForegroundColor Cyan

$root = $PSScriptRoot
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"

# 1. Check Python & Node
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) { $pythonCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pythonCmd) {
    Write-Error "Python 3.10+ is required. Install Python from https://www.python.org/downloads/ and retry."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Error "Node.js 18+ and npm are required. Install Node.js LTS from https://nodejs.org/ and retry."
}

# 2. Setup Python virtual environment and install all backend packages
Write-Host "[1/2] Creating Python virtualenv and installing backend dependencies..." -ForegroundColor Yellow
Set-Location $backendDir
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 3. Install frontend npm packages cleanly from package-lock.json
Write-Host "[2/2] Installing frontend Node dependencies..." -ForegroundColor Yellow
Set-Location $frontendDir
if (Test-Path "package-lock.json") {
    npm ci
} else {
    npm install
}

Set-Location $root
Write-Host ""
Write-Host "Setup complete!" -ForegroundColor Green
Write-Host "Run the app with:  .\start.ps1" -ForegroundColor Cyan
Write-Host "Then open:         http://localhost:5173" -ForegroundColor Cyan
