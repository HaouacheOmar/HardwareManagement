#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Installs the three Windows services for HardwareManagement using NSSM.

.DESCRIPTION
    Creates and starts:
      - <Prefix>-Web           : Waitress WSGI server (Django)
      - <Prefix>-CeleryWorker  : Celery worker (pool=solo, Windows compatible)
      - <Prefix>-CeleryBeat    : Celery beat scheduler

    Each service gets its own application log (LOG_FILE_NAME) to avoid
    Windows file-lock issues during rotation.

.PARAMETER ProjectRoot
    Repository root. Defaults to the parent of the deploy folder.

.PARAMETER PythonExe
    Path to python.exe. Defaults to <ProjectRoot>\.venv\Scripts\python.exe.

.PARAMETER Nssm
    Path or command name of nssm.exe (default: nssm).

.PARAMETER ServicePrefix
    Prefix used for Windows service names (default: HardwareManagement).

.PARAMETER ListenAddress
    Waitress bind address (default: 127.0.0.1, only IIS should reach it).

.PARAMETER Port
    Waitress port (default: 8000).

.PARAMETER Threads
    Number of Waitress worker threads (default: 8).

.PARAMETER LogDir
    Folder for NSSM stdout/stderr logs (default: backend\logs).

.PARAMETER Account
    Optional Windows account (e.g. DOMAIN\svc_hardware) to run services.
    Leave empty to use LocalSystem.

.PARAMETER AccountPassword
    Password for -Account.

.PARAMETER Force
    Recreate services if they already exist.

.PARAMETER NoStart
    Install services without starting them.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$PythonExe = "",
    [string]$Nssm = "nssm",
    [string]$ServicePrefix = "HardwareManagement",
    [string]$ListenAddress = "127.0.0.1",
    [int]$Port = 8000,
    [int]$Threads = 8,
    [string]$LogDir = "",
    [string]$Account = "",
    [string]$AccountPassword = "",
    [switch]$Force,
    [switch]$NoStart
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
if (-not (Test-Path -LiteralPath $ProjectRoot)) {
    throw "ProjectRoot not found: $ProjectRoot"
}
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$BackendDir = Join-Path $ProjectRoot "backend"
if (-not (Test-Path -LiteralPath (Join-Path $BackendDir "manage.py"))) {
    throw "backend\manage.py not found under $ProjectRoot"
}

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    $PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
}
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python executable not found: $PythonExe"
}
$PythonExe = (Resolve-Path -LiteralPath $PythonExe).Path

if ([string]::IsNullOrWhiteSpace($LogDir)) {
    $LogDir = Join-Path $BackendDir "logs"
}
if (-not (Test-Path -LiteralPath $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$LogDir = (Resolve-Path -LiteralPath $LogDir).Path

if (Test-Path -LiteralPath $Nssm) {
    $NssmPath = (Resolve-Path -LiteralPath $Nssm).Path
} else {
    $nssmCommand = Get-Command $Nssm -ErrorAction SilentlyContinue
    if ($null -eq $nssmCommand) {
        throw "NSSM not found. Install it or pass -Nssm C:\Tools\nssm\nssm.exe"
    }
    $NssmPath = $nssmCommand.Source
}

& $PythonExe -c "import django, waitress, celery"
if ($LASTEXITCODE -ne 0) {
    throw "Missing Python dependencies in $PythonExe. Run: pip install --require-hashes -r requirements/lock.txt"
}

function Invoke-Nssm {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    & $NssmPath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "nssm $($Arguments -join ' ') failed with exit code $LASTEXITCODE."
    }
}

$webName = "$ServicePrefix-Web"
$workerName = "$ServicePrefix-CeleryWorker"
$beatName = "$ServicePrefix-CeleryBeat"

$services = @(
    @{
        Name = $webName
        DisplayName = "$ServicePrefix Web (Waitress)"
        Description = "HardwareManagement HTTP server (Django + Waitress)"
        Parameters = "-m waitress --listen=$ListenAddress`:$Port --threads=$Threads --channel-timeout=120 config.wsgi:application"
        Env = @(
            "DJANGO_SETTINGS_MODULE=config.settings.prod",
            "LOG_FILE_NAME=web.log",
            "PYTHONUNBUFFERED=1"
        )
        LogPrefix = "web"
    },
    @{
        Name = $workerName
        DisplayName = "$ServicePrefix Celery Worker"
        Description = "HardwareManagement asynchronous tasks (SNMP, PDF)"
        Parameters = "-m celery -A config worker -l info --pool=solo"
        Env = @(
            "DJANGO_SETTINGS_MODULE=config.settings.prod",
            "LOG_FILE_NAME=worker.log",
            "PYTHONUNBUFFERED=1"
        )
        LogPrefix = "worker"
    },
    @{
        Name = $beatName
        DisplayName = "$ServicePrefix Celery Beat"
        Description = "HardwareManagement scheduled tasks (Celery beat)"
        Parameters = "-m celery -A config beat -l info"
        Env = @(
            "DJANGO_SETTINGS_MODULE=config.settings.prod",
            "LOG_FILE_NAME=beat.log",
            "PYTHONUNBUFFERED=1"
        )
        LogPrefix = "beat"
    }
)

foreach ($svc in $services) {
    $name = $svc.Name
    $existing = Get-Service -Name $name -ErrorAction SilentlyContinue
    if ($null -ne $existing) {
        if (-not $Force) {
            throw "Service '$name' already exists. Use -Force to recreate it."
        }
        Write-Host "Removing existing service: $name"
        & $NssmPath stop $name 2>$null | Out-Null
        Start-Sleep -Seconds 2
        & $NssmPath remove $name confirm 2>$null | Out-Null
    }

    Write-Host "Installing service: $name"
    Invoke-Nssm -Arguments @("install", $name, $PythonExe)
    Invoke-Nssm -Arguments @("set", $name, "AppDirectory", $BackendDir)
    Invoke-Nssm -Arguments @("set", $name, "AppParameters", $svc.Parameters)
    Invoke-Nssm -Arguments @("set", $name, "DisplayName", $svc.DisplayName)
    Invoke-Nssm -Arguments @("set", $name, "Description", $svc.Description)
    Invoke-Nssm -Arguments @("set", $name, "Start", "SERVICE_AUTO_START")

    if (-not [string]::IsNullOrWhiteSpace($Account)) {
        Invoke-Nssm -Arguments @("set", $name, "ObjectName", $Account, $AccountPassword)
    }

    $envArgs = @("set", $name, "AppEnvironmentExtra") + $svc.Env
    Invoke-Nssm -Arguments $envArgs

    $stdout = Join-Path $LogDir ($svc.LogPrefix + ".nssm.out.log")
    $stderr = Join-Path $LogDir ($svc.LogPrefix + ".nssm.err.log")
    Invoke-Nssm -Arguments @("set", $name, "AppStdout", $stdout)
    Invoke-Nssm -Arguments @("set", $name, "AppStderr", $stderr)
    Invoke-Nssm -Arguments @("set", $name, "AppRotateFiles", "1")
    Invoke-Nssm -Arguments @("set", $name, "AppRotateOnline", "1")
    Invoke-Nssm -Arguments @("set", $name, "AppRotateBytes", "10485760")
    Invoke-Nssm -Arguments @("set", $name, "AppRotateSeconds", "86400")
    Invoke-Nssm -Arguments @("set", $name, "AppExit", "Default", "Restart")
    Invoke-Nssm -Arguments @("set", $name, "AppRestartDelay", "5000")
    Invoke-Nssm -Arguments @("set", $name, "AppThrottle", "5000")
}

if (-not $NoStart) {
    foreach ($svc in $services) {
        Write-Host "Starting service: $($svc.Name)"
        Invoke-Nssm -Arguments @("start", $svc.Name)
    }
}

Write-Host ""
Write-Host "Services installed under prefix '$ServicePrefix'."
Write-Host "Logs folder: $LogDir"
Write-Host "Check status: Get-Service $webName, $workerName, $beatName"
Write-Host "Check health: Invoke-WebRequest https://<host>/healthz/"
