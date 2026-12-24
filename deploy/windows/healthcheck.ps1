#Requires -Version 5.1
<#
.SYNOPSIS
    Checks /healthz/ and the Windows services, and alerts on state changes.

.DESCRIPTION
    Performs an HTTP GET on the health endpoint (HTTP 200 and JSON
    status="ok" with database/cache checks), optionally verifies the NSSM
    Windows services are running, then compares the result with the previous
    run stored in a state file.

    Event log entries and the optional webhook are only emitted when the
    status changes (ok <-> error) to avoid alert flooding. Exit code is 0 when
    healthy and 1 otherwise.

.PARAMETER Url
    Health endpoint URL. Default: http://127.0.0.1:8000/healthz/.

.PARAMETER ServicePrefix
    Windows service prefix created by install-services.ps1
    (default: HardwareManagement).

.PARAMETER SkipServices
    Do not check Windows services (only HTTP health endpoint).

.PARAMETER TimeoutSeconds
    HTTP timeout in seconds (default: 10).

.PARAMETER Insecure
    Skip TLS certificate validation (self-signed certificate via IIS).

.PARAMETER WebhookUrl
    Optional webhook URL (Teams/Slack/generic) receiving a JSON payload
    { text, status, timestamp, url, problems } on state change.

.PARAMETER StateFile
    State file path. Default: %ProgramData%\HardwareManagement\healthcheck.json.

.PARAMETER NoEventLog
    Do not write to the Windows Application event log.
#>
[CmdletBinding()]
param(
    [string]$Url = "http://127.0.0.1:8000/healthz/",
    [string]$ServicePrefix = "HardwareManagement",
    [switch]$SkipServices,
    [int]$TimeoutSeconds = 10,
    [switch]$Insecure,
    [string]$WebhookUrl = "",
    [string]$StateFile = "",
    [switch]$NoEventLog
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($StateFile)) {
    $StateFile = Join-Path $env:ProgramData "HardwareManagement\healthcheck.json"
}

$problems = New-Object System.Collections.Generic.List[string]

if ($Insecure) {
    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = {
        param($sender, $certificate, $chain, $errors)
        return $true
    }
}

$responseBody = $null
try {
    $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSeconds `
        -Headers @{ Accept = "application/json" }
    if ([int]$response.StatusCode -ne 200) {
        $problems.Add("HTTP $([int]$response.StatusCode)")
    } else {
        $responseBody = $response.Content | ConvertFrom-Json
        if ([string]$responseBody.status -ne "ok") {
            $problems.Add("status=$($responseBody.status)")
        }
        $checks = $responseBody.checks
        foreach ($name in @("database", "cache")) {
            $state = [string]$checks.$name
            if ($state -ne "ok") {
                $problems.Add("check $name=$state")
            }
        }
    }
} catch {
    $statusCode = $null
    $exceptionResponse = $null
    if ($null -ne $_.Exception) {
        $responseProperty = $_.Exception.PSObject.Properties["Response"]
        if ($null -ne $responseProperty) {
            $exceptionResponse = $responseProperty.Value
        }
    }
    if ($null -ne $exceptionResponse) {
        try {
            $statusProperty = $exceptionResponse.PSObject.Properties["StatusCode"]
            if ($null -ne $statusProperty) {
                $statusCode = [int]$statusProperty.Value
            }
        } catch {
            $statusCode = $null
        }
    }
    if ($null -ne $statusCode) {
        $problems.Add("HTTP $statusCode")
    } else {
        $problems.Add("request failed: $($_.Exception.Message)")
    }
}

if (-not $SkipServices) {
    foreach ($suffix in @("Web", "CeleryWorker", "CeleryBeat")) {
        $serviceName = "$ServicePrefix-$suffix"
        $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
        if ($null -eq $service) {
            $problems.Add("service $serviceName not found")
        } elseif ([string]$service.Status -ne "Running") {
            $problems.Add("service $serviceName=$($service.Status)")
        }
    }
}

if ($problems.Count -eq 0) {
    $status = "ok"
    $summary = "HardwareManagement health OK ($Url)"
} else {
    $status = "error"
    $summary = "HardwareManagement health ALERT: " + ($problems -join " ; ")
}

$timestamp = (Get-Date).ToString("s")
Write-Host "[$timestamp] $summary"

$previousStatus = "unknown"
if (Test-Path -LiteralPath $StateFile) {
    try {
        $previousStatus = [string](Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json).status
    } catch {
        $previousStatus = "unknown"
    }
}

if ($status -ne $previousStatus) {
    if (-not $NoEventLog) {
        $source = "HardwareManagement"
        try {
            if (-not [System.Diagnostics.EventLog]::SourceExists($source)) {
                New-EventLog -LogName Application -Source $source
            }
            if ($status -eq "ok") {
                $entryType = [System.Diagnostics.EventLogEntryType]::Information
                $eventId = 1000
            } else {
                $entryType = [System.Diagnostics.EventLogEntryType]::Error
                $eventId = 1001
            }
            Write-EventLog -LogName Application -Source $source `
                -EntryType $entryType -EventId $eventId -Message $summary
        } catch {
            Write-Warning "Cannot write to the Windows event log: $($_.Exception.Message)"
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($WebhookUrl)) {
        $payload = @{
            text = $summary
            status = $status
            timestamp = $timestamp
            url = $Url
            problems = @($problems)
        } | ConvertTo-Json -Depth 4
        try {
            $body = [System.Text.Encoding]::UTF8.GetBytes($payload)
            Invoke-RestMethod -Uri $WebhookUrl -Method Post `
                -ContentType "application/json; charset=utf-8" -Body $body `
                -TimeoutSec 10 | Out-Null
        } catch {
            Write-Warning "Webhook notification failed: $($_.Exception.Message)"
        }
    }
}

try {
    $stateDirectory = Split-Path -Parent $StateFile
    if (-not [string]::IsNullOrWhiteSpace($stateDirectory) -and -not (Test-Path -LiteralPath $stateDirectory)) {
        New-Item -ItemType Directory -Path $stateDirectory -Force | Out-Null
    }
    $state = @{
        status = $status
        timestamp = $timestamp
        url = $Url
        problems = @($problems)
    } | ConvertTo-Json -Depth 4
    Set-Content -LiteralPath $StateFile -Value $state -Encoding UTF8
} catch {
    Write-Warning "Cannot write health state file: $($_.Exception.Message)"
}

if ($status -eq "ok") {
    exit 0
}
exit 1
