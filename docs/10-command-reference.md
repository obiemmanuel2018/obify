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
  assets/
    brand/
    stills/
    motion/
    music/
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
  manifest.yaml
  assets/
    voiceover/
    stills/
    motion/
    music/
  output/
  cache/
```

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

## Manifest Audit

```powershell
obify manifest audit episode-folder-name
```

Checks transcript anchors, music cue timing, and referenced assets without
calling the agent.

Write a markdown report beside the episode manifest:

```powershell
obify manifest audit episode-folder-name --write-report
```

## Manifest Inspect

```powershell
obify manifest inspect episode-folder-name
```

Reviews generated manifest quality from `manifest.yaml` and cached staged
artifacts. It reports visual asset coverage, omitted episode-local visuals,
high visual reuse, low `fit_score` shots, scene duration alignment, and music
cue timing.

By default, low-fit reporting uses `manifest.min_fit_score` from
`obify.settings.yaml`:

```yaml
manifest:
  min_fit_score: 0.8
```

Override the threshold for one inspection:

```powershell
obify manifest inspect episode-folder-name --low-fit 0.75
```

## Manifest Generate

```powershell
obify manifest generate episode-folder-name
```

Runs staged Claude/Anthropic manifest generation and writes `manifest.yaml`.
The stages are:

```text
episode analysis -> shot plan -> music plan -> compiler -> audit
```

Generation also writes inspectable stage artifacts:

```text
cache/manifest/episode-analysis.json
cache/manifest/shot-plan.json
cache/manifest/music-plan.json
```

Generated manifests start with provenance comments:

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
# usage_total:
#   input_tokens: 5570
#   output_tokens: 1820
#   total_tokens: 7390
# prompt_hash: sha256:abc123
# audit_status: pass
# visual_asset_coverage: 49/60
```

These comments are for review/debugging only and are not part of the manifest
schema. Token usage appears only when the provider reports usage metadata
through LangChain.

Check readiness without making an API call:

```powershell
obify manifest generate episode-folder-name --dry-run
```

Override prompt files when they are not named `prompt.md`:

```powershell
obify manifest generate episode-folder-name `
  --music-prompt path/to/music.md `
  --stills-prompt path/to/stills.md `
  --video-prompt path/to/video.md
```

`--still-prompt` is an alias for `--stills-prompt`; `--motion-prompt` is an
alias for `--video-prompt`.

## Manifest Repair

```powershell
obify manifest repair episode-folder-name
```

Recompiles `manifest.yaml` from cached staged artifacts. This default is the
same as:

```powershell
obify manifest repair episode-folder-name --stage compiler
```

Use this after changing compiler logic or manually editing cached plan JSON.
It does not call the agent.

Repair only visual planning:

```powershell
obify manifest repair episode-folder-name --stage shot-plan
```

This loads cached `episode-analysis.json` and `music-plan.json`, reruns only
the shot-plan agent stage, writes a new `shot-plan.json`, then recompiles and
audits `manifest.yaml`.

Repair only music planning:

```powershell
obify manifest repair episode-folder-name --stage music-plan
```

This loads cached `episode-analysis.json` and `shot-plan.json`, reruns only the
music-plan agent stage, writes a new `music-plan.json`, then recompiles and
audits `manifest.yaml`.

Prompt overrides also work with repair:

```powershell
obify manifest repair episode-folder-name --stage shot-plan --stills-prompt path/to/stills.md
obify manifest repair episode-folder-name --stage music-plan --music-prompt path/to/music.md
```

## Manifest Settings

`obify.settings.yaml` can tune manifest generation:

```yaml
manifest:
  asset_coverage: flexible
  min_fit_score: 0.8
  models:
    shot_plan: anthropic:claude-sonnet-4-6
```

`asset_coverage: flexible` lets generation complete even when some
episode-local visual assets are not selected. Omitted assets are written into
the generated manifest header.

`min_fit_score` tells the shot planner what visual match score to target and
sets the default threshold used by `obify manifest inspect`.

`manifest.models` can override the model used by individual manifest stages.
Any stage not listed falls back to `agent.model`:

```yaml
agent:
  model: openai:gpt-5.4

manifest:
  models:
    episode_analysis: openai:gpt-5.4
    shot_plan: anthropic:claude-sonnet-4-6
    music_plan: openai:gpt-5.4-mini
```

## Build

```powershell
obify build episode-folder-name
```

Renders the MP4.

Force a fresh render:

```powershell
obify build episode-folder-name --force
```

## QA

```powershell
obify qa episode-folder-name
```

Checks the rendered MP4.

## Batch Render

```powershell
obify batch channel-name
```

Renders all videos in a channel.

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
obify --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml" manifest generate episode-02 --dry-run
```

Wrong:

```powershell
obify build my-video --content-root C:/videos
obify manifest generate episode-02 --dry-run --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml"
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
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
```

Make the `.env` mapping explicit in `obify.settings.yaml`:

```yaml
agent:
  api_key_env:
    anthropic: ANTHROPIC_API_KEY
    openai: OPENAI_API_KEY
```

Manifest generation model examples:

```yaml
agent:
  model: anthropic:claude-sonnet-4-6
```

```yaml
agent:
  model: openai:gpt-5.4
```

Provider-prefixed model names are passed to LangChain. Do not put raw API keys
in `obify.settings.yaml`; use `.env` and `agent.api_key_env`. If manifest
stages use different providers, set the matching provider keys in `.env`, for
example both `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`.

Episode names are resolved under `content_root`:

```text
<content_root>/channels/*/videos/<episode-name>
```

So this works when `content_root` points at your content folder and exactly one
channel contains the episode:

```powershell
obify manifest generate episode-02-naamans-slave-girl --dry-run
```

## Useful Daily Commands

```powershell
obify inspect episode-01-shiphrah-puah
obify validate episode-01-shiphrah-puah
obify build episode-01-shiphrah-puah --force
obify qa episode-01-shiphrah-puah
```
