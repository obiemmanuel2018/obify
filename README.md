# obify

CLI to compile multi-channel story videos via FFmpeg from pre-produced assets
(voiceovers, stills, motion clips, music).

**New here?** Start with **[docs/getting-started.md](docs/getting-started.md)** — a step-by-step
tutorial that takes you from a fresh computer to your first finished MP4.

For architecture details, see `docs/superpowers/specs/2026-05-08-obify-design.md`.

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
obify validate <video>          # validate manifest + assets, no render
obify build    <video>          # render one video
obify batch    <channel>        # render every video in a channel
obify list     <channel-path>   # show videos and their state
obify doctor                    # preflight diagnostics
```

`<video>` and `<channel>` can be:
- a full or relative path to the directory, or
- just the folder name if `content_root` is set in settings (see [Settings](#settings)).

Common flags:
- `--renderer fake|ffmpeg` — choose renderer (default: `ffmpeg`)
- `--force` — re-render even if state says done
- `--fail-fast` — (batch only) stop on first failure
- `--settings <path>` — top-level option, override the auto-discovered settings file

## Progress reporting

Both `build` and `batch` show live progress in interactive terminals:

```
Rendering 7/50 horror-stories/2026-05-08-haunted-mansion
  ████████████░░░░░░░░░░░  62% • 0:01:42 / 0:02:45

Batch progress
  ██████████░░░░░░░░░░░░░  14/50 • 0:21:08 ETA 0:42:13
```

When stdout is piped or redirected (CI, log files), obify falls back to
structured log lines instead of a live bar:

```
[obify] starting batch of 50 videos
[obify] rendering horror-stories/2026-05-08-haunted-mansion
[obify]   horror-stories/2026-05-08-haunted-mansion 25%
[obify]   horror-stories/2026-05-08-haunted-mansion 50%
[obify]   horror-stories/2026-05-08-haunted-mansion 75%
[obify]   horror-stories/2026-05-08-haunted-mansion 100%
[obify]   → rendered
```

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

With `content_root` set, `obify build my-video` resolves to
`<content_root>/channels/<any-channel>/videos/my-video` if no literal path exists
(errors if the name matches videos in more than one channel).

## Testing

```bash
pytest tests/unit                # fast, no external dependencies required
pytest tests/integration         # end-to-end ffmpeg render of the tiny-video fixture
pytest                           # runs both
```

The integration test produces a real MP4 via subprocess and validates its
duration with `ffprobe`. It auto-skips if `ffmpeg` is missing from PATH.

## Development workflow

The system has two renderers behind a single `Renderer` protocol:
- `FFmpegRenderer` (default) — direct ffmpeg subprocess; fully offline; no GUI required
- `FakeRenderer` — writes a marker file; for fast tests and dry-runs
