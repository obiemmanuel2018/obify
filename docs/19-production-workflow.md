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
tracks the real narration instead of the script hint.

Non-dry-run generation stops before provider calls if `manifest.yaml` has no
approved-plan provenance or was compiled from a stale plan. Use
`--allow-unapproved-plan` only for manual recovery or local experiments.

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
and render time. Channel-wide `obify batch` enforces the same provenance guard
for every video unless `--allow-unapproved-plan` is passed.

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
renderer. Then watch the full MP4. Automated QA catches technical defects; human
review still decides whether the video is good.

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
generation summary, generated files, render summary, QA report, and final MP4.
When a check is blocked, it prints the next command to run.

`production report` writes the same status as JSON so release tools and channel
dashboards can consume it.
