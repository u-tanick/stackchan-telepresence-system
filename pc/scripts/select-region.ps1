<#
.SYNOPSIS
    Select the PC screen region captured for Video / VideoPrivacy modes.
.EXAMPLE
    .\scripts\select-region.ps1
    .\scripts\select-region.ps1 -Monitor 2
#>
[CmdletBinding()]
param(
    [int]$Monitor = 1,
    [string]$Output = 'capture_region.json',
    [switch]$DebugLog,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$cliArgs = @()
if ($DebugLog) { $cliArgs += '--debug' }
$cliArgs += @('select-region', '--monitor', "$Monitor", '--output', $Output)
if ($ExtraArgs) { $cliArgs += $ExtraArgs }

Invoke-TelepresenceCli -CliArgs $cliArgs
