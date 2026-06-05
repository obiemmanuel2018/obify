# obify

Obify is a CLI for planning, generating, assembling, rendering, and reviewing
multi-channel story videos.

It can start from `script.md`, compile a production `manifest.yaml`, generate
voiceover, stills, music, sound effects, and motion clips, then render the final
MP4.

## Start Here

The README is intentionally short. Use the docs for setup and day-to-day work:

- [Docs index](docs/index.md)
- [Installation](docs/02-installation.md)
- [Getting started](docs/getting-started.md)
- [Provider setup](docs/20-provider-setup.md)
- [Command reference](docs/10-command-reference.md)
- [Troubleshooting](docs/09-troubleshooting.md)

Architecture notes live in
[docs/superpowers/specs/2026-05-08-obify-design.md](docs/superpowers/specs/2026-05-08-obify-design.md).

## Quick Install

For the complete setup, including FFmpeg, provider keys, and optional DepthFlow
local motion generation, use [docs/02-installation.md](docs/02-installation.md).

Minimal local install:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
obify doctor
```

For live GPT Researcher support, install:

```powershell
python -m pip install -e ".[dev,research]"
```

## Core Workflow

```powershell
obify script validate <video>
obify plan <video>
obify plan inspect <video>
obify plan approve <video>
obify manifest compile <video> --force
obify generate readiness <video>
obify generate cost <video>
obify generate all <video> --max-cost 10
obify render readiness <video>
obify build <video> --force
obify qa <video>
```

## Smoke Test

Dry run:

```powershell
obify smoke run
```

Live smoke:

```powershell
obify smoke run examples/smoke-video --live --force --max-cost 2
```

Set provider API keys before live generation. See
[docs/02-installation.md](docs/02-installation.md) and
[docs/20-provider-setup.md](docs/20-provider-setup.md).

## Testing

```powershell
pytest tests/unit
pytest tests/integration
pytest
```

Integration tests require FFmpeg and `ffprobe` on `PATH`.
