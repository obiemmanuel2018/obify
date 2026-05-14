# Write an Episode Manifest

Each episode has one `manifest.yaml`.

The manifest tells obify what to render.

## Generated Manifests

You can write `manifest.yaml` by hand, or generate it:

```powershell
obify manifest generate episode-folder-name
```

The generator is staged:

```text
episode analysis -> shot plan -> music plan -> compiler -> audit
```

The agent makes producer/editor decisions in the first three stages. The
compiler then turns those decisions into a validated `manifest.yaml` with exact
visual durations.

Generation writes these debugging artifacts beside the episode:

```text
cache/manifest/episode-analysis.json
cache/manifest/shot-plan.json
cache/manifest/music-plan.json
```

Generated manifests also include a YAML comment header before the actual
manifest fields:

```yaml
# obify-generated: true
# generated_at: 2026-05-14T12:30:00Z
# generator: obify manifest staged-builder
# models:
# - episode_analysis: openai:gpt-5.4
# - shot_plan: openai:gpt-5.4
# - music_plan: openai:gpt-5.4
# usage:
# - episode_analysis:
#     input_tokens: 5570
#     output_tokens: 1820
#     total_tokens: 7390
# - shot_plan:
#     input_tokens: 18400
#     output_tokens: 6500
#     total_tokens: 24900
# usage_total:
#   input_tokens: 23970
#   output_tokens: 8320
#   total_tokens: 32290
# prompt_hash: sha256:abc123
# audit_status: pass
# visual_asset_coverage: 49/60
# omitted_visual_assets:
# - assets/stills/shot-03.png

version: 1
```

The header is provenance and review metadata. YAML parsers ignore it, so it
does not change the manifest schema or rendering behavior.

Token usage is included when the model provider returns usage metadata through
LangChain. If a provider does not report usage, the `usage` section is omitted.
Obify records tokens only; it does not estimate dollar cost in the manifest.

Use `--dry-run` to check context readiness without an API call:

```powershell
obify manifest generate episode-folder-name --dry-run
```

The readiness check reports voiceover files, Whisper transcript coverage,
asset counts, prompt availability, stage readiness, and a first-stage token
estimate.

## Manifest Quality Settings

Configure manifest generation behavior in `obify.settings.yaml`:

```yaml
manifest:
  asset_coverage: flexible
  min_fit_score: 0.8
  models:
    shot_plan: anthropic:claude-sonnet-4-6
```

`asset_coverage` controls how omitted episode-local visuals are reported.
`flexible` is the default: generation still writes `manifest.yaml`, and omitted
visual assets are listed in the manifest header and CLI notes.

`min_fit_score` is the target visual match score for shot planning. The shot
planner is instructed to aim for this score or higher, but generation does not
fail when a lower-scoring asset is the best available choice. Use manifest
inspection to review those weaker matches:

```powershell
obify manifest inspect episode-folder-name
```

Override the inspection threshold for one run:

```powershell
obify manifest inspect episode-folder-name --low-fit 0.75
```

`manifest.models` is optional. It lets advanced users choose different models
per manifest stage while keeping `agent.model` as the fallback:

```yaml
agent:
  model: openai:gpt-5.4
  api_key_env:
    openai: OPENAI_API_KEY
    anthropic: ANTHROPIC_API_KEY

manifest:
  models:
    episode_analysis: openai:gpt-5.4
    shot_plan: anthropic:claude-sonnet-4-6
    music_plan: openai:gpt-5.4-mini
```

If a stage is omitted, Obify uses `agent.model` for that stage. This is useful
when shot planning needs a stronger visual editor model, while music planning
can use a cheaper model.

`agent.api_key_env` names the environment variables Obify should read for each
provider. Keep the actual secret values in `.env`, not in `obify.settings.yaml`.

## Prompt Files

By default, generation reads these prompt files:

```text
assets/voiceover/prompt.md
assets/stills/prompt.md
assets/motion/prompt.md
assets/music/prompt.md
```

`assets/voiceover/prompt.md` gives story intent. Whisper timings remain the
timing source of truth.

`assets/stills/prompt.md` and `assets/motion/prompt.md` are used to extract
shot descriptions such as `### Shot 12 - Damascus at dawn`. Those descriptions
help the shot planner choose the right visual asset.

`assets/music/prompt.md` gives music intent for the music planner.

For every asset folder, `prompt.md` also describes the files in that same
folder. The generator ignores `prompt.md` as a media asset.

The generator scans these canonical asset folders:

```text
assets/voiceover/
assets/stills/
assets/motion/
assets/music/
../../assets/stills/
../../assets/motion/
../../assets/music/
```

`../../assets/` is the channel-level shared asset folder. Use it for reusable
timeline media such as an ident card, map, motion loop, or channel-wide music
cue. In the asset inventory, shared assets appear with paths such as:

```text
../../assets/stills/ident-card.png
../../assets/stills/recurring-map.png
../../assets/music/theme-bed.mp3
```

`../../assets/brand/` is for brand references, templates, and generation
prompts. Manifest generation does not scan it as selectable timeline media.

Episode-local assets appear with paths such as:

```text
assets/stills/shot-06.png
assets/music/02-cold-play.mp3
```

The AI is instructed to copy paths exactly from this inventory. A bare filename
such as `02-cold-play.mp3` is not enough; the final manifest needs
`assets/music/02-cold-play.mp3`.

You can add lightweight notes in prompt files to describe non-shot assets:

```markdown
02-cold-play.mp3 - cold open underscore
ident-card.png - channel ident card for recurring title beats
```

For channel-wide shared assets, put those notes in the matching shared asset
folder:

```text
channels/<channel>/assets/brand/prompt.md
channels/<channel>/assets/stills/prompt.md
channels/<channel>/assets/motion/prompt.md
channels/<channel>/assets/music/prompt.md
```

If your files use different names, pass overrides:

```powershell
obify manifest generate episode-folder-name `
  --music-prompt path/to/music.md `
  --stills-prompt path/to/stills.md `
  --video-prompt path/to/video.md
```

`--still-prompt` is an alias for `--stills-prompt`; `--motion-prompt` is an
alias for `--video-prompt`.

## Repair Workflow

If generation fails after some stages complete, keep the cached JSON files.
They are meant for inspection and repair.

Recompile from cache without an agent call:

```powershell
obify manifest repair episode-folder-name --stage compiler
```

Use this when compiler logic changes or when you manually edit cached plan JSON.

Regenerate only the shot plan:

```powershell
obify manifest repair episode-folder-name --stage shot-plan
```

This keeps cached episode analysis and music planning, reruns only the visual
planning stage, then recompiles and audits `manifest.yaml`.

Regenerate only the music plan:

```powershell
obify manifest repair episode-folder-name --stage music-plan
```

This keeps cached episode analysis and shot planning, reruns only music
planning, then recompiles and audits `manifest.yaml`.

Prompt overrides work during repair too:

```powershell
obify manifest repair episode-folder-name --stage shot-plan --stills-prompt path/to/stills.md
obify manifest repair episode-folder-name --stage music-plan --music-prompt path/to/music.md
```

## Minimal Example

```yaml
version: 1
title: She saved Moses. The Bible never told you her name.
slug: episode-01-shiphrah-puah

scenes:
  - id: scene-01
    voiceover: assets/voiceover/01-hook.mp3
    visual:
      type: still
      path: assets/stills/01-hook.png
      fit: cover
      ken_burns: slow_zoom_in
    title_card: The unnamed woman who changed history

  - id: scene-02
    voiceover: assets/voiceover/02-setting.mp3
    visual:
      type: still
      path: assets/stills/02-setting.png
      fit: cover
    transition_in: dissolve

audio:
  music:
    - path: assets/music/main-bed.mp3
      start_sec: 0
      volume_db: -16
      fade_in_sec: 1
      fade_out_sec: 3
```

If your channel has `channel.yaml`, you do not need to repeat normal output
settings in every manifest.

## Shared Channel Assets

Most episode assets should live under that episode's `assets/` folder. Shared
channel files can live in the channel-level `assets/` folder, for example:

```text
channels/the-footnoted/
  assets/
    brand/
      ident-card-prompt.md
      thumbnail-prompt.md
    stills/
      prompt.md
      ident-card.png
    music/
      prompt.md
      cue-1-cold-open.mp3
  videos/episode-02/manifest.yaml
```

From the episode manifest, reference the shared file relative to the episode
folder:

```yaml
visual:
  type: still
  path: ../../assets/stills/ident-card.png
```

obify allows paths that stay inside the channel folder. It still rejects
absolute paths and paths that escape the channel.

## Required Fields

`version`

Use `1`.

`title`

Human-readable episode title.

`slug`

The output file name. Example: `episode-01-shiphrah-puah` becomes
`episode-01-shiphrah-puah.mp4`.

`scenes`

The ordered list of scenes.

## Scene Fields

`id`

A unique scene name, such as `scene-01`.

`voiceover`

Path to the scene voiceover file.

`visual`

Use this when the scene has one image or clip.

`visuals`

Use this when one voiceover should have multiple visual cuts.

`transition_in`

How the scene enters. Useful options:

- `cut`
- `fade`
- `dissolve`
- `wipe_left`
- `wipe_right`
- `slide_left`
- `slide_right`

## Still Image Example

```yaml
visual:
  type: still
  path: assets/stills/03-palace.png
  fit: cover
  ken_burns: pan_right
```

## Motion Clip Example

```yaml
visual:
  type: motion
  path: assets/motion/03-palace.mp4
```

## Multiple Visuals Under One Voiceover

Use `visuals` when the narrator speaks for a long time and you want several
cuts during that same voiceover.

```yaml
scenes:
  - id: scene-04
    voiceover: assets/voiceover/04-order.mp3
    visuals:
      - type: still
        path: assets/stills/04a-pharaoh.png
        fit: cover
        duration_sec: 7.0
      - type: still
        path: assets/stills/04b-midwives.png
        fit: cover
        duration_sec: 8.0
      - type: still
        path: assets/stills/04c-babies.png
        fit: cover
        duration_sec: 6.0
```

Set `duration_sec` for production-ready timing. If any duration is missing in a
multi-visual scene, Obify infers timing internally from Whisper sentence
boundaries.

## Manual Timing

Use explicit `duration_sec` when the manifest owns timing. This is the preferred
format for generated manifests.

```yaml
scenes:
  - id: scene-04
    voiceover: assets/voiceover/04-order.mp3
    visuals:
      - type: still
        path: assets/stills/shot-12.png
        duration_sec: 8.4
        ken_burns: subtle_zoom_in
      - type: still
        path: assets/stills/shot-13.png
        duration_sec: 6.8
        ken_burns: slow_zoom_in
```

The old `pace` field has been removed. Keep timing on visuals.

For best results, write descriptions like edit instructions, not just image
labels. Include a quoted phrase from the voiceover when it helps document the
timing decision:

```yaml
description: "Pharaoh's hand makes the command threatening; covers 'if it is a son, you shall kill him'."
```

The phrase inside single quotes should appear in the voiceover transcript or be
very close to it. This helps future audit/review connect visual choices to the
narration beat.

## Text Overlays

Use overlays sparingly. They should help the viewer, not cover the video.

```yaml
title_card: The order was clear. Their answer was not.
text_overlays:
  - text: Exodus 1:17
    start_sec: 8
    duration_sec: 3
    kind: label
    position: lower
```

Overlay timing is relative to the start of that scene.

## Audio

Use `audio` for global voiceover and music settings.

```yaml
audio:
  voiceover_gain_db: 0
  voiceover_cleanup:
    enabled: true
    highpass_hz: 80
    noise_floor_db: -25
  music:
    - path: assets/music/main-bed.mp3
      start_sec: 0
      duration_sec: 40
      volume_db: -12
      fade_in_sec: 2
      fade_out_sec: 6
```

`voiceover_gain_db`

Adjusts the voiceover volume before music is mixed in. Start with `0`.

`voiceover_cleanup`

Optional light cleanup for steady background noise in voiceover files. When
enabled, obify applies FFmpeg `highpass` and `afftdn` to every scene voiceover
before concatenating scenes and mixing music.

For small AI-voice or room-noise artifacts, start with:

```yaml
voiceover_cleanup:
  enabled: true
  highpass_hz: 80
  noise_floor_db: -25
```

If the voice starts sounding watery or metallic, use a gentler value such as
`noise_floor_db: -20`.

`music`

Music can be one cue or a list of timed cues. `start_sec` is relative to the
whole episode timeline. `duration_sec` trims the cue; if omitted, the cue is
allowed to run from `start_sec` to the end of the episode.

Use `align: end` when a cue must finish exactly at the end of the rendered
episode. obify probes the cue duration and computes `start_sec` after scene,
intro, and outro durations are known.

```yaml
audio:
  music:
    - path: assets/music/final-song.mp3
      align: end
      end_offset_sec: 0
      volume_db: -8
      fade_in_sec: 5
      fade_out_sec: 10
```

For an end-aligned cue, `duration_sec` is optional. If you set it, obify uses
that trimmed playback length and still makes the cue end at `video_end -
end_offset_sec`.

Use `extend_to: end` when you want to choose the cue's start time but keep music
playing through the end of the episode. Add `loop: true` when the source file
may be shorter than the remaining timeline.

```yaml
audio:
  music:
    - path: assets/music/final-bed.mp3
      start_sec: 491
      extend_to: end
      loop: true
      volume_db: -8
      fade_in_sec: 5
      fade_out_sec: 10
```

`loop_count` is optional. If omitted while `loop: true`, FFmpeg loops the cue
indefinitely and obify trims it to the playback window. If set, the value is
passed to FFmpeg as the finite stream loop count.

## YAML Rules

YAML is sensitive to formatting.

- Use spaces, not tabs.
- Keep indentation consistent.
- Put a colon after field names.
- Put list items on lines that start with `-`.
- Match file names exactly.

When in doubt, copy a working scene and edit only the file paths and text.
