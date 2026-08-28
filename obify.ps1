[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvCli = Join-Path $projectRoot ".venv\Scripts\obify.exe"

if (-not (Test-Path -LiteralPath $venvCli)) {
    throw "Obify is not set up. Run .\\setup.ps1 first."
}

Push-Location $projectRoot
try {
    & $venvCli @Arguments
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
