#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Prepares IIS/ARR for HardwareManagement and deploys web.config.

.DESCRIPTION
    - Enables ARR reverse proxy and preserves the original Host header.
    - Allows the HTTP_X_FORWARDED_PROTO server variable used by web.config.
    - Copies deploy\windows\web.config to the IIS site physical path
      (default: <ProjectRoot>\backend).

    Prerequisites: IIS role, URL Rewrite 2.x, Application Request Routing 3.x.
    The IIS site itself (HTTPS binding + certificate, physical path backend)
    must be created separately; see deploy\windows\README.md.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$SitePath = "",
    [string]$WebConfigSource = ""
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

if ([string]::IsNullOrWhiteSpace($SitePath)) {
    $SitePath = Join-Path $ProjectRoot "backend"
}
if (-not (Test-Path -LiteralPath $SitePath)) {
    throw "SitePath not found: $SitePath"
}
$SitePath = (Resolve-Path -LiteralPath $SitePath).Path

if ([string]::IsNullOrWhiteSpace($WebConfigSource)) {
    $WebConfigSource = Join-Path $PSScriptRoot "web.config"
}
if (-not (Test-Path -LiteralPath $WebConfigSource)) {
    throw "web.config source not found: $WebConfigSource"
}

$AppCmd = Join-Path $env:windir "System32\inetsrv\appcmd.exe"
if (-not (Test-Path -LiteralPath $AppCmd)) {
    throw "appcmd.exe not found. Install the IIS Web Server role first."
}

function Invoke-AppCmd {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    $output = & $AppCmd @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $text = ($output | Out-String).Trim()
        throw "appcmd $($Arguments -join ' ') failed (exit $code): $text"
    }
}

# 1. Enable ARR reverse proxy and preserve the client Host header.
#    URL Rewrite/ARR must be installed, otherwise this section does not exist.
Invoke-AppCmd -Arguments @(
    "set", "config", "-section:system.webServer/proxy",
    "/enabled:True", "/preserveHostHeader:True", "/commit:apphost"
)

# 2. Allow HTTP_X_FORWARDED_PROTO to be set by the rewrite rule in web.config.
$allowed = & $AppCmd set config `
    -section:system.webServer/rewrite/allowedServerVariables `
    /+"[name='HTTP_X_FORWARDED_PROTO']" /commit:apphost 2>&1
if ($LASTEXITCODE -ne 0) {
    $text = ($allowed | Out-String)
    if ($text -notmatch "0x800700b7|already exists|existe d.j.|183") {
        throw "Failed to allow HTTP_X_FORWARDED_PROTO: $($text.Trim())"
    }
}

# 3. Deploy web.config into the site physical path (with backup if different).
$destination = Join-Path $SitePath "web.config"
if (Test-Path -LiteralPath $destination) {
    $oldContent = Get-Content -LiteralPath $destination -Raw -Encoding UTF8
    $newContent = Get-Content -LiteralPath $WebConfigSource -Raw -Encoding UTF8
    if ($oldContent -ne $newContent) {
        $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
        $backup = Join-Path $SitePath ("web.config.bak-" + $stamp)
        Copy-Item -LiteralPath $destination -Destination $backup
        Write-Host "Existing web.config backed up to: $backup"
    }
}
Copy-Item -LiteralPath $WebConfigSource -Destination $destination -Force

Write-Host "ARR proxy enabled with preserveHostHeader=True."
Write-Host "HTTP_X_FORWARDED_PROTO allowed at server level."
Write-Host "web.config deployed to: $destination"
Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Point the IIS site physical path to: $SitePath"
Write-Host "  2. Bind HTTPS (443) with a valid certificate and HTTP (80) for redirect"
Write-Host "  3. Grant read access on $SitePath\media to the IIS app pool identity"
Write-Host "  4. Test: Invoke-WebRequest https://<host>/healthz/"
