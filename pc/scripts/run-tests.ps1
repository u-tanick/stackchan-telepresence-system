<#
.SYNOPSIS
    Run PC unit test suite (pytest -v).
.EXAMPLE
    .\scripts\run-tests.ps1
    .\scripts\run-tests.ps1 -k discord
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$PytestArgs
)

. (Join-Path $PSScriptRoot '_common.ps1')

$pcDir = Get-TelepresencePcDir
$pytest = Join-Path $pcDir '.venv\Scripts\pytest.exe'
if (-not (Test-Path -LiteralPath $pytest)) {
    throw "pytest not found at '$pytest'. Install dev dependencies in '$pcDir' first."
}

Push-Location $pcDir
try {
    [string[]]$argsToRun = if ($PytestArgs -and $PytestArgs.Count -gt 0) { @($PytestArgs) } else { @('-v') }
    Write-Host "[telepresence] pytest $($argsToRun -join ' ')" -ForegroundColor Cyan
    & $pytest @argsToRun
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
