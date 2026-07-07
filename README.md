# Obify

Obify is a V2-only production pipeline for turning an episode brief into a
reviewed video. It plans editorial beats, scenes, voice timing, visuals, sound,
layouts, rendering, assembly, and human publishing approval as one persisted
workflow.

## Production Flow

```text
brief -> script -> editorial -> scenes -> voiceover/timing -> visuals/sound
      -> assets -> scene layouts -> render -> assembly/audio -> review -> approval
```

FFmpeg is the supported renderer. Scene layouts are native Obify structures for
documentary cards, lower thirds, chapter titles, quote cards, timelines, and
photo-led sequences.

## Commands

```powershell
obify run <episode> --production-mode ffmpeg --execute-render --require-rendered-assembly
obify inspect <episode>
obify resume <episode> --execute-next-stage
obify approve <episode> --decision approve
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
