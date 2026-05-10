# Install obify

This guide assumes Windows and PowerShell.

## What You Need

Install these first:

- Python 3.10 or newer
- FFmpeg
- A text editor such as VS Code, Notepad++, or Notepad

## Install Python

1. Go to `https://www.python.org/downloads/`.
2. Download Python 3.10 or newer.
3. Run the installer.
4. On the first installer screen, turn on `Add Python to PATH`.
5. Click `Install Now`.

Check it in PowerShell:

```powershell
python --version
```

You should see something like:

```text
Python 3.10.20
```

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

## Install obify

Open PowerShell and go to the obify software folder:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
```

Create a private Python environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.venv\Scripts\Activate.ps1
```

Install obify:

```powershell
pip install -e .[dev]
```

Check that obify runs:

```powershell
obify --help
obify doctor
```

`obify doctor` should show that `ffmpeg` and `ffprobe` are available.

## Every New PowerShell Session

Each time you open a new PowerShell window, run:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

After that, `obify` commands should work.
