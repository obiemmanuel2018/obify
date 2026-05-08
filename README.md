# obify

CLI to compile multi-channel story videos via DaVinci Resolve from pre-produced assets
(voiceovers, stills, motion clips, music).

See `docs/superpowers/specs/2026-05-08-obify-design.md` for the full architecture.

## Install

Requires Python 3.11+, ffmpeg (for ffprobe), and DaVinci Resolve (Free or Studio).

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
- `--fake-renderer` — use the in-process FakeRenderer (no Resolve required)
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

The system is built so you can develop the entire pipeline without Resolve:
`FakeRenderer` writes a marker file in place of the MP4. Wire in `ResolveRenderer`
when you're ready to render for real.
