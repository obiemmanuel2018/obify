# obify

CLI to compile multi-channel story videos via DaVinci Resolve from pre-produced assets
(voiceovers, stills, motion clips, music).

See `docs/superpowers/specs/2026-05-08-obify-design.md` for the full architecture.

## Install

Requires Python 3.10+ and ffmpeg (with `libx264`). DaVinci Resolve is **optional**
— only required if you opt in to `--renderer resolve` (Studio license needed).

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
- `--renderer fake|ffmpeg|resolve` — choose renderer (default: `ffmpeg`)
- `--force` — re-render even if state says done
- `--fail-fast` — (batch) stop on first failure

## Manifest

See the design doc, section 6, for the full schema.

## Testing

```bash
pytest tests/unit                # fast, no Resolve required
pytest -m integration            # gated, requires Resolve installed
```

## Development workflow

The system has three renderers behind a single `Renderer` protocol:
- `FFmpegRenderer` (default) — direct ffmpeg subprocess; fully offline; no GUI required
- `FakeRenderer` — writes a marker file; for fast tests and dry-runs
- `ResolveRenderer` — drives DaVinci Resolve Studio via Python scripting API
