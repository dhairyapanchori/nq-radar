<#
.SYNOPSIS
Unregisters the NQ Radar Ollama AI Service from Windows Task Scheduler.
#>
$TaskName = "NQ-Radar-Ollama-Service"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "Unregistered Windows Scheduled Task: $TaskName"
} else {
    Write-Output "Task $TaskName is not registered."
}
