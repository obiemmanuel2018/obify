# obify

CLI to plan, generate, assemble, render, and QA multi-channel story videos.
Obify can start from `script.md`, compile a production manifest, generate
voiceover/stills/music/SFX/motion with providers, and render the final MP4.

**New here?** Start with **[docs/index.md](docs/index.md)**. The docs are split
into short guides for setup, content structure, script-first planning,
generation, rendering, quality review, troubleshooting, and command reference.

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
          script.md
          obify.yaml
          manifest.yaml
          inputs/
          cache/
          assets/
            voiceover/
            stills/
            motion/
            music/
            sfx/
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

Per-video values in `obify.yaml` and `manifest.yaml` override channel defaults.
Generated analysis and provider summaries are written under each video's
`cache/` directory, so `assets/` stays reserved for source media.

## Commands

```bash
obify script validate <video>       # validate script.md before planning
obify plan <video>                  # write cache/planning/plan.json
obify plan inspect <video>           # review the generated plan
obify plan approve <video>           # write cache/planning/approved.json
obify manifest compile <video> --force
obify generate readiness <video>    # preflight paid provider calls
obify generate cost <video>         # estimate pending generation cost
obify generate all <video> --max-cost 10
obify generate report <video>        # summarize generation usage
obify render readiness <video>      # preflight final render inputs
obify build <video> --force         # render one video
obify qa <video>                    # inspect rendered MP4 and write cache/qa/report.json
obify production status <video>     # final release gate
obify production report <video>     # write cache/production/report.json
```

Use `inspect` while preparing an episode. It checks manifest structure, missing
assets, common still/motion mismatches, semantic pacing setup, music references,
manual overlays, and output readiness without calling Whisper, an agent, or
FFmpeg.

For a small provider smoke test, use the checked-in `examples/smoke-video`
episode. The default command is free and only prints the plan and cost:

```bash
obify smoke run
obify smoke run examples/smoke-video --live --force --max-cost 2
```

Set `ELEVENLABS_API_KEY` and `FAL_KEY` before the real generation run.

`build` runs the same MP4 QA checks before marking an FFmpeg render done. Use
`qa` when you want to inspect an already-rendered output. The report checks
container properties, expected timing, black-frame sections, and audio peak
level; black-frame sections are reported as warnings because dark frames can be
intentional creative content.

`<video>` and `<channel>` can be:
- a full or relative path to the directory, or
- just the folder name if `content_root` is set in settings (see [Settings](#settings)).

Subcommand flags (after the subcommand name):
- `--renderer fake|ffmpeg` â€” choose renderer (default: `ffmpeg`)
- `--force` â€” re-render even if state says done
- `--fail-fast` â€” (batch only) stop on first failure

**Top-level flags** (must come *before* the subcommand):
- `--settings <path>` â€” point at a specific settings.yaml (overrides auto-discovery)
- `--content-root <dir>` â€” override `content_root` from settings for this invocation

```bash
# âœ“ correct: top-level flag before subcommand
obify --content-root C:/videos build my-video --force

# âœ— wrong: top-level flag after subcommand â†’ "Error: No such option: --content-root"
obify build my-video --content-root C:/videos
```

## Progress reporting

Both `build` and `batch` show live progress in interactive terminals:

```
Rendering 7/50 horror-stories/2026-05-08-haunted-mansion
  â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘  62% â€¢ 0:01:42 / 0:02:45

Batch progress
  â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘â–‘  14/50 â€¢ 0:21:08 ETA 0:42:13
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
[obify]   â†’ rendered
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
        # no duration_sec â†’ fills the remainder of the VO
```

Clips with no `duration_sec` split the leftover VO time equally.

**Single music track:**

```yaml
audio:
  music:
    path: assets/music/bed.mp3
    volume_db: -12
    start_sec: 0
    duration_sec: 30
    loop: false
```

**Multiple timed music cues:**

```yaml
audio:
  voiceover_gain_db: 0
  voiceover_cleanup:
    enabled: true
    highpass_hz: 80
    noise_floor_db: -25
  music:
    - path: assets/music/cue-1.mp3
      start_sec: 18                # when in the timeline this cue begins
      duration_sec: 12
      volume_db: -8
      loop: false
    - path: assets/music/cue-2.mp3
      start_sec: 212               # later in the video
      duration_sec: 43
      volume_db: -10
      loop: false
    - path: assets/music/final-bed.mp3
      start_sec: 491               # choose the story beat where this begins
      duration_sec: 60             # trim the cue to this playback window
      loop: true                   # repeat source audio if it is shorter
      volume_db: -8
```

For the full schema, see `docs/superpowers/specs/2026-05-08-obify-design.md`.

## Visual Timing

Visual timing lives on each visual. Set `duration_sec` when you want exact
producer/editor timing. If any visual duration is missing in a multi-visual
scene, Obify infers timing internally from Whisper sentence boundaries.

```yaml
- id: section-04-the-order
  voiceover: assets/voiceover/04-the-order.mp3
  visuals:
    - path: shot-15.mp4
      type: motion
      description: "Wide shot â€” Pharaoh on throne, two midwives below"
    - path: shot-16.png
      type: still
      description: "Close-up of Shiphrah listening"
      duration_sec: 4         # â† override; algorithm output discarded for this clip
    ...
```

The manifest builder should produce explicit `duration_sec` and `ken_burns`
values. Manual manifests can do the same. Missing durations remain supported as
a fallback, but they are not the preferred production workflow.

The old `pace:` and `cue:` fields have been removed from public manifests.


## Render Style

`output.style` applies a final visual treatment:
- `standard` â€” neutral sharpening only
- `cinematic` â€” subtle contrast, saturation, brightness, vignette, and sharpening
- `documentary` â€” restrained contrast and sharpening
- `shorts` â€” stronger contrast, saturation, and sharpening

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
generation:
  providers:
    fal:
      api_key_env: FAL_KEY
      motion_model: fal-ai/kling-video/v2.1/master/image-to-video
      motion_aspect_ratio: "16:9"
    elevenlabs:
      api_key_env: ELEVENLABS_API_KEY
    elevenlabs_music:
      api_key_env: ELEVENLABS_API_KEY
      model_id: music_v1
      output_format: mp3_44100_128
    elevenlabs_sfx:
      api_key_env: ELEVENLABS_API_KEY
      model_id: eleven_text_to_sound_v2
  retry:
    max_attempts: 3
```

Provider keys belong in `.env` or your shell, not in `obify.settings.yaml`.
The default motion provider settings target Kling 2.1 Master through fal.ai;
generated music and sound effects use official ElevenLabs APIs through
`elevenlabs_music` and `elevenlabs_sfx`.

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
- `FFmpegRenderer` (default) â€” direct ffmpeg subprocess; fully offline; no GUI required
- `FakeRenderer` â€” writes a marker file; for fast tests and dry-runs
