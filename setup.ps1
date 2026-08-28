[CmdletBinding()]
param(
    [switch]$Upgrade,
    [ValidateSet("runtime", "dev")]
    [string]$Profile = "dev"
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPath = Join-Path $projectRoot ".venv"
$venvPython = Join-Path $venvPath "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    $bootstrapPython = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $bootstrapPython) {
        throw "Python 3.10 or newer is required. Install it, then rerun .\\setup.ps1."
    }

    & $bootstrapPython.Source -m venv $venvPath
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to create $venvPath."
    }
}

$pythonVersion = & $venvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) {
    throw "Unable to run $venvPython."
}
if ([version]$pythonVersion -lt [version]"3.10") {
    throw "Obify requires Python 3.10 or newer; found Python $pythonVersion in .venv."
}

# Torch currently requires setuptools < 82. Keeping the build tool in this compatible range
# avoids an otherwise confusing `pip check` failure after a routine environment refresh.
& $venvPython -m pip install --upgrade "pip" "setuptools>=68,<82" "wheel"
if ($LASTEXITCODE -ne 0) {
    throw "Unable to update the Python packaging tools."
}

$installTarget = if ($Profile -eq "dev") { ".[dev]" } else { "." }
$installArgs = @("-m", "pip", "install", "--editable", $installTarget)
if ($Upgrade) {
    $installArgs += "--upgrade"
}

Push-Location $projectRoot
try {
    & $venvPython @installArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to install Obify dependencies."
    }

    & $venvPython -m pip check
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency validation failed."
    }
}
finally {
    Pop-Location
}

Write-Host "Obify is ready in .venv (Python $pythonVersion, profile: $Profile)."
Write-Host "Run: .\\obify.ps1 --help"
if (-not $Upgrade) {
    Write-Host "To refresh installed packages within their declared version ranges: .\\setup.ps1 -Upgrade"
}
