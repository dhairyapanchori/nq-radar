<#
.SYNOPSIS
Registers the NQ Radar Ollama AI Service in Windows Task Scheduler (current user, headless).
#>
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    throw "Virtual environment pythonw.exe not found at $PythonW"
}

$WrapperScript = Join-Path $ProjectRoot "scripts\ollama_service_wrapper.py"
$TaskName = "NQ-Radar-Ollama-Service"

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$WrapperScript`"" `
    -WorkingDirectory $ProjectRoot

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -WakeToRun `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1)

$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "NQ Radar V5 Headless Ollama AI Service (auto-start & auto-restart)" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Write-Output "Registered and started Windows Scheduled Task: $TaskName"
