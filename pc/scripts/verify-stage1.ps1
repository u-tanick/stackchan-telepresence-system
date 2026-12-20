<#
.SYNOPSIS
    Run Stage 1 automated hardware verification (servo, camera, expressions, LED, video, dance).
.EXAMPLE
    .\scripts\verify-stage1.ps1
    .\scripts\verify-stage1.ps1 -Port COM3 -VirtualCam
#>
[CmdletBinding()]
param(
    [string]$Port = '',
    [int]$CameraFps = 8,
    [int]$CameraQuality = 70,
    [switch]$VirtualCam,
    [switch]$DebugLog,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$cliArgs = @()
if ($DebugLog) { $cliArgs += '--debug' }
$cliArgs += @('verify-stage1', '--camera-fps', "$CameraFps", '--camera-quality', "$CameraQuality")
if ($Port) { $cliArgs += @('--port', $Port) }
if ($VirtualCam) { $cliArgs += '--virtual-cam' }
if ($ExtraArgs) { $cliArgs += $ExtraArgs }

Invoke-TelepresenceCli -CliArgs $cliArgs
