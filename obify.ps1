param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$obifyExe = Join-Path $root ".venv\Scripts\obify.exe"

if (!(Test-Path -LiteralPath $obifyExe)) {
    Write-Host "Obify is not installed yet." -ForegroundColor Yellow
    Write-Host "Run this first:" -ForegroundColor Gray
    Write-Host "  .\setup.ps1" -ForegroundColor Cyan
    exit 1
}

& $obifyExe @Arguments
exit $LASTEXITCODE
