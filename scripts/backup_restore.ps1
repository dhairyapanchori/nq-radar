<#
.SYNOPSIS
Creates a clean non-secret backup archive of NQ Radar V5 or restores from an archive.
NEVER includes .env or Telegram credentials.
#>
param(
    [switch]$Restore,
    [string]$ArchivePath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackupDir = Join-Path $ProjectRoot "backups"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

if ($Restore) {
    if (-not $ArchivePath -or -not (Test-Path $ArchivePath)) {
        throw "Provide a valid -ArchivePath to restore from."
    }
    Expand-Archive -Path $ArchivePath -DestinationPath $ProjectRoot -Force
    Write-Output "Restored non-secret files to $ProjectRoot. Next: recreate .venv and run scripts\setup_telegram.py."
    exit 0
}

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$ZipPath = Join-Path $BackupDir "NQ-Radar-V5-backup-$Timestamp.zip"
$StagingDir = Join-Path $env:TEMP "nq_radar_backup_stage_$Timestamp"
New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null

try {
    $ItemsToCopy = @("README.md", "requirements.txt", ".env.example", ".gitignore", "config", "docs", "src", "scripts", "tests")
    foreach ($item in $ItemsToCopy) {
        $srcPath = Join-Path $ProjectRoot $item
        if (Test-Path $srcPath) {
            Copy-Item -Path $srcPath -Destination (Join-Path $StagingDir $item) -Recurse -Force
        }
    }
    # Remove any __pycache__ or .env that might have slipped in
    Get-ChildItem -Path $StagingDir -Recurse -Force -Include "__pycache__",".env",".env.*","*.pyc" |
        Where-Object { $_.Name -ne ".env.example" } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    Compress-Archive -Path "$StagingDir\*" -DestinationPath $ZipPath -Force
    Write-Output "Clean backup created (secrets excluded): $ZipPath"
} finally {
    Remove-Item -Path $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
}
