<#
.SYNOPSIS
One-click reproducible installer for NQ Radar V5 on Windows 10/11.
Creates .venv, installs dependencies, pulls qwen2.5:3b, and optionally configures Telegram & Windows tasks.
#>
param(
    [switch]$SkipModelPull,
    [switch]$RegisterTasks
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "=== NQ Radar V5 — Windows Installer ===" -ForegroundColor Cyan
Write-Host "Project Root: $ProjectRoot"

# 1. Check Python
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    throw "Python 3.11+ not found in PATH. Install Python from https://www.python.org/downloads/ and retry."
}
Write-Host "[OK] Python found: $(& python --version)"

# 2. Create .venv & install dependencies
if (-not (Test-Path "$ProjectRoot\.venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment (.venv)..."
    & python -m venv "$ProjectRoot\.venv"
}
Write-Host "Installing Python dependencies..."
& "$ProjectRoot\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$ProjectRoot\.venv\Scripts\pip.exe" install -r "$ProjectRoot\requirements.txt"

# 3. Check Ollama & pull model
$ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
$ollamaLocal = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
$ollamaExe = if ($ollamaCmd) { $ollamaCmd.Source } elseif (Test-Path $ollamaLocal) { $ollamaLocal } else { $null }

if (-not $ollamaExe) {
    Write-Warning "Ollama not found. Install Ollama from https://ollama.com/download/windows, then run: ollama pull qwen2.5:3b"
} else {
    Write-Host "[OK] Ollama found: $ollamaExe"
    if (-not $SkipModelPull) {
        $running = Get-Process -Name "ollama*" -ErrorAction SilentlyContinue
        if (-not $running) {
            Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
            Start-Sleep -Seconds 3
        }
        Write-Host "Pulling local AI model (qwen2.5:3b)..."
        & $ollamaExe pull qwen2.5:3b
    }
}

# 4. Run unit tests
Write-Host "Running verification tests..."
& "$ProjectRoot\.venv\Scripts\python.exe" -m pytest -v

# 5. Optional Windows Task Scheduler registration
if ($RegisterTasks) {
    powershell -ExecutionPolicy Bypass -File "$ProjectRoot\scripts\install_ollama_service.ps1"
    powershell -ExecutionPolicy Bypass -File "$ProjectRoot\scripts\install_windows_scheduler.ps1"
}

Write-Host "`n=== Installation Complete ===" -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "1. Configure Telegram: .\.venv\Scripts\python.exe scripts\setup_telegram.py"
Write-Host "2. Register background services (if not passed -RegisterTasks):"
Write-Host "   powershell -ExecutionPolicy Bypass -File scripts\install_ollama_service.ps1"
Write-Host "   powershell -ExecutionPolicy Bypass -File scripts\install_windows_scheduler.ps1"
