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

It also creates a local `.env` template with the provider environment variable
names Obify expects. Fill that file in locally; do not put raw provider keys in
`obify.settings.yaml`.

## Initialize User Configuration

```powershell
obify init-config
```

Creates:

```text
~/.config/obify/settings.yaml
~/.config/obify/.env
~/obify/content/channels/
```

Choose a content root:

```powershell
obify init-config --content-root "C:\Users\YourName\Desktop\Automation\content"
```

`init-config` does not overwrite existing `settings.yaml` or `.env` unless
`--force` is passed. After filling in `.env`, restart Codex or any MCP client so
the Obify server reloads provider keys.

## Create Channel

```powershell
obify create channel `
  --name "The Friday Ledger" `
  --content-mode documentary `
  --format-profile long_form_narrative `
  --channel-mode source_led
```

Creates:

```text
content/channels/the-friday-ledger/
  channel.yaml
  command.md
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
obify create channel `
  --name "The Footnoted" `
  --content-mode documentary `
  --format-profile long_form_narrative `
  --ken-burns-quality premium
```

Create a reported-news channel:

```powershell
obify create channel `
  --name "News Desk" `
  --content-mode news `
  --format-profile reported_update `
  --channel-mode discovery_led
```

Options:

```text
--name TEXT
  Human-readable channel name. Required when CHANNEL_SLUG is omitted; Obify
  derives the channel folder slug from this value.

--content-mode [documentary|storytelling|fictional|news]
  Default editorial profile for episodes in this channel.

--format-profile [long_form_narrative|reported_update|explainer|market_explainer|macro|tech_review|educational_explainer|sports_report|recap|timeline]
  Default episode format for this channel.

--channel-mode [discovery_led|source_led]
  How episodes are chosen. `discovery_led` lets research create a ranked topic
  shortlist inside the channel beat, then you select one with
  `obify discover select --topic N`. `source_led` expects the user to supply the
  episode material, topic, product, lesson, or story.

--ken-burns-quality [standard|premium]
  Default still-image motion quality for the channel.
```

These write channel-level editorial defaults to `channel.yaml`:

```yaml
content:
  mode: news
  default_format: reported_update
channel:
  mode: discovery_led
  beat: Describe the recurring subject area this channel covers.
research:
  discovery:
    depth: standard
    max_topics: 5
  selected_topic:
    depth: deep
publishing:
  youtube:
    thumbnail:
      default_brief: cinematic, evidence-led, high-contrast documentary thumbnail
      default_count: 1
      public_figures:
        enabled: true
        require_episode_relevance: true
        policy: Use public figures only when they are central to the episode. Avoid fake events, fake documents, implied endorsements, or misleading evidence.
    description:
      include_sources: true
      max_sources: 5
```

Individual episodes can still override the channel default in `story.md` with
`content_mode` and `format_profile`.

After creating a channel, Obify writes `command.md` next to `channel.yaml`.
That guide lists the common commands with short explanations, including the
individual asset generation commands. It includes `obify research run` before
script development for every channel because source-led documentary and
storytelling episodes still use channel research priorities. For discovery-led
channels, it also includes topic discovery and selection before research.
`obify discover topics` and `obify research run` stamp `reporting_cutoff` into
`story.md` when a news story does not already have one.

## Discover Topics

```powershell
obify discover topics episode-01
```

Runs a shortlist discovery pass for a discovery-led channel and writes
`cache/research/topics.md` plus `cache/research/topics.json`. The default topic
count comes from `research.discovery.max_topics` in `channel.yaml` or
`settings.yaml`. Use `--limit` when you want a different shortlist size for one
run.

You can narrow the scan without replacing the channel beat:

```powershell
obify discover topics episode-01 --query "rare earth export controls" --limit 5
```

After reviewing the shortlist, select the episode topic by number:

```powershell
obify discover select episode-01 --topic 2
```

Selection writes a `Discovery Result` section into `research.md`. Then run GPT
Researcher on that selected topic before script development:

```powershell
obify research run episode-01
obify script develop episode-01
```

If you already know the episode topic, skip topic discovery. Put the episode
seed in `story.md`, research direction in `research.md`, and supplied links or
documents in `source-material.md`, then run:

```powershell
obify research run episode-01
obify script develop episode-01
```

## Create Video

```powershell
obify create video the-footnoted --title "Episode 01"
```

Creates:

```text
content/channels/the-footnoted/videos/episode-01/
  story.md
  research.md
  production.md
  source-material.md
  obify.yaml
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

`script.md` is not created at this step. Run `obify script develop ...` after
filling in `story.md`, or write `script.md` yourself if you already have a
production script.

Obify derives the episode folder slug from `--title`. For example,
`--title "Episode 01"` creates `videos/episode-01/`. You can still pass an
explicit slug for compatibility:

```powershell
obify create video the-footnoted episode-01-shiphrah-puah --title "Episode 01"
```

## Timeline Export

Export the final edit timeline after the video has been built:

```powershell
obify timeline export episode-01
```

Creates:

```text
cache/timeline/
  timeline.json
  timeline.md
```

The publishing package should use `timeline.json` for exact YouTube chapter
start times. These times come from the assembled edit timeline instead of rough
script estimates.

## Publish Package

Create the YouTube upload package:

```powershell
obify publish plan episode-01
```

This runs the configured Publisher agent. Obify does not create a deterministic
fallback package for this step; if the planning provider is unavailable or
returns invalid structured data, the command fails.

Add an episode-specific packaging brief when needed:

```powershell
obify publish plan episode-01 --brief "Focus on the betrayal angle and make the thumbnail feel cinematic"
```

Brief priority:

```text
1. `obify publish plan --brief "..."`
2. episode `obify.yaml` under `publishing.youtube.thumbnail.default_brief`
3. channel `channel.yaml` under `publishing.youtube.thumbnail.default_brief`
4. Obify default
```

Public figures may be used in thumbnail prompts when they are central to the
episode. The generated channel config enables this with a guardrail policy that
avoids fake events, fake documents, implied endorsements, and misleading
evidence.

Creates:

```text
publish/
  youtube-package.json
  youtube-package.md
  thumbnail-prompt.md
```

The agent package includes title options, selected title, description, tags,
hashtags, chapters when available, source links when available, pinned comment,
SEO notes, upload checklist, and a thumbnail prompt.

Generate the thumbnail image:

```powershell
obify publish thumbnail episode-01
```

By default, this generates one image unless the channel or episode sets
`publishing.youtube.thumbnail.default_count`:

```text
assets/thumbnails/thumbnail-01.png
```

Generate multiple options:

```powershell
obify publish thumbnail episode-01 --count 3
```

This writes:

```text
assets/thumbnails/thumbnail-01.png
assets/thumbnails/thumbnail-02.png
assets/thumbnails/thumbnail-03.png
```

Review the upload package:

```powershell
obify publish review episode-01
```

Finalize upload-ready files:

```powershell
obify publish package episode-01
```

Run the whole publishing flow:

```powershell
obify publish all episode-01
```

## Script Validate

```powershell
obify script validate episode-folder-name
```

Checks `script.md` before planning. It validates frontmatter, scene headings,
required `Voiceover:` blocks, and reports missing visual direction as warnings.
Recurring scene characters can be declared with a `Characters:` block and are
carried into the production plan. Optional `Voiceover TTS:` blocks are carried
forward as provider-ready voice prompts when they preserve the clean
`Voiceover:` text and avoid non-vocal tags. Deprecated `Voiceover Direction:`
blocks may still be parsed from older scripts, but generation no longer compiles
them.

## Script Develop

```powershell
obify script develop story.md
```

Develops a raw `story.md` into an Obify-ready `script.md`, replacing any existing
`script.md` beside the story after the new script passes validation. The input
can be a direct `story.md` path, an episode folder containing `story.md`, or an
episode slug resolved under `content_root`. This uses the configured
story-development agent configured under `planning`. If the agent cannot run or
returns invalid output, the command fails instead of writing a deterministic
fallback script.

Generated scripts include frontmatter identifying the model in `provider:model`
format, for example `generated_by: anthropic:claude-sonnet-4-6`.

Useful options:

```powershell
obify script develop episode-04-widow-of-zarephath
obify script develop path\to\episode-folder
obify script develop story.md --output custom-script.md
obify script develop story.md --dry-run
```

Try the example:

```powershell
obify script develop examples/story-development-video/story.md
```

Run the free story-development smoke:

```powershell
obify script smoke
```

The command validates the rendered script with the normal Obify script parser
before writing. In intelligent mode, parser or validation failures are sent back
through the agent repair loop before Obify accepts the draft. Agent diagnostics
are written under `cache/development/development.*.json` beside the source story
file.

Story development follows the channel quality strategy in `channel.yaml`:

```yaml
development:
  visual_strategy:
    stills:
      max_per_scene: null
    motion:
      mode: selective
      target_per_episode: 4
    video:
      mode: selective
      target_per_episode: 3
  audio_strategy:
    music:
      target_tracks: 2
    sfx:
      target_cues: 6
```

These are quality/cost targets, not creative quotas. Use `mode: off` to disable
motion/video; use `mode: unlimited` or `max_per_scene: null` when useful beats
should not be capped. `obify.settings.yaml` can still define
`planning.development` as the global fallback for channels without their own
strategy.

## Plan

```powershell
obify plan episode-folder-name
```

Creates a production plan from `script.md`, `obify.yaml`, and channel defaults.
The default output is:

```text
cache/planning/plan.json
```

Check planning readiness:

```powershell
obify plan readiness episode-folder-name
```

Run the planning smoke fixture for free:

```powershell
obify plan smoke
```

Planning is local and does not call an LLM. The intelligent work happens earlier
in `obify script develop`, where `story.md` becomes `script.md`.

Preview the plan without writing a file:

```powershell
obify plan episode-folder-name --dry-run
```

Write to a custom path:

```powershell
obify plan episode-folder-name --output cache/planning/draft-plan.json
```

Inspect plan status before compiling it:

```powershell
obify plan inspect episode-folder-name
obify plan status episode-folder-name
```

`plan status` checks whether `script.md`, `plan.json`, and `manifest.yaml` are
aligned before generation.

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

`manifest compile` writes planning provenance into the manifest so generation
and rendering can detect stale plans:

```yaml
provenance:
  source_plan: cache/planning/plan.json
  plan_hash: sha256:...
  compiled_at: "..."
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

Sync the character registry from `script.md` or `cache/planning/plan.json`:

```powershell
obify characters sync episode-folder-name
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
obify generate all episode-folder-name --scene scene_01 --max-cost 10
```

`generate all` requires `manifest.yaml` to contain current plan
provenance before non-dry-run provider execution. This prevents stale or manual
manifests from triggering paid calls.

When generated stills name recurring characters, non-dry-run generation also
requires approved character references. Define them in `characters.yaml`,
`inputs/references/characters.yaml`, or at channel level in
`inputs/references/characters.yaml`. Dry-runs remain available without approved
reference files.

The full pipeline runs in this order:

```text
voiceover -> stills -> music -> sfx -> motion
```

Use `--scene scene_01` to generate only the assets needed by one scene while
iterating. Scoped summaries are written to
`cache/generation/scenes/<scene_id>/summary.json`.

Run only one asset family:

```powershell
obify generate voiceover episode-folder-name
obify generate stills episode-folder-name
obify generate music episode-folder-name
obify generate sfx episode-folder-name
obify generate motion episode-folder-name
```

Each of these commands also requires current plan provenance before a non-dry-run
provider call.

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

Batch generation uses the same current-plan provenance check for each video.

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
      model_id: eleven_v3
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
      image_model: openai/gpt-image-2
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
obify build episode-folder-name --scene scene_01
```

Renders the MP4. Non-dry-run builds require `manifest.yaml` to contain current
plan provenance, the same gate used by `generate all`.

`--scene` renders one scene through the production renderer, including
Remotion visuals and overlapping voiceover, music, ambience, and SFX.
Unrelated assets are not required, but earlier scenes need measured timing
or manifest duration hints so overlapping audio can be positioned accurately.
The MP4 is written to `cache/build/scenes/<scene_id>.mp4`.

Force a fresh render:

```powershell
obify build episode-folder-name --force
```

Completed renders write:

```text
cache/render/summary.json
```

The render summary includes the render run ID, manifest hash, source plan hash,
output path, output size, duration, renderer, and render time.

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
compile timestamp, renderer, and render timing metadata.

## Production Status

```powershell
obify production status episode-folder-name
```

Checks the full release chain for one video:

- `script.md`
- current `cache/planning/plan.json`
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
video manifest to contain current plan provenance.

Stop on the first failure:

```powershell
obify batch channel-name --fail-fast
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
obify shorts create episode-01-shiphrah-puah --strategy ai --count 3 --max-duration 58 --force
```

## YouTube Shorts

Create Shorts from an existing episode manifest:

```powershell
obify shorts create episode-folder-name --strategy ai --count 3 --max-duration 58 --force
```

Run individual stages when you want review control:

```powershell
obify shorts plan episode-folder-name --strategy ai --count 5 --max-duration 58 --force
obify shorts compile episode-folder-name --selected short-01 --force
obify shorts build episode-folder-name --selected short-01 --force
obify shorts qa episode-folder-name --selected short-01
obify shorts package episode-folder-name --selected short-01 --force
```

See `docs/31-shorts.md` for the full layout and QA rules.
