# Production channel pilot runbook

Use this after the isolated provider acceptance channel is green. The pilot path
is for one real channel episode, but it still behaves like a safety gate, not a
bulk production command.

## Goal

Prove that a real channel can run through the clean V2 contract:

- configured providers load from Obify settings
- image, voiceover, music, and SFX assets are generated or imported
- visual quality review and repair are enforced when configured
- templates are directed and checked for readiness
- FFmpeg or the selected renderer creates scene segments
- final assembly and audio mix are produced
- automated review passes with zero warnings
- a human approval record marks the episode publish-approved

## Recommended command

```powershell
obify pilot run C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\the-footnoted\videos\episode-001 --approve --note "Production channel pilot approved."
```

The command runs with these defaults:

- `production-mode=ffmpeg`
- render execution enabled
- rendered assembly required
- automated review required
- zero-warning review required
- approval allowed only after the zero-warning gate passes

Reruns reuse existing non-empty files in `cache/assets` for voiceover, image,
video, music, and SFX instead of calling paid providers again. Use `obify
resume` after an interrupted run when you want to continue from the latest
persisted pipeline checkpoint.

When an episode has `inputs.inherit_channel_existing_assets: true`, Obify checks
for matching existing media before generating new visuals. The order is:

```text
explicit visual_sources/media_sources
episode assets/stills and assets/video
channel assets/stills and assets/video
generation provider
```

Existing media must match scene wording through the filename. Unrelated files
are ignored so Obify can generate a more suitable visual instead.

## Useful options

```powershell
obify pilot run <episode> --require-media-ready
```

Use this when the episode depends on local creator-supplied media and missing
files should block the pilot.

```powershell
obify pilot run <episode> --require-template-ready
```

Use this when template assignment and slot coverage must be ready before render.

```powershell
obify pilot run <episode> --production-mode hybrid
```

Use this when the episode may route some scenes through After Effects or other
template renderers while still allowing FFmpeg/static scenes.

```powershell
obify pilot run <episode> --research-backed
```

Use this for documentaries, news, history, true-story, or explainer episodes
where the script must stay tied to a normalized `ResearchDossier`. This blocks
before render/provider spend unless `cache/plans/research-dossier.json` is
source-grounding ready. It also writes:

```text
cache/reviews/research-backed-pilot.json
```

When using Codex image generation during development, generate or approve images
first and keep them in episode/channel media folders. Obify then consumes them
through `visual_sources` or `inputs.inherit_channel_existing_assets: true`, so
the pipeline still sees them as normal reusable production assets.

```powershell
obify pilot run <episode> --allow-warnings
```

Use this only for diagnosis. It allows a passed automated review with warnings,
but it cannot be combined with `--approve`.

## Expected success output

The important lines are:

```text
pilot: <episode>
run: completed assembly=dist/final.audio.mp4
review: passed warnings=0 errors=0
provider assets: ...
visual quality: ...
audio mix: status=mixed ...
review: passed - Review passed with 0 warning(s).
approval: cache/reviews/human-approval.json
publish gate: status=publish_approved technical=true creative=true publishable=true
```

## After the pilot

Inspect the same episode:

```powershell
obify inspect <episode>
```

Then review these artifacts before treating the channel as production-ready:

```powershell
Get-Content <episode>\cache\plans\review-report.json
Get-Content <episode>\cache\plans\visual-quality-plan.json
Get-Content <episode>\cache\reviews\audio-mix.json
Get-Content <episode>\cache\reviews\human-approval.json
```

The pilot is complete only when automated review is clean and the human approval
record shows `publish_approved`.

## Proof Episode Check

After a longer source-grounded episode has rendered and been approved, validate
the publish proof:

```powershell
obify proof video <episode>
```

The proof gate checks:

- voiceover-backed timing
- real or reusable visual media, not placeholders
- visual quality review approval
- final audio mix status
- source-grounding readiness for factual episodes
- clean automated review
- creator approval
- expected proof duration

It writes:

```text
cache/reviews/proof-video.json
```

For development runs that use Codex image generation, keep generated proof
images in episode/channel media folders so Obify imports or reuses them through
the normal media path.

Images do not need exact Obify-controlled filenames. Use human-readable scene
words such as `elijah-dry-brook.png` or configure explicit `visual_sources` when
a scene must use a specific file.

Before spending provider credits on a long proof, run the no-spend assembly dry
run:

```powershell
obify proof assembly-dry-run <episode>
```

This runs through planning, media selection, visual asset decisions, and asset
import. It should show imported real visual media before the real render:

```text
proof assembly dry-run: ready_for_provider_render
visual media: real=1 placeholder=0 imported=1 cached=0
asset decisions: import=1 generate=0 cache=0 blocked=0
```

The report is written to:

```text
cache/reviews/proof-assembly-dry-run.json
```
