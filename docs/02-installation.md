# Install obify

This guide assumes Windows and PowerShell. It sets up the Obify CLI, FFmpeg,
provider credentials, and optional local DepthFlow motion generation.

## What You Need

Install these first:

- Python 3.10 or newer
- FFmpeg with `libx264`
- Git
- A text editor such as VS Code, Notepad++, or Notepad
- Optional: `uv` for isolated DepthFlow installation

## Install Python

1. Go to `https://www.python.org/downloads/`.
2. Download Python 3.10 or newer.
3. Run the installer.
4. On the first installer screen, turn on `Add Python to PATH`.
5. Click `Install Now`.

Check it in a new PowerShell window:

```powershell
python --version
```

You should see Python 3.10 or newer.

## Install FFmpeg

1. Go to `https://www.gyan.dev/ffmpeg/builds/`.
2. Download `ffmpeg-release-essentials.zip`.
3. Extract it.
4. Rename the extracted folder to `ffmpeg`.
5. Move it to `C:\ffmpeg`.
6. Add `C:\ffmpeg\bin` to your Windows user `Path`.
7. Close PowerShell and open a new PowerShell window.

Check it:

```powershell
ffmpeg -version
ffprobe -version
```

Both commands should print version information.

## Install Obify

Open PowerShell and go to the Obify software folder:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
```

Create a private Python environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install Obify in editable development mode:

```powershell
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If you use `research.provider: gpt_researcher`, install the research extra too:

```powershell
python -m pip install -e ".[dev,research]"
```

Check that Obify runs:

```powershell
obify --help
obify doctor
```

`obify doctor` should show that `ffmpeg` and `ffprobe` are available.

## Configure Settings

Copy the example settings file and edit paths/provider defaults for your machine:

```powershell
Copy-Item config\settings.example.yaml obify.settings.yaml
notepad obify.settings.yaml
```

At minimum, set `content_root` if your video projects live outside the Obify
repo:

```yaml
content_root: C:/Users/YourName/Desktop/Automation/content
```

Obify auto-discovers `obify.settings.yaml` from the current folder or a parent
folder. You can also pass a file explicitly:

```powershell
obify --settings C:\path\to\settings.yaml doctor
```

## Configure Provider Keys

Only set keys for providers you actually use.

```powershell
$env:ELEVENLABS_API_KEY = "..."
$env:FAL_KEY = "..."
```

For GPT Researcher:

```powershell
$env:TAVILY_API_KEY = "..."
$env:OPENAI_API_KEY = "..."
```

For persistent local setup, put them in a `.env` file next to
`obify.settings.yaml`:

```text
ELEVENLABS_API_KEY=...
FAL_KEY=...
TAVILY_API_KEY=...
OPENAI_API_KEY=...
```

Run a generation preflight before paid calls:

```powershell
obify generate readiness <video>
```

## Optional: Install DepthFlow

DepthFlow is optional. Use it when you want Obify to turn still images into
local parallax motion clips instead of using only FFmpeg Ken Burns or remote
image-to-video providers.

Install `uv` first if you do not already have it:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new PowerShell window and verify:

```powershell
uv --version
```

Do not install DepthFlow into Obify's `.venv` on Windows. Its dependency tree
can try to build native packages and take a long time. Install it as an isolated
`uv` tool instead:

```powershell
uv tool install depthflow
```

Check that the command is available:

```powershell
Get-Command depthflow
```

DepthFlow also needs Torch for automatic depth-map estimation. Install the
Torch version that matches DepthFlow 0.9.x:

```powershell
& "$env:APPDATA\uv\tools\depthflow\Scripts\python.exe" -m uv pip install "torch==2.7.1+cpu" "torchvision==0.22.1+cpu" --index-url https://download.pytorch.org/whl/cpu --force-reinstall
```

Verify Torch:

```powershell
& "$env:APPDATA\uv\tools\depthflow\Scripts\python.exe" -c "import torch, torchvision; print(torch.__version__); print(torchvision.__version__)"
```

Expected output:

```text
2.7.1+cpu
0.22.1+cpu
```

DepthFlow's own non-interactive Torch auto-installer can fail on Windows. Obify
disables that path during provider execution and uses the Torch install above.

## Configure DepthFlow In Obify

In `obify.settings.yaml`, keep the default DepthFlow provider block or add one:

```yaml
generation:
  providers:
    depthflow:
      exe: depthflow
      default_model: cinematic-parallax
      depth_estimator: anything2
      depth_model: small
      depth_dtype: uint8
```

Then set motion generation to DepthFlow in a video manifest or channel defaults:

```yaml
generation:
  defaults:
    motion:
      provider: depthflow
      model: cinematic-parallax
      resolution: 720p
```

Obify will:

1. read the still image,
2. create or reuse a depth map under `cache/depthflow/depthmaps`,
3. render a parallax MP4 under `assets/motion`.

## Smoke Checks

Free planning smoke test:

```powershell
obify smoke run
```

Generation readiness:

```powershell
obify generate readiness <video>
```

Motion-only generation:

```powershell
obify generate motion <video> --provider depthflow
```

Final render readiness:

```powershell
obify render readiness <video>
```

## Every New PowerShell Session

Each time you open a new PowerShell window, run:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.\.venv\Scripts\Activate.ps1
```

After that, `obify` commands should work.

## Troubleshooting

If `obify` is not recognized, activate the virtual environment again:

```powershell
.\.venv\Scripts\Activate.ps1
```

If `ffmpeg` or `ffprobe` is not recognized, confirm `C:\ffmpeg\bin` is on your
Windows user `Path`, then open a new PowerShell window.

If `depthflow` is not recognized, confirm `uv tool install depthflow` completed
and that `%USERPROFILE%\.local\bin` is on your `Path`.

If DepthFlow fails while installing or importing Torch, reinstall the pinned CPU
build:

```powershell
& "$env:APPDATA\uv\tools\depthflow\Scripts\python.exe" -m uv pip install "torch==2.7.1+cpu" "torchvision==0.22.1+cpu" --index-url https://download.pytorch.org/whl/cpu --force-reinstall
```

If DepthFlow produces an empty MP4 on Windows, keep Obify's default DepthFlow
command settings. They use `--no-turbo`, which avoids the faster export path
that can fail on some OpenGL/FFmpeg combinations.
