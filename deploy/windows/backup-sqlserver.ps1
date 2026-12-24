#Requires -Version 5.1
<#
.SYNOPSIS
    Backs up the HardwareManagement SQL Server database and verifies the backup.

.DESCRIPTION
    Connection settings default to the MSSQL_* environment variables or the
    project .env file. The script runs BACKUP DATABASE ... WITH CHECKSUM, then
    RESTORE VERIFYONLY, and finally removes .bak files older than RetentionDays.

    The backup folder must be writable by the scheduled task account and
    should live on a separate volume or share from the database files.

.PARAMETER ProjectRoot
    Repository root. Defaults to the parent of the deploy folder.

.PARAMETER Server
    SQL Server instance (e.g. .\SQLEXPRESS). Default: MSSQL_HOST.

.PARAMETER Database
    Database name. Default: MSSQL_DB.

.PARAMETER Username
    SQL login. Empty means Windows authentication (sqlcmd -E).
    Default: MSSQL_USER.

.PARAMETER Password
    SQL password. Default: MSSQL_PASSWORD. Passed through SQLCMDPASSWORD
    instead of the command line.

.PARAMETER BackupDir
    Backup folder. Default: <ProjectRoot>\backups\sqlserver.

.PARAMETER RetentionDays
    Number of days to keep .bak files (default: 14, 0 disables pruning).

.PARAMETER SqlCmd
    Path or name of sqlcmd.exe (default: sqlcmd).

.PARAMETER TrustServerCertificate
    Adds -C to sqlcmd (self-signed SQL Server TLS certificate).

.PARAMETER Compress
    Adds WITH COMPRESSION (when supported by the SQL Server edition).
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$Server = "",
    [string]$Database = "",
    [string]$Username = "",
    [string]$Password = "",
    [string]$BackupDir = "",
    [int]$RetentionDays = 14,
    [string]$SqlCmd = "sqlcmd",
    [switch]$TrustServerCertificate,
    [switch]$Compress
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-DotEnv {
    param([string]$Path)
    $values = @{}
    if (-not (Test-Path -LiteralPath $Path)) {
        return $values
    }
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $trimmed = $line.Trim()
        if ($trimmed.Length -eq 0 -or $trimmed.StartsWith("#")) {
            continue
        }
        $index = $trimmed.IndexOf("=")
        if ($index -lt 1) {
            continue
        }
        $key = $trimmed.Substring(0, $index).Trim()
        $value = $trimmed.Substring($index + 1).Trim()
        if ($value.Length -ge 2) {
            $first = $value.Substring(0, 1)
            $last = $value.Substring($value.Length - 1, 1)
            if (($first -eq '"' -and $last -eq '"') -or ($first -eq "'" -and $last -eq "'")) {
                $value = $value.Substring(1, $value.Length - 2)
            }
        }
        $values[$key] = $value
    }
    return $values
}

function Resolve-Setting {
    param(
        [string]$Name,
        [hashtable]$DotEnv,
        [string]$Default = ""
    )
    $fromProcess = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($fromProcess)) {
        return $fromProcess
    }
    if ($DotEnv.ContainsKey($Name) -and -not [string]::IsNullOrWhiteSpace([string]$DotEnv[$Name])) {
        return [string]$DotEnv[$Name]
    }
    return $Default
}

function ConvertTo-SqlIdentifier {
    param([string]$Value)
    return "[" + $Value.Replace("]", "]]") + "]"
}

function ConvertTo-SqlLiteral {
    param([string]$Value)
    return "'" + $Value.Replace("'", "''") + "'"
}

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
if (-not (Test-Path -LiteralPath $ProjectRoot)) {
    throw "ProjectRoot not found: $ProjectRoot"
}
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path

$dotEnv = Get-DotEnv (Join-Path $ProjectRoot ".env")
$backendDotEnv = Get-DotEnv (Join-Path $ProjectRoot "backend\.env")
foreach ($key in $backendDotEnv.Keys) {
    $dotEnv[$key] = $backendDotEnv[$key]
}

if ([string]::IsNullOrWhiteSpace($Server)) {
    $Server = Resolve-Setting -Name "MSSQL_HOST" -DotEnv $dotEnv
}
if ([string]::IsNullOrWhiteSpace($Database)) {
    $Database = Resolve-Setting -Name "MSSQL_DB" -DotEnv $dotEnv
}
if ([string]::IsNullOrWhiteSpace($Username)) {
    $Username = Resolve-Setting -Name "MSSQL_USER" -DotEnv $dotEnv
}
if ([string]::IsNullOrWhiteSpace($Password)) {
    $Password = Resolve-Setting -Name "MSSQL_PASSWORD" -DotEnv $dotEnv
}
if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot "backups\sqlserver"
}

if ([string]::IsNullOrWhiteSpace($Server)) {
    throw "SQL Server host is not set (parameter -Server or MSSQL_HOST)."
}
if ([string]::IsNullOrWhiteSpace($Database)) {
    throw "Database name is not set (parameter -Database or MSSQL_DB)."
}
if (-not [string]::IsNullOrWhiteSpace($Username) -and [string]::IsNullOrWhiteSpace($Password)) {
    throw "SQL password is required when a SQL username is configured (MSSQL_PASSWORD)."
}
if ($RetentionDays -lt 0) {
    throw "RetentionDays must be zero or positive."
}

if (-not (Test-Path -LiteralPath $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
}
$BackupDir = (Resolve-Path -LiteralPath $BackupDir).Path

if (Test-Path -LiteralPath $SqlCmd) {
    $sqlCmdPath = (Resolve-Path -LiteralPath $SqlCmd).Path
} else {
    $command = Get-Command $SqlCmd -ErrorAction SilentlyContinue
    if ($null -eq $command) {
        throw "sqlcmd not found. Install SQL Server command-line tools or pass -SqlCmd."
    }
    $sqlCmdPath = $command.Source
}

function Invoke-SqlQuery {
    param(
        [string]$Query,
        [string]$DatabaseName = "master"
    )
    $arguments = @("-S", $Server, "-d", $DatabaseName, "-b", "-Q", $Query)
    if (-not [string]::IsNullOrWhiteSpace($Username)) {
        $arguments += @("-U", $Username)
    } else {
        $arguments += "-E"
    }
    if ($TrustServerCertificate) {
        $arguments += "-C"
    }

    $previousPassword = $env:SQLCMDPASSWORD
    try {
        if (-not [string]::IsNullOrWhiteSpace($Username)) {
            $env:SQLCMDPASSWORD = $Password
        }
        & $sqlCmdPath @arguments
        if ($LASTEXITCODE -ne 0) {
            throw "sqlcmd failed with exit code $LASTEXITCODE."
        }
    } finally {
        if ($null -eq $previousPassword) {
            Remove-Item Env:SQLCMDPASSWORD -ErrorAction SilentlyContinue
        } else {
            $env:SQLCMDPASSWORD = $previousPassword
        }
    }
}

$safeDb = $Database -replace "[^A-Za-z0-9_-]", "_"
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backupFile = Join-Path $BackupDir ("{0}_{1}.bak" -f $safeDb, $timestamp)

$withParts = @(
    "INIT",
    "CHECKSUM",
    "STATS = 10",
    ("NAME = N" + (ConvertTo-SqlLiteral ("Backup {0} {1}" -f $Database, $timestamp)))
)
if ($Compress) {
    $withParts += "COMPRESSION"
}

$backupQuery = "BACKUP DATABASE {0} TO DISK = N{1} WITH {2};" -f `
    (ConvertTo-SqlIdentifier $Database),
    (ConvertTo-SqlLiteral $backupFile),
    ($withParts -join ", ")

Write-Host "Backing up [$Database] on [$Server] to $backupFile ..."
Invoke-SqlQuery -Query $backupQuery -DatabaseName "master"

if (-not (Test-Path -LiteralPath $backupFile)) {
    throw "Backup file was not created: $backupFile"
}
$file = Get-Item -LiteralPath $backupFile
if ($file.Length -le 0) {
    throw "Backup file is empty: $backupFile"
}

Write-Host "Verifying backup (RESTORE VERIFYONLY) ..."
$verifyQuery = "RESTORE VERIFYONLY FROM DISK = N{0} WITH CHECKSUM;" -f `
    (ConvertTo-SqlLiteral $backupFile)
Invoke-SqlQuery -Query $verifyQuery -DatabaseName "master"

Write-Host ("Backup verified: {0} ({1:N2} MB)" -f $file.FullName, ($file.Length / 1MB))

if ($RetentionDays -gt 0) {
    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    $oldBackups = Get-ChildItem -LiteralPath $BackupDir -Filter ($safeDb + "_*.bak") -File -ErrorAction SilentlyContinue
    foreach ($old in @($oldBackups)) {
        if ($null -ne $old -and $old.LastWriteTime -lt $cutoff) {
            Remove-Item -LiteralPath $old.FullName -Force
            Write-Host "Removed expired backup: $($old.FullName)"
        }
    }
}
