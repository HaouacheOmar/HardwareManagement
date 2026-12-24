#Requires -Version 5.1
<#
.SYNOPSIS
    Archives the HardwareManagement media folder (PDF/HTML slips, uploads).

.DESCRIPTION
    Creates a timestamped zip archive of backend\media and removes archives
    older than RetentionDays. The backup folder contains nominative documents
    and must be protected with restrictive NTFS permissions.

.PARAMETER ProjectRoot
    Repository root. Defaults to the parent of the deploy folder.

.PARAMETER MediaDir
    Folder to archive. Default: <ProjectRoot>\backend\media.

.PARAMETER BackupDir
    Backup folder. Default: <ProjectRoot>\backups\media.

.PARAMETER RetentionDays
    Number of days to keep media_*.zip archives (default: 14, 0 disables pruning).
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$MediaDir = "",
    [string]$BackupDir = "",
    [int]$RetentionDays = 14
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

if ([string]::IsNullOrWhiteSpace($MediaDir)) {
    $MediaDir = Join-Path $ProjectRoot "backend\media"
}
if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot "backups\media"
}
if (-not (Test-Path -LiteralPath $MediaDir)) {
    throw "Media folder not found: $MediaDir"
}
$MediaDir = (Resolve-Path -LiteralPath $MediaDir).Path
if ($RetentionDays -lt 0) {
    throw "RetentionDays must be zero or positive."
}

if (-not (Test-Path -LiteralPath $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
}
$BackupDir = (Resolve-Path -LiteralPath $BackupDir).Path

Add-Type -AssemblyName System.IO.Compression.FileSystem

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$zipPath = Join-Path $BackupDir ("media_{0}.zip" -f $timestamp)
$tempZip = $zipPath + ".tmp"

Write-Host "Archiving $MediaDir to $zipPath ..."
try {
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $MediaDir,
        $tempZip,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )
    Move-Item -LiteralPath $tempZip -Destination $zipPath -Force
} catch {
    if (Test-Path -LiteralPath $tempZip) {
        Remove-Item -LiteralPath $tempZip -Force -ErrorAction SilentlyContinue
    }
    throw
}

$file = Get-Item -LiteralPath $zipPath
if ($file.Length -le 0) {
    throw "Media archive is empty: $zipPath"
}
Write-Host ("Media archive created: {0} ({1:N2} MB)" -f $file.FullName, ($file.Length / 1MB))

if ($RetentionDays -gt 0) {
    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    $oldArchives = Get-ChildItem -LiteralPath $BackupDir -Filter "media_*.zip" -File -ErrorAction SilentlyContinue
    foreach ($old in @($oldArchives)) {
        if ($null -ne $old -and $old.LastWriteTime -lt $cutoff) {
            Remove-Item -LiteralPath $old.FullName -Force
            Write-Host "Removed expired archive: $($old.FullName)"
        }
    }
}
