# Obify

Obify is a V2-only production pipeline for turning an episode brief into a
reviewed video. It plans editorial beats, scenes, voice timing, visuals, sound,
templates, rendering, assembly, and human publishing approval as one persisted
workflow.

## Production Flow

```text
brief -> script -> editorial -> scenes -> voiceover/timing -> visuals/sound
      -> assets -> scene templates -> render -> assembly/audio -> review -> approval
```

FFmpeg is the dependable default. After Effects is optional and runs through
mapped, trusted Nexrender packages at scene level, allowing mixed FFmpeg and AE
episodes to assemble into one final MP4.

## Commands

```powershell
obify run <episode> --production-mode ffmpeg --execute-render --require-rendered-assembly
obify inspect <episode>
obify resume <episode> --execute-next-stage
obify approve <episode> --decision approve
```

For an AE template package:

```powershell
obify templates ae validate <package>
obify templates ae trust <package> --confirm-license
obify run <episode> --production-mode hybrid --execute-render --execute-nexrender
```

See [the production runbook](docs/34-v2-production-runbook.md) for the full
operator workflow.

## Development

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pytest tests/unit/test_v2_structure.py
```
