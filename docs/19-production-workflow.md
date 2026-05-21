# Production Workflow

This is the default Obify workflow for a real episode.

## 1. Create the Episode

```powershell
obify create channel the-footnoted --name "The Footnoted"
obify create video the-footnoted episode-01-shiphrah-puah --title "Episode 01"
```

This creates the video folder, `script.md`, `obify.yaml`, `manifest.yaml`,
`inputs/`, `assets/`, `cache/`, and `output/`.

## 2. Write `script.md`

Use one scene per major beat:

```md
## Scene 01: Cold Open

Characters:
shiphrah, puah

Voiceover:
The king thought fear would be enough.

Visual:
A dark royal court, torchlight, tense atmosphere.

Motion:
Slow push toward the throne.

Music:
Sparse tense strings.

SFX:
Distant footsteps in a stone hallway.
```

When using the intelligent planner, the script can be more narration-focused.
The planner can extract recurring characters, create top-level character
directions, and link each scene to the character IDs it believes are present.
Use an explicit `Characters:` block when you want to override or constrain that
decision.

## 3. Plan

```powershell
obify script validate episode-01-shiphrah-puah
obify plan readiness episode-01-shiphrah-puah
obify plan episode-01-shiphrah-puah
obify plan inspect episode-01-shiphrah-puah
obify plan approve episode-01-shiphrah-puah
```

For a controlled pre-production check of the intelligent planner, run:

```powershell
obify plan smoke
```

Use `obify plan smoke --live` only when the configured LangChain provider key is
set and you are ready to make a paid LLM call.

Output:

```text
cache/planning/plan.json
```

Review this file with `plan inspect` to confirm provider choices, output paths,
scene IDs, and generated prompts before making a manifest. `plan approve` writes
`cache/planning/approved.json`, which is required before `manifest compile`
writes `manifest.yaml`.

If the intelligent planner returns top-level character directions, Obify also
writes a draft registry to:

```text
inputs/references/characters.yaml
```

Those entries start with `approved: false` and must go through the reference
generation and approval workflow before character-locked stills can run.

For recurring characters, define approved references before paid still
generation. Video-level references can be stored in `characters.yaml` or
`inputs/references/characters.yaml`; channel-wide references can be stored in
`content/channels/<channel>/inputs/references/characters.yaml`.

```yaml
version: 1
characters:
  - id: shiphrah
    name: Shiphrah
    description: Hebrew midwife, calm and resolute
    lock_strength: high
    approved: true
    reference_images:
      - assets/references/characters/shiphrah/approved.png
```

The managed workflow is:

```powershell
obify characters plan episode-01-shiphrah-puah
obify characters status episode-01-shiphrah-puah
obify characters generate episode-01-shiphrah-puah
obify characters approve episode-01-shiphrah-puah shiphrah
```

`characters generate` writes candidates under
`assets/references/characters/<character-id>/candidate.png`. Approval promotes
the candidate to `approved.png` and marks the registry entry ready for
character-locked still generation.

## 4. Compile Manifest

```powershell
obify manifest compile episode-01-shiphrah-puah --force
obify plan status episode-01-shiphrah-puah
```

Output:

```text
manifest.yaml
```

`manifest.yaml` is the execution contract for generation and rendering. When it
is compiled from an approved plan, it records the source plan path, plan hash,
approval time, compile time, and planner mode. `plan status` verifies that the
manifest still matches the current approved plan before generation.

## 5. Generate Assets

```powershell
obify generate readiness episode-01-shiphrah-puah
obify generate cost episode-01-shiphrah-puah
obify generate all episode-01-shiphrah-puah --max-cost 10
```

Output:

```text
assets/voiceover/
assets/stills/
assets/music/
assets/sfx/
assets/motion/
cache/generation/summary.json
```

Generation runs in dependency order:

```text
voiceover -> stills -> music -> sfx -> motion
```

When voiceover generation completes, Obify measures the generated audio and
writes `cache/timing/voiceover.json`. The motion stage uses those measured
voiceover durations when they are available, so the requested motion runtime
tracks the real narration instead of the script hint. Music beds and timed SFX
also read the same timing cache before they build generation jobs, so all paid
audio/video generation follows the same measured source of truth.

For scene-generated music and scene-generated SFX, the manifest still carries a
draft `start_sec`, but `build` snaps those cues to the measured scene timeline
before render. That keeps cue placement aligned even when the real voiceover
length drifts from the script hint.

Repeated generated music and reusable SFX are deduplicated by generation
signature. If multiple scenes ask for the same provider/model/prompt/duration,
Obify generates or materializes one audio file and lets multiple cues reference
it. Scene-specific timing, volume, and placement remain separate.

Non-dry-run generation stops before provider calls if `manifest.yaml` has no
approved-plan provenance or was compiled from a stale plan. Use
`--allow-unapproved-plan` only for manual recovery or local experiments.
Stills with character IDs also stop before provider calls unless the referenced
characters have approved reference images. Dry-runs still show the planned jobs
without requiring those files.

`obify generate readiness` performs the same character lock gate before paid
still generation. `obify generate report` surfaces character lock metadata from
the latest generation summary: characters used, lock strength, approved state,
and reference image count.

For fal still generation, Obify uploads approved character reference images and
sends the uploaded URLs using the configured `image_reference_argument` and
`image_reference_mode`. Use a reference-capable image model for production
character locks.

## 6. Render

```powershell
obify render readiness episode-01-shiphrah-puah
obify inspect episode-01-shiphrah-puah
obify validate episode-01-shiphrah-puah
obify build episode-01-shiphrah-puah --force
```

Output:

```text
output/<slug>.mp4
cache/render/summary.json
```

`build` stops before rendering if the manifest has no approved-plan provenance
or was compiled from a stale plan. The render summary records the render run ID,
manifest hash, source plan hash, output path, output size, duration, renderer,
render time, and cue-alignment state for scene-anchored music/SFX. Channel-wide
`obify batch` enforces the same provenance guard for every video unless
`--allow-unapproved-plan` is passed.

`build motion` depends on voiceover readiness as well. If the voiceover output
for a scene is missing, Obify will not guess a motion duration from the script
hint.

## 7. QA and Review

```powershell
obify qa episode-01-shiphrah-puah
```

Output:

```text
cache/qa/report.json
```

QA verifies that `cache/render/summary.json` matches the current manifest before
probing the MP4. The QA report includes the render run ID, manifest hash, source
plan hash, output path, approval timestamp, compile timestamp, planner mode, and
renderer. QA also verifies that scene-anchored music and SFX cues still match
the measured scene timeline used at render time. Then watch the full MP4.
Automated QA catches technical defects; human review still decides whether the
video is good.

## 8. Production Release Gate

```powershell
obify production status episode-01-shiphrah-puah
obify production report episode-01-shiphrah-puah
```

Output:

```text
cache/production/report.json
```

`production status` is the final operational answer to whether the video is
ready to publish. It checks the script, approved plan, manifest provenance,
generation summary, generation timing mode, character reference readiness,
generated files, render summary, QA report, and final MP4. When a check is
blocked, it prints the next command to run.

`production report` writes the same status as JSON so release tools and channel
dashboards can consume it. The generation section records whether timed jobs
were locked to measured voiceover duration or still relied on hints. The
character reference section records the registry path, per-character readiness,
and scene/still character usage. The render and QA sections also carry
cue-alignment metadata for scene-anchored music/SFX.
