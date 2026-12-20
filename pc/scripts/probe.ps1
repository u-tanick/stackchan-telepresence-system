<#
.SYNOPSIS
    Handshake with CoreS3 and display hardware status (board, camera, servo, battery).
.EXAMPLE
    .\scripts\probe.ps1
    .\scripts\probe.ps1 -Port COM3
#>
[CmdletBinding()]
param(
    [string]$Port = '',
    [switch]$DebugLog,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$cliArgs = @()
if ($DebugLog) { $cliArgs += '--debug' }
$cliArgs += 'probe'
if ($Port) { $cliArgs += @('--port', $Port) }
if ($ExtraArgs) { $cliArgs += $ExtraArgs }

Invoke-TelepresenceCli -CliArgs $cliArgs
