<#
.SYNOPSIS
    Start Stage 2 Discord Bot + Telepresence Bridge (default: screen capture mode).
.EXAMPLE
    .\scripts\start-discord.ps1
    .\scripts\start-discord.ps1 -Port COM3 -VideoSource screen
    .\scripts\start-discord.ps1 -VideoSource testcard -NoVirtualCam
#>
[CmdletBinding()]
param(
    [string]$Port = '',
    [ValidateSet('screen', 'testcard', 'webcam')]
    [string]$VideoSource = 'screen',
    [string]$EnvFile = '.env',
    [string]$RegionFile = '',
    [int]$CameraFps = 8,
    [int]$CameraQuality = 70,
    [switch]$NoVirtualCam,
    [switch]$DebugLog,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$pcDir = Get-TelepresencePcDir
$envPath = if ([System.IO.Path]::IsPathRooted($EnvFile)) { $EnvFile } else { Join-Path $pcDir $EnvFile }
if (-not (Test-Path -LiteralPath $envPath)) {
    Write-Warning "Env file not found: $envPath"
    Write-Host "Copy pc\.env.example to pc\.env and set DISCORD_BOT_TOKEN before launching." -ForegroundColor Yellow
}

$cliArgs = @()
if ($DebugLog) { $cliArgs += '--debug' }
$cliArgs += @('discord', '--video-source', $VideoSource, '--env-file', $EnvFile, '--camera-fps', "$CameraFps", '--camera-quality', "$CameraQuality")
if ($Port) { $cliArgs += @('--port', $Port) }
if ($RegionFile) { $cliArgs += @('--region-file', $RegionFile) }
if ($NoVirtualCam) { $cliArgs += '--no-virtual-cam' }
if ($ExtraArgs) { $cliArgs += $ExtraArgs }

Invoke-TelepresenceCli -CliArgs $cliArgs
