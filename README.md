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

Subcommand flags (after the subcommand name):
- `--renderer fake|ffmpeg` — choose renderer (default: `ffmpeg`)
- `--force` — re-render even if state says done
- `--fail-fast` — (batch only) stop on first failure

**Top-level flags** (must come *before* the subcommand):
- `--settings <path>` — point at a specific settings.yaml (overrides auto-discovery)
- `--content-root <dir>` — override `content_root` from settings for this invocation

```bash
# ✓ correct: top-level flag before subcommand
obify --content-root C:/videos build my-video --force

# ✗ wrong: top-level flag after subcommand → "Error: No such option: --content-root"
obify build my-video --content-root C:/videos
```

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

Each video has a `manifest.yaml` describing its scenes and audio. Both singular
and plural forms are supported for visuals and music.

**Single visual per scene** (most common):

```yaml
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png
      ken_burns: slow_zoom_in
    transition_in: fade
```

**Multiple visuals within one scene** (cuts under a single voiceover):

```yaml
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3   # one continuous VO
    visuals:                                    # multiple stills cut across its duration
      - type: still
        path: assets/stills/01a.png
        duration_sec: 8                         # explicit duration
        ken_burns: pan_right
      - type: still
        path: assets/stills/01b.png
        duration_sec: 5
      - type: still
        path: assets/stills/01c.png
        # no duration_sec → fills the remainder of the VO
```

Clips with no `duration_sec` split the leftover VO time equally.

**Single music track:**

```yaml
audio:
  music:
    path: assets/music/bed.mp3
    volume_db: -12
    fade_in_sec: 1.0
    fade_out_sec: 2.0
```

**Multiple timed music cues:**

```yaml
audio:
  voiceover_gain_db: 0
  music:
    - path: assets/music/cue-1.mp3
      start_sec: 18                # when in the timeline this cue begins
      duration_sec: 12
      volume_db: -8
      fade_in_sec: 5
      fade_out_sec: 7
    - path: assets/music/cue-2.mp3
      start_sec: 212               # later in the video
      duration_sec: 43
      volume_db: -10
      fade_in_sec: 5
      fade_out_sec: 5
```

For the full schema, see `docs/superpowers/specs/2026-05-08-obify-design.md`.

## Cue alignment (Whisper)

Visual clips can be timed to specific spoken words instead of fixed
durations. Add a `cue` field with a phrase from the voiceover script:

```yaml
visuals:
  - path: assets/motion/shot-07.mp4
    type: motion
    cue: "Egypt"                    # appears when narrator says "Egypt"
  - path: assets/motion/shot-08.mp4
    type: motion
    cue: "puts them in chains"
```

obify transcribes the voiceover with [Whisper](https://github.com/openai/whisper)
once per audio file (cached on disk as a sidecar JSON) and aligns clip cuts
to the resolved timestamps. Mix `cue` and `duration_sec` freely across clips
in a scene; one or the other per clip, never both.

Run `obify transcribe <video>` to pre-cache transcriptions or refresh them
after editing audio:

```bash
obify transcribe episode-01-shiphrah-puah
# transcribing 01-cold-open.mp3 ... 47 words
# transcribing 02-ident.mp3 ... 12 words
# ...
```

Whisper is included as an obify dependency (~1 GB install with PyTorch).
The model downloads on first use; default is `small.en` (244 MB, accurate
on proper nouns and English-only narration). Use `--model base.en` for
faster transcription if your script has no unusual proper nouns, or
`--model medium.en` for the best accuracy if your content is dense with
rare or foreign-language names.

## Settings

obify reads optional configuration from a YAML file on startup. Lookup order:

1. `--settings <path>` flag (must come *before* the subcommand)
2. `$OBIFY_HOME/settings.yaml` (if `OBIFY_HOME` env var is set)
3. `~/.config/obify/settings.yaml` (XDG fallback)
4. Built-in defaults (no file required)

For one-off use without a settings file, pass `--content-root <dir>` directly:

```bash
obify --content-root C:/videos build my-video        # both flags before the subcommand
```

Copy `config/settings.example.yaml` to one of those locations and edit:

```yaml
# content_root: ~/obify/content        # default; supports ~ expansion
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
