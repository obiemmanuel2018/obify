# obify

CLI to compile multi-channel story videos via FFmpeg from pre-produced assets
(voiceovers, stills, motion clips, music).

See `docs/superpowers/specs/2026-05-08-obify-design.md` for the full architecture.

## Install

Requires Python 3.10+ and ffmpeg (with `libx264`).

```bash
pip install -e .[dev]
obify doctor
```

## Project layout

Tool repo is separate from your **content tree**. A content tree looks like:

```
content/
  channels/
    horror-stories/
      videos/
        2026-05-08-haunted-mansion/
          manifest.yaml
          assets/
            voiceover/
            stills/
            motion/
            music/
```

## Commands

```bash
obify validate <video-path>          # validate manifest + assets, no render
obify build    <video-path>          # render one video
obify batch    <channel-path>        # render every video in a channel
obify list     <channel-path>        # show videos and their state
obify doctor                         # preflight diagnostics
```

Common flags:
- `--renderer fake|ffmpeg` — choose renderer (default: `ffmpeg`)
- `--force` — re-render even if state says done
- `--fail-fast` — (batch) stop on first failure

## Manifest

See the design doc, section 6, for the full schema.

## Settings

obify reads optional configuration from a YAML file on startup. Lookup order:

1. `--settings <path>` flag
2. `$OBIFY_HOME/settings.yaml` (if `OBIFY_HOME` env var is set)
3. `~/.config/obify/settings.yaml` (XDG fallback)
4. Built-in defaults (no file required)

Copy `config/settings.example.yaml` to one of those locations and edit:

```yaml
content_root: C:/content              # base path for relative video args
renderer:
  default: ffmpeg                     # fake | ffmpeg
ffmpeg:
  exe: 'C:\ffmpeg\bin\ffmpeg.exe'     # override ffmpeg lookup
```

With `content_root` set, `obify build horror-stories/my-video` resolves to
`<content_root>/channels/horror-stories/my-video` if no literal path exists.

## Testing

```bash
pytest tests/unit                # fast, no external dependencies required
pytest -m integration            # gated, requires ffmpeg installed
```

## Development workflow

The system has two renderers behind a single `Renderer` protocol:
- `FFmpegRenderer` (default) — direct ffmpeg subprocess; fully offline; no GUI required
- `FakeRenderer` — writes a marker file; for fast tests and dry-runs
