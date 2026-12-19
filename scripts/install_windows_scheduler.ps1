<#
.SYNOPSIS
Registers the NQ Radar Standalone Scheduler in Windows Task Scheduler (current user, headless).
#>
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    throw "Virtual environment pythonw.exe not found at $PythonW"
}

$SchedulerScript = Join-Path $ProjectRoot "scripts\nq_radar_scheduler.py"
$TaskName = "NQ-Radar-Standalone-Scheduler"

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$SchedulerScript`"" `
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
    -Description "NQ Radar V5 Independent ET Scheduler (07:00, 09:00, 10:30 ET Mon-Fri)" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Write-Output "Registered and started Windows Scheduled Task: $TaskName"
