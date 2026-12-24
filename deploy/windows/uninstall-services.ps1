#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Stops and removes the HardwareManagement Windows services created with NSSM.
#>
[CmdletBinding()]
param(
    [string]$Nssm = "nssm",
    [string]$ServicePrefix = "HardwareManagement"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (Test-Path -LiteralPath $Nssm) {
    $NssmPath = (Resolve-Path -LiteralPath $Nssm).Path
} else {
    $nssmCommand = Get-Command $Nssm -ErrorAction SilentlyContinue
    if ($null -eq $nssmCommand) {
        throw "NSSM not found. Install it or pass -Nssm C:\Tools\nssm\nssm.exe"
    }
    $NssmPath = $nssmCommand.Source
}

$names = @(
    "$ServicePrefix-Web",
    "$ServicePrefix-CeleryWorker",
    "$ServicePrefix-CeleryBeat"
)

foreach ($name in $names) {
    $service = Get-Service -Name $name -ErrorAction SilentlyContinue
    if ($null -eq $service) {
        Write-Host "Service not found (skipped): $name"
        continue
    }

    Write-Host "Stopping service: $name"
    & $NssmPath stop $name 2>$null | Out-Null
    Start-Sleep -Seconds 2

    Write-Host "Removing service: $name"
    & $NssmPath remove $name confirm | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to remove service: $name"
    }
}

Write-Host "Done."
