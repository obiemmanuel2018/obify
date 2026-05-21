# Command Reference

Run commands from the obify software folder after activating the virtual
environment:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

## Initialize Workspace

```powershell
obify init .
```

Creates:

```text
obify.settings.yaml
content/
  channels/
```

You can also pass a directory:

```powershell
obify init "C:\Users\YourName\Desktop\Automation"
```

`init` does not overwrite an existing `obify.settings.yaml`.

## Create Channel

```powershell
obify create channel the-footnoted --name "The Footnoted"
```

Creates:

```text
content/channels/the-footnoted/
  channel.yaml
  inputs/
    brand/
    references/
    existing-assets/
  assets/
    brand/
    references/
      characters/
    stills/
    motion/
    music/
    sfx/
  videos/
```

Use premium Ken Burns quality:

```powershell
obify create channel the-footnoted --name "The Footnoted" --ken-burns-quality premium
```

## Create Video

```powershell
obify create video the-footnoted episode-01-shiphrah-puah --title "Episode 01"
```

Creates:

```text
content/channels/the-footnoted/videos/episode-01-shiphrah-puah/
  script.md
  obify.yaml
  manifest.yaml
  inputs/
    references/
    brand/
    existing-assets/
  assets/
    references/
      characters/
    voiceover/
    stills/
    motion/
    music/
    sfx/
    captions/
    thumbnails/
  output/
  cache/
```

## Script Validate

```powershell
obify script validate episode-folder-name
```

Checks `script.md` before planning. It validates frontmatter, scene headings,
required `Voiceover:` blocks, and reports missing visual direction as warnings.
Recurring scene characters can be declared with a `Characters:` block and are
carried into the production plan.

## Plan

```powershell
obify plan episode-folder-name
```

Creates a production plan from `script.md`, `obify.yaml`, and channel defaults.
The planner mode comes from `planning.planner` in settings unless overridden.
The default is `intelligent` with deterministic fallback, so local/offline runs
still produce a reviewable plan when LangChain readiness is not satisfied.
The default output is:

```text
cache/planning/plan.json
```

Choose a planner mode explicitly:

```powershell
obify plan episode-folder-name --planner deterministic
obify plan episode-folder-name --planner intelligent
```

Check planning readiness before running the intelligent planner:

```powershell
obify plan readiness episode-folder-name --planner intelligent
```

Run the planning smoke fixture for free:

```powershell
obify plan smoke
```

Run a live intelligent planning smoke only when you are ready to call the
configured LangChain provider:

```powershell
obify plan smoke --live
```

`intelligent` uses the LangChain planning agent configured under `planning`
in `settings.yaml`. The agent can inspect the script, project defaults, and
required output schema through tools. It can also extract top-level character
directions from narration, link scenes to those character IDs, and write a draft
`inputs/references/characters.yaml` registry for the reference approval workflow.
Before a live run, Obify checks the API key environment variable, LangChain
`create_agent`, LangChain tools, and the provider package. If the agent fails and
`planning.fallback` is
`deterministic`, Obify writes a deterministic plan and prints the fallback
reason. Set `planning.fallback: fail` when production runs should stop instead.
Agent input, raw attempts, and final errors are written under
`cache/planning/intelligence.*.json`; API key values are not written.

Preview the plan without writing a file:

```powershell
obify plan episode-folder-name --dry-run
```

Write to a custom path:

```powershell
obify plan episode-folder-name --output cache/planning/draft-plan.json
```

Inspect and approve the plan before compiling it:

```powershell
obify plan inspect episode-folder-name
obify plan approve episode-folder-name
obify plan status episode-folder-name
```

Approval writes `cache/planning/approved.json` with the current plan hash. If
`plan.json` changes after approval, inspect and approve it again. `plan status`
checks whether `script.md`, `plan.json`, `approved.json`, and `manifest.yaml`
are aligned before generation.

## Health Check

```powershell
obify doctor
```

Checks whether FFmpeg and FFprobe are available.

## Inspect

```powershell
obify inspect episode-folder-name
```

Fast preparation check. No render, no transcription, no agent call.

## Validate

```powershell
obify validate episode-folder-name
```

Checks the manifest and assets more deeply.

## Manifest Compile

```powershell
obify manifest compile episode-folder-name --force
```

`manifest compile` requires a matching `cache/planning/approved.json` approval
marker before writing `manifest.yaml`. Approved compiles also write planning
provenance into the manifest:

```yaml
provenance:
  source_plan: cache/planning/plan.json
  plan_hash: sha256:...
  approved_at: "..."
  compiled_at: "..."
  planner_mode: intelligent
```

For emergency/manual workflows, bypass the approval gate explicitly:

```powershell
obify manifest compile episode-folder-name --force --allow-unapproved
```

## Generation Report

```powershell
obify generate report episode-folder-name
```

Reads `cache/generation/summary.json` and reports provider usage, model usage,
job counts, run ID, estimated successful generation cost, and the timing source
used by timed jobs. If generated stills used character locking, it also lists
the locked characters, lock strength, approved state, and reference image count
per still job.

## Character References

Plan the character registry from `script.md` or `cache/planning/plan.json`:

```powershell
obify characters plan episode-folder-name
```

Check whether character references are ready for still generation:

```powershell
obify characters status episode-folder-name
```

Generate candidate reference images:

```powershell
obify characters generate episode-folder-name
obify characters generate episode-folder-name --provider fake
```

Approve a candidate image:

```powershell
obify characters approve episode-folder-name shiphrah
```

The default candidate path is:

```text
assets/references/characters/<character-id>/candidate.png
```

Approval copies that image to:

```text
assets/references/characters/<character-id>/approved.png
```

and updates `inputs/references/characters.yaml` with `approved: true`.

## Cache Clean

Preview cache cleanup:

```powershell
obify cache clean episode-folder-name --generation --dry-run
```

Clean selected cache areas:

```powershell
obify cache clean episode-folder-name --planning
obify cache clean episode-folder-name --generation
obify cache clean episode-folder-name --qa
obify cache clean episode-folder-name --ops
```

Clean all known cache areas:

```powershell
obify cache clean episode-folder-name --all
```

Compiles `cache/planning/plan.json` into `manifest.yaml` for the script-first
workflow. `--force` is required when `manifest.yaml` already exists.

Preview without writing:

```powershell
obify manifest compile episode-folder-name --dry-run
```

Use custom paths:

```powershell
obify manifest compile episode-folder-name `
  --plan cache/planning/draft-plan.json `
  --output manifest.generated.yaml
```

## Generation Readiness

```powershell
obify generate readiness episode-folder-name
```

Checks the compiled manifest before paid provider calls. It reports generated
asset counts, pending/skipped status counts, provider routing, missing API key
environment variables, required prompts, output folders, and motion source
dependencies. Pending generated stills with character IDs are blocked unless
their character references are approved; `high` locks also require at least one
approved reference image.

Check a fake-provider smoke run:

```powershell
obify generate readiness episode-folder-name --provider fake
```

Treat existing outputs as pending when you plan to overwrite them:

```powershell
obify generate readiness episode-folder-name --force
```

## Render Readiness

```powershell
obify render readiness episode-folder-name
```

Checks the compiled manifest and generated assets before final MP4 build. It
assembles the scene list, verifies non-empty voiceover/visual/music/SFX files,
checks positive durations, validates output settings, and reports audio cues
that extend past the final frame.

## Asset Generation

Use `obify generate` when `manifest.yaml` declares generated voiceovers,
generated stills, generated music, generated sound effects, or generated motion
clips.

Preview declared generation jobs:

```powershell
obify generate plan episode-folder-name
```

Estimate pending provider cost before running:

```powershell
obify generate cost episode-folder-name
```

If `cache/timing/voiceover.json` exists, timed jobs such as motion, music beds,
and timed SFX are costed from measured voiceover durations. Otherwise the
estimate falls back to script/manifest duration hints.

Generate every pending asset in dependency order:

```powershell
obify generate all episode-folder-name --max-cost 10
```

`generate all` requires `manifest.yaml` to contain current approved-plan
provenance before non-dry-run provider execution. This prevents stale or manual
manifests from triggering paid calls. For local/manual recovery only:

```powershell
obify generate all episode-folder-name --allow-unapproved-plan
```

When generated stills name recurring characters, non-dry-run generation also
requires approved character references. Define them in `characters.yaml`,
`inputs/references/characters.yaml`, or at channel level in
`inputs/references/characters.yaml`. Dry-runs remain available without approved
reference files.

The full pipeline runs in this order:

```text
voiceover -> stills -> music -> sfx -> motion
```

Run only one asset family:

```powershell
obify generate voiceover episode-folder-name
obify generate stills episode-folder-name
obify generate music episode-folder-name
obify generate sfx episode-folder-name
obify generate motion episode-folder-name
```

Each of these commands also requires current approved-plan provenance before a
non-dry-run provider call. Use `--allow-unapproved-plan` only for manual
recovery or local experiments.

Generated music is declared on `audio.music[]`; the same `path` is both the
provider output target and the file used later by the renderer:

```yaml
audio:
  music:
    - path: assets/music/main-bed.mp3
      role: bed
      duration_sec: 58
      loop: true
      volume_db: -16
      generation:
        provider: elevenlabs_music
        model: music_v1
        prompt: cinematic warm documentary underscore, no vocals
```

When Obify compiles a plan, identical generated music cues reuse the same
audio file when their provider, model, prompt, and generation duration match.
The cues can still have different `scene_id`, `start_sec`, volume, and render
placement. Hand-written manifests are also protected: duplicate generated audio
jobs are copied from the first matching output instead of calling the provider
again.

Generated sound effects are declared on `audio.sound_effects[]`; `audio.sfx[]`
is accepted as a short alias:

```yaml
audio:
  sound_effects:
    - path: assets/sfx/scene-03-impact.mp3
      start_sec: 12.4
      duration_sec: 2
      volume_db: -8
      prompt_influence: 0.4
      generation:
        provider: elevenlabs_sfx
        model: eleven_text_to_sound_v2
        prompt: cinematic trailer impact braam with a short metallic tail
```

By default, each job uses the provider declared in the manifest or inherited
from channel defaults. Use `--provider` only when you deliberately want to
force every pending job in that command to one provider:

```powershell
obify generate all episode-folder-name --provider fake
```

Provider retries use `generation.retry` from settings. Override them for one
run when needed:

```powershell
obify generate all episode-folder-name `
  --retry-attempts 5 `
  --retry-delay 0.5 `
  --retry-backoff 1.5
```

Batch generation runs the same pipeline for each video in a channel:

```powershell
obify batch-generate channel-name --max-cost 25 --fail-fast
```

Use `--allow-unapproved-plan` with `batch-generate` only when deliberately
running manifests that were not compiled from approved plans.

Completed non-dry-run generation writes an audit summary:

```text
cache/generation/summary.json
```

The summary includes job status counts, provider and model, retry attempts,
provider job id when available, input hash, output path, error details, and
per-job estimated cost.

### Provider Smoke Test

The repo includes a tiny one-scene provider smoke test at
`examples/smoke-video`. It exercises the full generation pipeline in one run:
ElevenLabs voiceover, fal stills, ElevenLabs music, ElevenLabs sound effects,
and a 5-second fal Kling motion clip.

Set provider keys in your shell or `.env` first:

```powershell
$env:ELEVENLABS_API_KEY = "..."
$env:FAL_KEY = "..."
```

Preview the jobs and estimated cost:

```powershell
obify generate plan examples/smoke-video
obify generate cost examples/smoke-video
```

Run the single paid smoke test:

```powershell
obify generate all examples/smoke-video --force --max-cost 2
```

The generated files are written under `examples/smoke-video/assets/`, and the
generation audit is written to:

```text
examples/smoke-video/cache/generation/summary.json
```

After generation succeeds, render the smoke video:

```powershell
obify build examples/smoke-video --force
```

The rendered MP4 is written under `examples/smoke-video/output/`.

## Smoke Test

Preview the official smoke workflow for free:

```powershell
obify smoke run
```

Run the paid live smoke:

```powershell
obify smoke run examples/smoke-video --live --force --max-cost 2
```

The live smoke calls ElevenLabs and fal providers, renders the final MP4, and
writes `cache/qa/report.json`.

## Generation Provider Settings

Generated source assets are configured under `generation`:

```yaml
generation:
  providers:
    elevenlabs:
      api_key_env: ELEVENLABS_API_KEY
      base_url: https://api.elevenlabs.io
      voice_id: JBFqnCBsd6RMkjVDRZzb
      model_id: eleven_multilingual_v2
    elevenlabs_music:
      api_key_env: ELEVENLABS_API_KEY
      base_url: https://api.elevenlabs.io
      model_id: music_v1
      output_format: mp3_44100_128
      force_instrumental: true
    elevenlabs_sfx:
      api_key_env: ELEVENLABS_API_KEY
      base_url: https://api.elevenlabs.io
      model_id: eleven_text_to_sound_v2
      output_format: mp3_44100_128
      prompt_influence: 0.3
    fal:
      api_key_env: FAL_KEY
      image_model: fal-ai/flux/schnell
      image_size: landscape_16_9
      image_reference_argument: image_urls
      image_reference_mode: list
      motion_model: fal-ai/kling-video/v2.1/master/image-to-video
      motion_aspect_ratio: "16:9"
      motion_cfg_scale: 0.5
  retry:
    max_attempts: 3
    initial_delay_sec: 1.0
    backoff_factor: 2.0
```

Put `ELEVENLABS_API_KEY` and `FAL_KEY` in `.env` or your shell. Do not store
raw provider secrets in `obify.settings.yaml`. `elevenlabs_music` uses the
official Eleven Music API; `elevenlabs_sfx` uses the official Sound Effects
API. Both require a paid ElevenLabs account for API generation.

The default fal motion model is Kling 2.1 Master image-to-video. Quote YAML
aspect ratios like `"16:9"` or `"9:16"` so they remain strings.

For character-locked stills, use a reference-capable fal image model and set
`image_reference_argument` / `image_reference_mode` to the payload shape that
model expects. Obify uploads approved character reference images before the
provider call and sends the uploaded URL or URL list under that configured
argument.

## Build

```powershell
obify build episode-folder-name
```

Renders the MP4. Non-dry-run builds require `manifest.yaml` to contain current
approved-plan provenance, the same gate used by `generate all`.

Force a fresh render:

```powershell
obify build episode-folder-name --force
```

For manual recovery or local experiments only:

```powershell
obify build episode-folder-name --allow-unapproved-plan
```

Completed renders write:

```text
cache/render/summary.json
```

The render summary includes the render run ID, manifest hash, source plan hash,
approval timestamp, output path, output size, duration, renderer, and render
time.

## QA

```powershell
obify qa episode-folder-name
```

Checks the rendered MP4 and writes `cache/qa/report.json`. QA requires
`cache/render/summary.json` from the latest build and verifies that its manifest
hash still matches the current `manifest.yaml`.

For manual recovery or local experiments only:

```powershell
obify qa episode-folder-name --allow-stale-render
```

QA verifies the output file, stream presence, size, duration, resolution,
framerate, codecs, MP4-compatible container, black-frame warnings, clipping,
and near-silent audio. The QA report also includes production metadata from the
render summary: render run ID, manifest hash, source plan hash, output path,
approval timestamp, compile timestamp, planner mode, and renderer.

## Production Status

```powershell
obify production status episode-folder-name
```

Checks the full release chain for one video:

- `script.md`
- approved `cache/planning/plan.json`
- `manifest.yaml` provenance
- `cache/generation/summary.json`
- timed generation locked to measured voiceover duration
- character reference readiness for manifest scenes that use characters
- generated asset outputs
- current `cache/render/summary.json`
- `cache/qa/report.json`
- final MP4 output

If a gate is blocked, the command prints the next command to run.

Write a consolidated JSON report:

```powershell
obify production report episode-folder-name
```

Output:

```text
cache/production/report.json
```

The report includes readiness status, next command, check details, generation
run metadata, render metadata, QA metadata, manifest hash, plan hash, final
output path, cost summary, generation timing mode, character reference registry
status, scene character usage, and cue-alignment metadata for scene-anchored
music/SFX.

## Batch Render

```powershell
obify batch channel-name
```

Renders all videos in a channel. Like `build`, batch rendering requires each
video manifest to contain current approved-plan provenance.

Stop on the first failure:

```powershell
obify batch channel-name --fail-fast
```

For manual recovery or local experiments only:

```powershell
obify batch channel-name --allow-unapproved-plan
```

## List Channel State

```powershell
obify list channel-name
```

Shows which videos are rendered, skipped, or failed.

## Top-Level Options

Top-level options must appear before the command name.

Correct:

```powershell
obify --content-root C:/videos build my-video
obify --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml" plan episode-02
```

Wrong:

```powershell
obify build my-video --content-root C:/videos
obify plan episode-02 --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml"
```

Settings discovery order:

1. `--settings path/to/obify.settings.yaml`
2. `%OBIFY_HOME%/settings.yaml`
3. The nearest `obify.settings.yaml` found by walking upward from the current
   working directory
4. `~/.config/obify/settings.yaml`

Obify also loads `.env` files for API keys without overriding variables already
set in your shell:

1. `.env` beside the discovered or passed settings file
2. `.env` in the current working directory

Example `.env`:

```env
ELEVENLABS_API_KEY=...
FAL_KEY=...
```

Do not put raw API keys in `obify.settings.yaml`; use `.env` or your shell.

Episode names are resolved under `content_root`:

```text
<content_root>/channels/*/videos/<episode-name>
```

So this works when `content_root` points at your content folder and exactly one
channel contains the episode:

```powershell
obify plan episode-02-naamans-slave-girl
```

## Useful Daily Commands

```powershell
obify script validate episode-01-shiphrah-puah
obify plan episode-01-shiphrah-puah
obify plan inspect episode-01-shiphrah-puah
obify plan approve episode-01-shiphrah-puah
obify manifest compile episode-01-shiphrah-puah --force
obify plan status episode-01-shiphrah-puah
obify generate readiness episode-01-shiphrah-puah
obify generate cost episode-01-shiphrah-puah
obify generate all episode-01-shiphrah-puah --max-cost 10
obify render readiness episode-01-shiphrah-puah
obify inspect episode-01-shiphrah-puah
obify validate episode-01-shiphrah-puah
obify build episode-01-shiphrah-puah --force
obify qa episode-01-shiphrah-puah
obify production status episode-01-shiphrah-puah
obify production report episode-01-shiphrah-puah
```
