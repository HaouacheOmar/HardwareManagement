#Requires -RunAsAdministrator
#Requires -Version 5.1
<#
.SYNOPSIS
    Registers the Windows scheduled tasks for backups and health monitoring.

.DESCRIPTION
    Creates or updates three scheduled tasks:
      - <Prefix>-BackupSQL    : daily SQL Server backup + verification
      - <Prefix>-BackupMedia  : daily backend\media zip archive
      - <Prefix>-HealthCheck  : periodic /healthz/ + services check

    Without -Account, tasks run as SYSTEM. In production, prefer the same
    dedicated service account used by the NSSM services so it can read .env
    and report failures consistently.

.PARAMETER ProjectRoot
    Repository root. Defaults to the parent of the deploy folder.

.PARAMETER BackupDir
    Root backup folder. Default: <ProjectRoot>\backups.

.PARAMETER SqlBackupDir
    SQL backup folder. Default: <BackupDir>\sqlserver.

.PARAMETER MediaBackupDir
    Media archive folder. Default: <BackupDir>\media.

.PARAMETER ServicePrefix
    Windows service and task name prefix (default: HardwareManagement).

.PARAMETER SqlCmd
    Path or name of sqlcmd.exe (default: sqlcmd).

.PARAMETER RetentionDays
    Backup retention in days (default: 14).

.PARAMETER BackupTime
    Daily SQL backup time, HH:mm (default: 01:30).

.PARAMETER MediaBackupTime
    Daily media backup time, HH:mm (default: 02:30).

.PARAMETER HealthIntervalMinutes
    Health check interval in minutes (default: 5).

.PARAMETER HealthUrl
    URL checked by the health task (default: http://127.0.0.1:8000/healthz/).

.PARAMETER HealthInsecure
    Skip TLS certificate validation (self-signed certificate when using IIS HTTPS).

.PARAMETER AlertWebhookUrl
    Optional webhook URL (Teams/Slack/generic) called on state change.

.PARAMETER Account
    Optional run-as account (e.g. DOMAIN\svc_hardware). Default: SYSTEM.

.PARAMETER AccountPassword
    Password for -Account.

.PARAMETER TrustServerCertificate
    Forwarded to backup-sqlserver.ps1 (sqlcmd -C).

.PARAMETER CompressBackup
    Forwarded to backup-sqlserver.ps1 (WITH COMPRESSION).

.PARAMETER SkipBackupTasks
    Do not register the SQL/media backup tasks.

.PARAMETER SkipHealthTask
    Do not register the health check task.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$BackupDir = "",
    [string]$SqlBackupDir = "",
    [string]$MediaBackupDir = "",
    [string]$ServicePrefix = "HardwareManagement",
    [string]$SqlCmd = "sqlcmd",
    [int]$RetentionDays = 14,
    [string]$BackupTime = "01:30",
    [string]$MediaBackupTime = "02:30",
    [int]$HealthIntervalMinutes = 5,
    [string]$HealthUrl = "http://127.0.0.1:8000/healthz/",
    [switch]$HealthInsecure,
    [string]$AlertWebhookUrl = "",
    [string]$Account = "",
    [string]$AccountPassword = "",
    [switch]$TrustServerCertificate,
    [switch]$CompressBackup,
    [switch]$SkipBackupTasks,
    [switch]$SkipHealthTask
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function ConvertTo-TaskTime {
    param([string]$Text)
    $parsed = [datetime]::MinValue
    $formats = [string[]]@("HH:mm", "H:mm")
    $ok = [datetime]::TryParseExact(
        $Text,
        $formats,
        [System.Globalization.CultureInfo]::InvariantCulture,
        [System.Globalization.DateTimeStyles]::None,
        [ref]$parsed
    )
    if (-not $ok) {
        throw "Invalid time '$Text' (expected HH:mm)."
    }
    return (Get-Date).Date.Add($parsed.TimeOfDay)
}

function Register-HardwareTask {
    param(
        [string]$Name,
        [string]$Description,
        [string]$Arguments,
        $Trigger,
        $Settings
    )
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument $Arguments -WorkingDirectory $ProjectRoot
    if ([string]::IsNullOrWhiteSpace($Account)) {
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" `
            -LogonType ServiceAccount -RunLevel Highest
        Register-ScheduledTask -TaskName $Name -Description $Description `
            -Action $action -Trigger $Trigger -Settings $Settings `
            -Principal $principal -Force | Out-Null
    } else {
        if ([string]::IsNullOrWhiteSpace($AccountPassword)) {
            throw "AccountPassword is required when Account is specified."
        }
        Register-ScheduledTask -TaskName $Name -Description $Description `
            -Action $action -Trigger $Trigger -Settings $Settings `
            -User $Account -Password $AccountPassword -RunLevel Highest -Force | Out-Null
    }
}

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
if (-not (Test-Path -LiteralPath $ProjectRoot)) {
    throw "ProjectRoot not found: $ProjectRoot"
}
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot "backups"
}
if ([string]::IsNullOrWhiteSpace($SqlBackupDir)) {
    $SqlBackupDir = Join-Path $BackupDir "sqlserver"
}
if ([string]::IsNullOrWhiteSpace($MediaBackupDir)) {
    $MediaBackupDir = Join-Path $BackupDir "media"
}
if ($RetentionDays -lt 0) {
    throw "RetentionDays must be zero or positive."
}
if ($HealthIntervalMinutes -lt 1) {
    throw "HealthIntervalMinutes must be at least 1."
}

$backupSqlScript = Join-Path $PSScriptRoot "backup-sqlserver.ps1"
$backupMediaScript = Join-Path $PSScriptRoot "backup-media.ps1"
$healthScript = Join-Path $PSScriptRoot "healthcheck.ps1"

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 5) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

if (-not $SkipBackupTasks) {
    foreach ($required in @($backupSqlScript, $backupMediaScript)) {
        if (-not (Test-Path -LiteralPath $required)) {
            throw "Script not found: $required"
        }
    }

    $sqlArguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backupSqlScript`" " +
        "-ProjectRoot `"$ProjectRoot`" -BackupDir `"$SqlBackupDir`" " +
        "-RetentionDays $RetentionDays -SqlCmd `"$SqlCmd`""
    if ($TrustServerCertificate) {
        $sqlArguments += " -TrustServerCertificate"
    }
    if ($CompressBackup) {
        $sqlArguments += " -Compress"
    }

    $sqlTrigger = New-ScheduledTaskTrigger -Daily -At (ConvertTo-TaskTime $BackupTime)
    $sqlName = "$ServicePrefix-BackupSQL"
    Register-HardwareTask -Name $sqlName `
        -Description "HardwareManagement SQL Server backup" `
        -Arguments $sqlArguments -Trigger $sqlTrigger -Settings $settings
    Write-Host "Registered task: $sqlName"

    $mediaArguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backupMediaScript`" " +
        "-ProjectRoot `"$ProjectRoot`" -BackupDir `"$MediaBackupDir`" " +
        "-RetentionDays $RetentionDays"
    $mediaTrigger = New-ScheduledTaskTrigger -Daily -At (ConvertTo-TaskTime $MediaBackupTime)
    $mediaName = "$ServicePrefix-BackupMedia"
    Register-HardwareTask -Name $mediaName `
        -Description "HardwareManagement media archive backup" `
        -Arguments $mediaArguments -Trigger $mediaTrigger -Settings $settings
    Write-Host "Registered task: $mediaName"
}

if (-not $SkipHealthTask) {
    if (-not (Test-Path -LiteralPath $healthScript)) {
        throw "Script not found: $healthScript"
    }

    $healthArguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$healthScript`" " +
        "-Url `"$HealthUrl`" -ServicePrefix `"$ServicePrefix`""
    if ($HealthInsecure) {
        $healthArguments += " -Insecure"
    }
    if (-not [string]::IsNullOrWhiteSpace($AlertWebhookUrl)) {
        $healthArguments += " -WebhookUrl `"$AlertWebhookUrl`""
    }

    $healthTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes $HealthIntervalMinutes)
    $healthName = "$ServicePrefix-HealthCheck"
    Register-HardwareTask -Name $healthName `
        -Description "HardwareManagement /healthz/ and Windows services monitor" `
        -Arguments $healthArguments -Trigger $healthTrigger -Settings $settings
    Write-Host "Registered task: $healthName"
}

Write-Host ""
Write-Host "Scheduled tasks registered under prefix '$ServicePrefix'."
Write-Host "Check tasks: Get-ScheduledTask -TaskName '$ServicePrefix-*'"
