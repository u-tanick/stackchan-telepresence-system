# Shared helper for Stack-chan Telepresence PowerShell launch scripts.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-TelepresencePcDir {
    return (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
}

function Get-TelepresencePython {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PcDir
    )
    $venvPy = Join-Path $PcDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPy)) {
        throw "Python venv not found at '$venvPy'. Run 'python -m venv .venv' and 'pip install -e .' in '$PcDir' first."
    }
    return $venvPy
}

function Invoke-TelepresenceCli {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$CliArgs
    )
    $pcDir = Get-TelepresencePcDir
    $py = Get-TelepresencePython -PcDir $pcDir
    Push-Location $pcDir
    try {
        [string[]]$argList = @($CliArgs)
        Write-Host "[telepresence] python -m telepresence $($argList -join ' ')" -ForegroundColor Cyan
        & $py -m telepresence @argList
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}
