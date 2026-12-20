<#
.SYNOPSIS
    Start Stage 1 interactive local GUI (no Discord required).
.EXAMPLE
    .\scripts\start-local-gui.ps1
    .\scripts\start-local-gui.ps1 -Port COM3 -VideoSource screen
    .\scripts\start-local-gui.ps1 -SyntheticAudio -NoVirtualCam
#>
[CmdletBinding()]
param(
    [string]$Port = '',
    [ValidateSet('testcard', 'screen', 'webcam')]
    [string]$VideoSource = 'testcard',
    [string]$RegionFile = 'capture_region.json',
    [int]$CameraFps = 8,
    [int]$CameraQuality = 70,
    [switch]$SyntheticAudio,
    [switch]$NoVirtualCam,
    [switch]$DebugLog,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$cliArgs = @()
if ($DebugLog) { $cliArgs += '--debug' }
$cliArgs += @('local', '--video-source', $VideoSource, '--region-file', $RegionFile, '--camera-fps', "$CameraFps", '--camera-quality', "$CameraQuality")
if ($Port) { $cliArgs += @('--port', $Port) }
if ($SyntheticAudio) { $cliArgs += '--synthetic-audio' }
if ($NoVirtualCam) { $cliArgs += '--no-virtual-cam' }
if ($ExtraArgs) { $cliArgs += $ExtraArgs }

Invoke-TelepresenceCli -CliArgs $cliArgs
