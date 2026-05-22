# Production Workflow

This is the default Obify workflow for a real episode.

## 1. Create the Episode

```powershell
obify create channel the-footnoted --name "The Footnoted"
obify create video the-footnoted episode-01-shiphrah-puah --title "Episode 01"
```

This creates the video folder, `script.md`, `obify.yaml`, `manifest.yaml`,
`inputs/`, `assets/`, `cache/`, and `output/`.

## 2. Develop or Write `script.md`

If you are starting from a rough story, put it in `story.md` and run:

```powershell
obify script develop story.md
```

You can also pass the episode folder, or the episode slug when `content_root`
is configured:

```powershell
obify script develop episode-04-widow-of-zarephath
```

This writes `script.md`, replacing the previous script after the new script
passes validation. The default mode uses the LangChain
story-development agent to split the story into production scenes with
voiceover, visual prompts, motion cues, music, and SFX where useful. To avoid an
LLM call, use:

```powershell
obify script develop story.md --mode deterministic
```

The copyable free example is:

```powershell
obify script develop examples/story-development-video/story.md --mode deterministic
```

The free smoke check is:

```powershell
obify script smoke
```

The command validates its own output before writing. In intelligent mode, rendered
script parser or validation errors are sent back to the agent for repair before
the draft is accepted. Agent input, raw attempts, and errors are stored under
`cache/development/development.*.json`.

Use script-development budgets in `obify.settings.yaml` to control paid
generation cues before they reach the script:

```yaml
planning:
  development:
    budgets:
      motion_scenes:
        mode: max
        count: 4
        strategy: highest_impact
      music_tracks:
        mode: max
        count: 2
        strategy: reusable_beds
      sfx_cues:
        mode: max
        count: 6
        strategy: story_beats_only
```

Supported motion strategies are `highest_impact`, `hook_and_turning_points`,
`evenly_spaced`, `motion_first`, `motion_last`, and `none`. Supported music
strategies are `reusable_beds`, `highest_impact`, `scene_specific`, and `none`.
Supported SFX strategies are `story_beats_only`, `highest_impact`,
`scene_specific`, and `none`.

If you already have a production script, write `script.md` directly.

Use one scene per major beat:

```md
## Scene 01: Cold Open

Characters:
shiphrah, puah

Voiceover:
The king thought fear would be enough.

Voiceover Direction:
tone: serious, intimate
pause after: The king thought fear would be enough. 0.8s

Visual:
A dark royal court, torchlight, tense atmosphere.

Motion:
Slow push toward the throne.

Music:
Sparse tense strings.

SFX:
Distant footsteps in a stone hallway.
```

Use an explicit `Characters:` block when a scene needs recurring character
references for still generation. Use `Voiceover Direction:` for delivery
intent such as tone, emphasis, and pauses instead of putting bracket tags inside
the narration text.

## 3. Plan

```powershell
obify script validate episode-01-shiphrah-puah
obify plan readiness episode-01-shiphrah-puah
obify plan episode-01-shiphrah-puah
obify plan inspect episode-01-shiphrah-puah
```

For a controlled pre-production check of the script planner, run:

```powershell
obify plan smoke
```

Output:

```text
cache/planning/plan.json
```

Review this file with `plan inspect` to confirm provider choices, output paths,
scene IDs, and generated prompts before making a manifest.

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
is compiled from a plan, it records the source plan path, plan hash, and compile
time. `plan status` verifies that the manifest still matches the current plan
before generation.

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
plan provenance or was compiled from a stale plan.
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

`build` stops before rendering if the manifest has no plan provenance
or was compiled from a stale plan. The render summary records the render run ID,
manifest hash, source plan hash, output path, output size, duration, renderer,
render time, and cue-alignment state for scene-anchored music/SFX. Channel-wide
`obify batch` enforces the same provenance guard for every video.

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
plan hash, output path, compile timestamp, and renderer. QA also verifies that
scene-anchored music and SFX cues still match the measured scene timeline used
at render time. Then watch the full MP4.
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
ready to publish. It checks the script, current plan, manifest provenance,
generation summary, generation timing mode, character reference readiness,
generated files, render summary, QA report, and final MP4. When a check is
blocked, it prints the next command to run.

`production report` writes the same status as JSON so release tools and channel
dashboards can consume it. The generation section records whether timed jobs
were locked to measured voiceover duration or still relied on hints. The
character reference section records the registry path, per-character readiness,
and scene/still character usage. The render and QA sections also carry
cue-alignment metadata for scene-anchored music/SFX.
