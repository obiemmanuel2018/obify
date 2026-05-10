# obify

CLI to compile multi-channel story videos via FFmpeg from pre-produced assets
(voiceovers, stills, motion clips, music).

**New here?** Start with **[docs/index.md](docs/index.md)**. The docs are split
into short guides for setup, content structure, manifests, rendering, quality
review, troubleshooting, and command reference.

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
      channel.yaml
      videos/
        2026-05-08-haunted-mansion/
          manifest.yaml
          cache/
          assets/
            voiceover/
            stills/
            motion/
            music/
          output/
```

`channel.yaml` is optional. Use it for defaults that should apply to every
video in a channel, while keeping each video manifest focused on the episode
itself:

```yaml
name: Horror Stories
defaults:
  output:
    resolution: 1920x1080
    framerate: 30
    format: mp4
    codec: h264
    style: cinematic
    default_ken_burns: subtle_zoom_in
    transition_dur_sec: 0.4
  audio:
    voiceover_gain_db: 0
```

Per-video values in `manifest.yaml` override channel defaults. Generated
analysis caches are written under each video's `cache/` directory, so
`assets/` stays reserved for source media.

## Commands

```bash
obify validate <video>          # validate manifest + assets, no render
obify build    <video>          # render one video
obify batch    <channel>        # render every video in a channel
obify list     <channel-path>   # show videos and their state
obify doctor                    # preflight diagnostics
obify inspect  <video>          # fast structure/readiness check, no transcription or render
obify qa       <video>          # inspect the rendered MP4 against manifest expectations
```

Use `inspect` while preparing an episode. It checks manifest structure, missing
assets, common still/motion mismatches, semantic pacing setup, music references,
manual overlays, and output readiness without calling Whisper, an agent, or
FFmpeg.

`build` runs the same MP4 QA checks before marking an FFmpeg render done. Use
`qa` when you want to inspect an already-rendered output. The report checks
container properties, expected timing, black-frame sections, and audio peak
level; black-frame sections are reported as warnings because dark frames can be
intentional creative content.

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

**Output style and motion defaults:**

```yaml
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
  style: cinematic               # standard | cinematic | documentary | shorts
  default_ken_burns: subtle_zoom_in
  transition_dur_sec: 0.4
```

**Single visual per scene** (most common):

```yaml
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png
      fit: cover                  # cover fills the frame; contain preserves the whole image with bars
      ken_burns: slow_zoom_in
    transition_in: wipe_left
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

## Pace modes

A scene's `pace:` field selects how clip durations are computed from the
voiceover. Per-clip `duration_sec` always overrides the algorithm.

```yaml
- id: section-04-the-order
  voiceover: assets/voiceover/04-the-order.mp3
  pace: agent                # or "sentences"; omit to use sentence pacing by default
  visuals:
    - path: shot-15.mp4
      type: motion
      description: "Wide shot — Pharaoh on throne, two midwives below"
    - path: shot-16.png
      type: still
      description: "Close-up of Shiphrah listening"
      duration_sec: 4         # ← override; algorithm output discarded for this clip
    ...
```

**Two modes:**

| Mode | How | Cost | Best for |
|---|---|---|---|
| `sentences` | Distributes clips on Whisper sentence boundaries | Free | Default — works for any narrated content |
| `agent` | Claude reads transcript + descriptions, returns aligned spans | ~$0.05/render, cached on disk | Scenes where the *meaning* of each visual matters |

If a scene has multiple visuals, no `pace`, and no manual `duration_sec`
values, obify uses sentence pacing automatically. If `pace: agent` fails during
rendering, obify falls back to sentence pacing so the render can continue.

**`pace: agent` requires:**
- A `description: "..."` on every clip without `duration_sec`
- An Anthropic API key in settings (`agent.api_key`) or the `ANTHROPIC_API_KEY` env var

For best sync, descriptions should include the visual meaning and a quoted
voiceover anchor:

```yaml
description: "The midwives' eyes meet on the silent decision; covers 'looking him in the face when he gives it'."
```

Cached results live next to each VO at `assets/voiceover/<vo>.agent-<hash>.json`
— editing a clip's description invalidates the cache and re-calls the LLM.

**Migration from `cue:`** — the cue field was removed. Replace with:
- `pace: sentences` for boundary-based distribution
- `pace: agent` with a `description:` per clip for semantic alignment

## Render Style

`output.style` applies a final visual treatment:
- `standard` — neutral sharpening only
- `cinematic` — subtle contrast, saturation, brightness, vignette, and sharpening
- `documentary` — restrained contrast and sharpening
- `shorts` — stronger contrast, saturation, and sharpening

`output.default_ken_burns` applies motion to stills that do not declare their
own `ken_burns`. Explicit per-visual `ken_burns` still wins.

Scene transitions support `cut`, `fade`, `dissolve`, `wipe_left`, `wipe_right`,
`slide_left`, and `slide_right`.

## Text Overlays

Scenes can draw manual title cards, captions, and labels over the video:

```yaml
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png
    title_card: Opening Hook
    text_overlays:
      - text: First manual caption
        start_sec: 1.0
        duration_sec: 1.5
        kind: caption          # title | caption | label
        position: lower        # upper | center | lower
```

Overlay timings are relative to the start of their scene. `title_card` is a
convenience shortcut for a centered scene-opening title.

## Settings

obify reads optional configuration from a YAML file on startup. Lookup order:

1. `--settings <path>` flag (must come *before* the subcommand)
2. `$OBIFY_HOME/settings.yaml` (if `OBIFY_HOME` env var is set)
3. `obify.settings.yaml` in the current directory or one of its parents
4. `~/.config/obify/settings.yaml` (XDG fallback)
5. Built-in defaults (no file required)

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
