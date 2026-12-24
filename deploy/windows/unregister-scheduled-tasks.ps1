#Requires -RunAsAdministrator
#Requires -Version 5.1
<#
.SYNOPSIS
    Removes the scheduled tasks created by register-scheduled-tasks.ps1.
#>
[CmdletBinding()]
param(
    [string]$ServicePrefix = "HardwareManagement"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$names = @(
    "$ServicePrefix-BackupSQL",
    "$ServicePrefix-BackupMedia",
    "$ServicePrefix-HealthCheck"
)

foreach ($name in $names) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Task not found (skipped): $name"
        continue
    }
    Write-Host "Removing task: $name"
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
}

Write-Host "Done."
