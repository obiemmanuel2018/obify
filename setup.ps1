param(
    [string]$ContentRoot = "",
    [switch]$Motion,
    [switch]$Gpu,
    [switch]$SkipOptional,
    [switch]$ForceSettings
)

$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "    OK  $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "    !!  $Message" -ForegroundColor Yellow
}

function Write-Plain {
    param([string]$Message)
    Write-Host "    $Message"
}

function Resolve-Python {
    $candidates = @(
        @{ Command = "py"; Args = @("-3.11") },
        @{ Command = "py"; Args = @("-3") },
        @{ Command = "python"; Args = @() }
    )
    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Command -ErrorAction SilentlyContinue
        if ($null -eq $command) {
            continue
        }
        try {
            $version = & $candidate.Command @($candidate.Args + @("-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")) 2>$null
            if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]"3.10") {
                return @{
                    Command = $candidate.Command
                    Args = $candidate.Args
                    Version = $version
                }
            }
        }
        catch {
            continue
        }
    }
    throw "Python 3.10 or newer was not found. Install Python from https://www.python.org/downloads/ and run this setup again."
}

function Invoke-Checked {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$FailureMessage
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw $FailureMessage
    }
}

function Ensure-Settings {
    param([string]$Root)

    $settingsDir = Join-Path $env:USERPROFILE ".config\obify"
    $settingsPath = Join-Path $settingsDir "settings.yaml"
    $examplePath = Join-Path $Root "config\settings.example.yaml"

    if (!(Test-Path -LiteralPath $settingsDir)) {
        New-Item -ItemType Directory -Path $settingsDir | Out-Null
    }

    if ((Test-Path -LiteralPath $settingsPath) -and !$ForceSettings) {
        Write-Ok "Private settings already exist: $settingsPath"
        return $settingsPath
    }

    if (!(Test-Path -LiteralPath $examplePath)) {
        throw "Could not find example settings at $examplePath"
    }

    Copy-Item -LiteralPath $examplePath -Destination $settingsPath -Force
    if ($ContentRoot.Trim()) {
        $safeRoot = $ContentRoot.Replace("\", "/")
        $text = Get-Content -LiteralPath $settingsPath -Raw
        if ($text -match "(?m)^# content_root:") {
            $text = $text -replace "(?m)^# content_root:.*$", "content_root: $safeRoot"
        }
        else {
            $text = "content_root: $safeRoot`r`n" + $text
        }
        Set-Content -LiteralPath $settingsPath -Value $text -Encoding UTF8
    }
    Write-Ok "Created private settings: $settingsPath"
    return $settingsPath
}

function Ensure-DepthRuntime {
    param([string]$Root)

    $depthVenv = Join-Path $Root ".da3-venv"
    $depthPython = Join-Path $depthVenv "Scripts\python.exe"

    Write-Step "Setting up optional motion tools"

    if (!(Test-Path -LiteralPath $depthPython)) {
        $python = Resolve-Python
        Write-Plain "Creating separate depth runtime at .da3-venv"
        & $python.Command @($python.Args + @("-m", "venv", $depthVenv))
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create .da3-venv."
        }
    }
    else {
        Write-Ok "Depth runtime already exists: .da3-venv"
    }

    Invoke-Checked $depthPython @("-m", "ensurepip", "--upgrade") "Could not enable pip in .da3-venv."
    Invoke-Checked $depthPython @("-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel") "Could not update pip in .da3-venv."
    Invoke-Checked $depthPython @("-m", "pip", "install", "depthflow") "Could not install DepthFlow."

    if ($Gpu) {
        Write-Warn "GPU support downloads a very large PyTorch package. This can take a long time."
        Invoke-Checked $depthPython @(
            "-m", "pip", "install", "--upgrade", "--force-reinstall",
            "torch", "torchvision",
            "--index-url", "https://download.pytorch.org/whl/cu126",
            "--timeout", "1000",
            "--retries", "10"
        ) "Could not install CUDA PyTorch. You can still use CPU motion or try again later."
        Invoke-Checked $depthPython @("-m", "pip", "install", "depth-anything-3") "Could not install Depth Anything 3."
    }

    Write-Ok "Motion runtime is ready"
}

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

Write-Host ""
Write-Host "Obify Setup" -ForegroundColor Cyan
Write-Host "This will prepare Obify on this computer." -ForegroundColor Gray

Write-Step "Checking Python"
$pythonInfo = Resolve-Python
Write-Ok "Found Python $($pythonInfo.Version)"

Write-Step "Creating Obify environment"
$venvPath = Join-Path $repoRoot ".venv"
$venvPython = Join-Path $venvPath "Scripts\python.exe"
if (!(Test-Path -LiteralPath $venvPython)) {
    & $pythonInfo.Command @($pythonInfo.Args + @("-m", "venv", $venvPath))
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create .venv."
    }
    Write-Ok "Created .venv"
}
else {
    Write-Ok ".venv already exists"
}

Write-Step "Installing Obify"
Invoke-Checked $venvPython @("-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel") "Could not update pip."
Invoke-Checked $venvPython @("-m", "pip", "install", "-e", ".[mcp]") "Could not install Obify."
Write-Ok "Installed Obify core"

if (!$SkipOptional) {
    Write-Step "Installing AI and provider helpers"
    try {
        Invoke-Checked $venvPython @("-m", "pip", "install", "-e", ".[providers,models]") "Optional provider install failed."
        Write-Ok "Installed provider and direct model helpers"
    }
    catch {
        Write-Warn "Optional provider install did not finish."
        Write-Plain "Obify core is installed. You can rerun setup later, or install providers manually."
        Write-Plain "Reason: $($_.Exception.Message)"
    }
}
else {
    Write-Warn "Skipped optional provider packages"
}

Write-Step "Creating private settings"
$settingsPath = Ensure-Settings -Root $repoRoot

Write-Step "Checking FFmpeg"
$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($null -eq $ffmpeg) {
    Write-Warn "FFmpeg was not found on PATH."
    Write-Plain "Install FFmpeg, then run setup again or set ffmpeg.exe in your settings file."
}
else {
    Write-Ok "Found FFmpeg: $($ffmpeg.Source)"
}

if ($Motion) {
    Ensure-DepthRuntime -Root $repoRoot
}
else {
    Write-Step "Motion tools"
    Write-Plain "Skipped DepthFlow motion setup."
    Write-Plain "Later, run: .\setup.ps1 -Motion"
    Write-Plain "For GPU motion, run: .\setup.ps1 -Motion -Gpu"
}

Write-Step "Testing Obify"
Invoke-Checked (Join-Path $repoRoot ".venv\Scripts\obify.exe") @("--help") "Obify installed, but the CLI help command failed."
Write-Ok "Obify command works"

Write-Host ""
Write-Host "All done." -ForegroundColor Green
Write-Host ""
Write-Host "Next:" -ForegroundColor Cyan
Write-Host "  1. Open your private settings file:" -ForegroundColor Gray
Write-Host "     $settingsPath"
Write-Host "  2. For the signed runtime, add provider keys through the OS-vault setup flow." -ForegroundColor Gray
Write-Host "  3. Create your first channel:" -ForegroundColor Gray
Write-Host "     .\obify.ps1 init channel hidden-cost"
Write-Host ""
