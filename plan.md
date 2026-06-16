# Obify After Effects Readiness Plan

This plan describes the phased work required to make Obify fully ready for
Adobe After Effects template-based rendering.

The goal is not only to call After Effects from Obify. The goal is to make
After Effects templates installable, inspectable, adaptable, validated, and
usable by Obify's planning and generation agents so the final video feels like a
professional template-native production.

## Target Outcome

Obify should support this workflow:

```text
Download or create an After Effects template
        |
        v
Install it into Obify
        |
        v
Inspect comps, layers, fonts, placeholders, and render settings
        |
        v
Create or agent-assist a template adapter
        |
        v
Plan an episode against that template
        |
        v
Generate visuals, text, motion, music, and SFX that match the template
        |
        v
Export an AE automation config
        |
        v
Render with After Effects
        |
        v
Run Obify QA and production status checks
```

The user-facing command should eventually feel simple:

```powershell
obify produce episode-01 --template cinematic-documentary --renderer after-effects
```

But internally it must be staged, inspectable, resumable, and safe.

## Architecture Principles

- Obify remains the production brain: research, script, planning, manifest,
  asset generation, render readiness, QA, and release status.
- After Effects becomes a renderer family, not a replacement for Obify's
  existing FFmpeg pipeline.
- Templates are treated as installable packages with technical mappings,
  creative style profiles, validation rules, and smoke-test results.
- Arbitrary downloaded templates are supported through inspection and mapping,
  not blind assumptions.
- Agents create structured artifacts and recommendations. Deterministic
  validators decide whether the pipeline can proceed.
- FFmpeg remains available for fallback, hybrid rendering, final stitching, and
  technical QA.

## Current Obify Foundation

Obify already has these useful foundations:

- Script-first production workflow.
- `script.md -> cache/planning/plan.json -> manifest.yaml`.
- Manifest-driven generation of voiceover, stills, motion, video, music, and
  sound effects.
- Renderer abstraction with `fake` and `ffmpeg` renderers.
- Render readiness checks before build.
- Render summaries with manifest and plan provenance.
- Output QA checks.
- Production status and production report commands.
- Channel and episode-level configuration.
- Planning and development agents that can be extended into template-aware
  creative direction.

After Effects support should extend this spine instead of creating a separate
pipeline.

## What `after-effects-automation` Adds

The `after-effects-automation` package can act as the execution bridge:

```text
Obify generated AE config
        |
        v
after-effects-automation Python API or CLI
        |
        v
ExtendScript bridge
        |
        v
Adobe After Effects project
        |
        v
aerender output
```

Obify should use it behind an adapter layer. The package should not own Obify's
domain model; Obify should translate `SceneList`, template mappings, and agent
direction artifacts into the package's expected config format.

## New Concept: Template Package

Each installed AE template becomes a package:

```text
templates/
  cinematic-documentary/
    template.aep
    template.obify.yaml
    preview.png
    README.md
    fonts/
    assets/
    docs/
    cache/
      inspection.json
      layer-index.json
      compatibility-report.md
      smoke/
        smoke-config.json
        smoke-render.mp4
        smoke-report.json
```

`template.obify.yaml` is the central contract:

```yaml
version: 1
template:
  id: cinematic-documentary
  name: Cinematic Documentary
  engine: after_effects
  project: template.aep
  render_comp: Main Render
  default_mode: hybrid

technical:
  resolution: 1920x1080
  framerate: 30
  duration_mode: dynamic
  requires_fonts: true

slots:
  title_card:
    comp: Title Card
    required: false
    text:
      title: Title Text
      subtitle: Subtitle Text
    media:
      background: Background Placeholder
    duration:
      min_sec: 3
      max_sec: 8

  scene:
    comp_pattern: Scene {index}
    required: true
    media:
      primary_visual: Media Placeholder
    text:
      caption: Caption Text
    audio:
      voiceover: Voiceover

style:
  mood: cinematic, historical, restrained
  palette:
    primary: charcoal
    secondary: parchment
    accent: muted gold
  typography:
    title: uppercase condensed serif, high contrast
    caption: small clean sans, restrained
  imagery:
    composition: cinematic, shallow depth, negative space
    avoid:
      - modern objects
      - busy text inside generated images
      - cartoon lighting
  motion:
    pace: slow
    transitions: dissolves, dust, soft reveals

validation:
  require_smoke_render: true
  require_no_missing_footage: true
  require_no_missing_fonts: warn
```

## New Core Artifacts

Each AE-enabled episode should produce additional artifacts:

```text
cache/template/
  selected-template.json
  compatibility-report.md

cache/directing/
  template-brief.json
  scene-slot-plan.json
  visual-style-briefs.json
  typography-plan.json
  motion-plan.json

cache/ae/
  render-config.json
  render-report.json
  render-log.txt
  smoke-report.json
```

The most important bridge artifact is `scene-slot-plan.json`:

```json
{
  "version": 1,
  "template_id": "cinematic-documentary",
  "scenes": [
    {
      "scene_id": "scene-01",
      "slot": "title_card",
      "duration_sec": 6,
      "media": {
        "background": "assets/stills/scene-01.png"
      },
      "text": {
        "title": "THE BROOK DRIES UP",
        "subtitle": "A prophet waits in silence"
      },
      "requirements": {
        "safe_area": "left_40",
        "palette": ["charcoal", "muted gold"],
        "subject_position": "right_third"
      }
    }
  ]
}
```

## Phase 1: Optional Dependency And Renderer Boundary

Purpose: Add the smallest clean entry point for After Effects without changing
the current FFmpeg workflow.

Status: Implemented. Obify now has an optional `after-effects` dependency group,
an `after_effects` renderer name, an `AfterEffectsRenderer` boundary, friendly
missing-dependency errors, AE path/template settings, and focused unit coverage.
The renderer intentionally refuses production renders until the later template
mapping and AE config export phases exist.

Deliverables:

- Add an optional dependency group:

  ```toml
  [project.optional-dependencies]
  after-effects = [
      "after-effects-automation>=0.1.6",
  ]
  ```

- Extend renderer naming to include `after_effects`.
- Add `src/obify/renderers/after_effects/`.
- Add an `AfterEffectsRenderer` skeleton that implements the existing renderer
  protocol.
- Keep import failures friendly when the optional dependency is missing.
- Add settings shape for AE paths and templates directory.
- Add tests that renderer selection works and dependency errors are clear.

Non-goals:

- No full AE rendering yet.
- No template installation yet.

## Phase 2: Template Package Format

Purpose: Define how AE templates live inside Obify.

Status: Implemented. Obify now has strict `TemplateManifest` and
`TemplatePackage` models, `template.obify.yaml` loading, package file
validation, nearest-wins template discovery, ID resolution, package docs, and
unit coverage for validation and resolution.

Deliverables:

- Add `TemplatePackage` and `TemplateManifest` models.
- Add strict validation for `template.obify.yaml`.
- Add template directory discovery:

  ```text
  global templates dir
  project templates dir
  channel templates dir
  episode templates dir
  ```

- Add template ID resolution rules.
- Add support for preview image, docs, fonts, and bundled assets.
- Add docs for manually creating a template package.
- Add unit tests for validation and resolution.

Suggested modules:

```text
src/obify/templates/
  __init__.py
  models.py
  discovery.py
  validation.py
```

## Phase 3: Template CLI

Purpose: Give users a visible way to manage installed templates.

Status: Implemented. Obify now exposes `obify ae template list`, `show`,
`validate`, and `install`, including project-scoped resolution, global template
installation, replacement with `--force`, and operator docs for the package
lifecycle.

Deliverables:

- Add commands:

  ```powershell
  obify ae template list
  obify ae template show <template>
  obify ae template validate <template>
  obify ae template install <path> --name <id>
  ```

- `install` should copy or register the template package.
- `validate` should check the manifest, referenced files, preview, fonts
  folder, assets folder, and basic slot shape.
- `show` should summarize slots, render mode, style profile, and known issues.
- Add docs for template package lifecycle.

## Phase 4: AE Project Inspection

Purpose: Make Obify understand downloaded `.aep` files before mapping them.

Status: Implemented. Obify now has an AE inspection module, generated
ExtendScript inspector, `obify ae template inspect <template>`, dry-run package
inspection, `cache/inspection.json`, `cache/layer-index.json`, layer indexes for
text/media/precomp/expression/missing-footage layers, and clear diagnostics when
After Effects is not configured.

Deliverables:

- Add an AE inspection script that can list:
  - project metadata
  - compositions
  - comp resolution, duration, framerate
  - layer names
  - layer types
  - text layers
  - media placeholders
  - precomps
  - missing footage
  - missing fonts where detectable
  - expressions and expression errors where detectable
  - render queue templates where detectable
- Add:

  ```powershell
  obify ae template inspect <template>
  ```

- Write:

  ```text
  templates/<id>/cache/inspection.json
  templates/<id>/cache/layer-index.json
  ```

- Support a dry mode that validates the package without opening AE.
- Add a clear diagnostic when After Effects is not installed or scripting is not
  enabled.

Implementation note:

Use `after-effects-automation` for process management where possible, but keep
the inspection output schema owned by Obify.

## Phase 5: Manual Template Mapping

Purpose: Support real templates before agent-assisted mapping exists.

Status: Implemented. Obify now supports `template.mapping.yaml`, strict mapping
models, validation against `cache/inspection.json`, render comp checks, required
slot coverage, comp/layer existence checks, layer type checks, fixed-duration
checks, dry-run inspection blocking, and `obify ae template map validate
<template>`.

Deliverables:

- Define the slot mapping schema:
  - comp name
  - comp pattern
  - text layer paths
  - media layer paths
  - audio layer paths
  - duration behavior
  - safe area hints
  - required/optional slots
  - render mode support
- Add mapping validation against `inspection.json`.
- Add:

  ```powershell
  obify ae template map validate <template>
  ```

- Detect common issues:
  - referenced comp not found
  - referenced layer not found
  - text slot points to non-text layer
  - media slot points to non-media layer
  - fixed comp duration too short
  - no render comp
  - missing required slot

This phase is the first point where downloaded templates become practically
usable.

## Phase 6: Template Compatibility Classification

Purpose: Decide how each template should be used.

Status: Implemented. Obify now has a compatibility analyzer, writes
`cache/compatibility-report.md`, classifies templates into A-E classes,
recommends `after_effects`, `hybrid`, `overlay`, `intro_outro_only`, or
`unsupported`, reports confidence, blocking issues, and warnings for fixed
duration behavior, missing audio support, missing media placeholders, missing
footage, and resolution mismatch. The command is `obify ae template
compatibility <template>`.

Compatibility classes:

```text
Class A: Full episode template
Class B: Scene or slideshow template
Class C: Title, lower-third, or overlay pack
Class D: Intro, outro, or logo pack
Class E: Unsupported or manual setup required
```

Deliverables:

- Add a compatibility analyzer.
- Write `compatibility-report.md`.
- Recommend render mode:
  - `after_effects`
  - `hybrid`
  - `overlay`
  - `intro_outro_only`
  - `unsupported`
- Add confidence score and blocking issues.
- Add warnings for fixed-duration templates, missing audio support, missing
  media placeholders, and resolution mismatches.

## Phase 7: AE Config Export

Purpose: Produce an automation config without rendering.

Status: Implemented. Obify now exposes `obify ae export <episode> --template
<template>`, validates the selected template mapping, assembles the episode
timeline, writes `cache/ae/render-config.json`, includes comps, replacements,
audio placements, durations, output path, render settings, and supports
`--summary` for human-readable debugging.

Deliverables:

- Add:

  ```powershell
  obify ae export <episode> --template <template>
  ```

- Convert:
  - `manifest.yaml`
  - assembled `SceneList`
  - template package
  - slot plan

  into:

  ```text
  cache/ae/render-config.json
  ```

- The export should include all intended:
  - comps
  - text replacements
  - media replacements
  - audio placements
  - durations
  - render output path
  - render settings

- Add deterministic tests using fake template packages.
- Add a command option to print a human-readable summary.

This phase is critical because it lets the team debug translation before
touching After Effects rendering.

## Phase 8: Smoke Rendering

Purpose: Prove a template can render before using it for a real episode.

Status: Implemented. Obify now exposes `obify ae template smoke <template>`,
generates `cache/smoke/smoke-config.json`, placeholder image, silent audio,
`smoke-report.json`, supports explicit `--execute` through
`after-effects-automation`, verifies executed output with `ffprobe`, and adds
`after_effects.require_smoke_render` plus a guard helper for future production
render blocking.

Deliverables:

- Add:

  ```powershell
  obify ae template smoke <template>
  ```

- Generate a minimal smoke config with:
  - placeholder image
  - placeholder title text
  - short voiceover or silent audio
  - output path under template cache

- Execute through `after-effects-automation`.
- Write:

  ```text
  cache/smoke/smoke-config.json
  cache/smoke/smoke-render.mp4
  cache/smoke/smoke-report.json
  ```

- Run `ffprobe` checks against the smoke render.
- Block production rendering when `require_smoke_render` is true and smoke has
  never passed.

## Phase 9: First Production AE Renderer

Status: Implemented.

Purpose: Render a real episode through After Effects.

Deliverables:

- Implement `AfterEffectsRenderer.render(request)`.
- Read selected template and slot plan.
- Export AE config.
- Call `after-effects-automation`.
- Capture logs.
- Write `cache/ae/render-report.json`.
- Write the normal Obify render summary with renderer `after_effects`.
- Support `--force`.
- Support graceful failure with preserved config/logs.
- Add production status checks for AE render artifacts.

Implemented notes:

- `AfterEffectsRenderer.render(request)` now resolves a selected template, exports `cache/ae/render-config.json`, calls `ae_automation.Client().startBot(config_path)`, verifies the MP4 exists, and writes `cache/ae/render-report.json`.
- Template selection precedence is renderer override, episode `obify.yaml` or `config.yaml`, then global `after_effects.template`.
- `after_effects.template` is now supported in settings.
- AE failures preserve the exported config path and write a failed render report for debugging.
- Normal render summaries use renderer name `after_effects` for AE renders.
- Production status now checks the AE render report when the current render summary was produced by After Effects.

Initial scope:

- One full-episode or slideshow template.
- Still/image placeholders.
- Text layer replacement.
- Voiceover and music if supported by the template.
- Final MP4 output.

Non-goals:

- Full arbitrary template adaptation.
- Agent mapping.
- Advanced typography QA.

## Phase 10: Hybrid Render Mode

Status: Implemented.

Purpose: Make template support robust when templates are not full episode
systems.

Modes:

```text
after_effects:
  AE renders the complete final video.

hybrid:
  FFmpeg renders scene clips or base video.
  AE renders intros, outros, titles, lower thirds, overlays, or scene wrappers.
  FFmpeg stitches or finalizes the master.

overlay:
  FFmpeg renders the base edit.
  AE renders transparent or keyed overlay passes.
  FFmpeg composites the final output.
```

Deliverables:

- Add render mode selection.
- Add intermediate asset paths:

  ```text
  cache/build/base.mp4
  cache/ae/overlays/*.mov
  cache/ae/title-cards/*.mp4
  cache/build/final.mp4
  ```

- Add render summaries that record every render pass.
- Add retry/fallback behavior:
  - AE title render fails: optionally continue with FFmpeg title fallback.
  - overlay pass fails: block unless configured as optional.
  - final AE render fails: preserve base FFmpeg render.

  Hybrid mode will likely be the most practical default for downloaded templates.

Implemented notes:

- Added effective render-mode selection from renderer override, episode config, or the template manifest.
- Added settings for `after_effects.render_mode`, `after_effects.allow_title_fallback`, and `after_effects.optional_overlay_passes`.
- AE configs now include `render_mode` and explicit intermediate paths for base video, AE pass output, and final video.
- Hybrid and overlay renders now create `cache/build/base.mp4`, `cache/ae/title-cards/*.mp4` or `cache/ae/overlays/*.mov`, and `cache/build/final.mp4`.
- Render reports now record pass-by-pass status for `ffmpeg_base`, `after_effects_*_pass`, and `ffmpeg_finalize`.
- Hybrid title pass failures can fall back to the base render when enabled.
- Overlay failures block by default unless `optional_overlay_passes` is enabled.
- Final AE/full render failures still preserve the exported config and report.

## Phase 11: Template-Aware Story And Visual Direction

Status: Implemented.

Purpose: Make generated assets fit both the script and the selected template
before generation.

This phase is required for professional output. Without it, Obify can produce a
technically valid render where the image, typography, safe areas, palette, and
motion language clash with the AE template. The agent layer must preserve the
script meaning while adapting the visual execution to the selected template.

The core contract is:

```text
scene voiceover and story intent
        +
template style profile
        +
template slot requirements
        =
template-native generation brief
```

Deliverables:

- Add `template-brief.json`.
- Add `scene-slot-plan.json`.
- Add `visual-style-briefs.json`.
- Add `typography-plan.json`.
- Add `motion-plan.json`.
- Add `script-fidelity-notes.json` or equivalent fields inside the directing
  artifacts so each generated visual can be traced back to the scene meaning it
  must preserve.
- Extend planning/development agents to accept:
  - scene voiceover
  - scene visual intent
  - required story facts and continuity constraints
  - template style profile
  - slot requirements
  - safe areas
  - palette
  - typography constraints
  - motion pace
  - render mode

The Visual Director should generate prompts like:

```text
Cinematic historical scene, subject on the right third, empty left 40 percent
for uppercase title typography, charcoal and muted gold palette, soft film
grain, no modern objects.
```

But the prompt must also explicitly preserve the scene's narrative job:

```text
Elijah waits beside a dry brook, visibly alone but composed, matching the
voiceover about waiting in silence and not introducing extra characters or
modern objects.
```

The Typography Director should produce:

- title card copy
- lower third copy
- quote card copy
- caption density rules
- line length constraints
- hierarchy recommendations
- text that reflects the script without changing factual meaning or adding
  unsupported claims

The Motion Director should produce:

- slot selection
- transition feel
- where to use generated motion
- where to use AE-native animation
- pacing hints
  - motion choices that support the scene's emotional beat instead of only the
    template's animation style

Generation briefs should include both creative and technical constraints:

```json
{
  "scene_id": "scene-03",
  "script_intent": "Elijah waits beside the dry brook as provision disappears.",
  "must_preserve": [
    "Elijah is alone",
    "the brook is dry or nearly dry",
    "the mood is patient, not panicked"
  ],
  "template_slot": "title_card",
  "visual_requirements": {
    "subject_position": "right_third",
    "safe_area": "left_40",
    "palette": ["charcoal", "muted gold"],
    "contrast": "high"
  },
  "prompt": "..."
  }
  ```

Implemented notes:

- Added deterministic template-aware directing artifacts under `cache/ae/directing/`:
  - `template-brief.json`
  - `scene-slot-plan.json`
  - `visual-style-briefs.json`
  - `typography-plan.json`
  - `motion-plan.json`
- Added `obify ae direct <episode> --template <template>` to generate those artifacts before asset generation.
- Visual, typography, and motion briefs combine scene intent, template style profile, slot requirements, safe areas, palette, typography, motion pace, render mode, and script-fidelity notes.
- Generation jobs now attach scene-specific `template_direction` metadata when direction artifacts exist.
- Still and motion prompt builders now incorporate template guidance while preserving the original scene prompt and forbidding unsupported story additions.
- Development-agent payloads now include `template_direction` for scene writing, visual direction, sound/music design, and publishing when artifacts exist.
- Visual Director instructions now explicitly treat `template_direction` as the template adaptation contract.

## Phase 12: Agent-Assisted Template Mapping

Status: Implemented.

Purpose: Reduce manual work when installing downloaded templates.

Agents:

- Template Analyst Agent
- Render Supervisor Agent

Inputs:

- `inspection.json`
- `layer-index.json`
- template preview
- folder structure
- any template docs
- user-provided template purpose

Outputs:

- proposed `template.obify.yaml`
- slot confidence scores
- unresolved questions
- compatibility classification
- smoke-test recommendation

Commands:

```powershell
obify ae template map suggest <template>
obify ae template map apply <template> --proposal cache/template/map-proposal.json
```

Rules:

- Agent suggestions must be validated deterministically.
- Low-confidence mappings require user approval.
- Agent should never silently overwrite a working template map.

Implemented notes:

- Added deterministic Template Analyst proposal generation from `inspection.json` and `layer-index.json`.
- Added Render Supervisor-style proposal metadata: compatibility summary, unresolved questions, and smoke-test recommendation.
- Added `cache/template/map-proposal.json` with proposed mapping YAML data and per-slot confidence scores.
- Added `obify ae template map suggest <template>`.
- Added `obify ae template map apply <template> --proposal ...`.
- Apply refuses low-confidence proposals unless `--approve-low-confidence` is passed.
- Apply refuses to overwrite an existing `template.mapping.yaml` unless `--force` is passed.
- Applied proposals are validated with the existing deterministic mapping validator before being accepted.

## Phase 13: Template-Aware Generation Pipeline

Status: Implemented.

Purpose: Make provider generation use both script requirements and template slot
requirements.

Deliverables:

- Add template context to generation jobs.
- Add script-intent context to generation jobs.
- Add required story facts and avoid-rules to generation jobs.
- Include safe-area and palette requirements in still prompts.
- Include typography-safe composition constraints in image prompts.
- Include motion pace constraints in motion prompts.
- Include template-specific duration requirements in video generation.
- Ensure generated images and videos do not violate the script by adding
  unsupported characters, locations, props, events, or emotional beats.
- Add generated asset metadata that records which template slot influenced the
  prompt and which script intent it preserves.
- Update generation reports to include template adaptation metadata.

Example metadata:

```json
{
  "job_id": "scene-01-still",
  "script_intent": "A tense royal court introduces Pharaoh's command.",
  "must_preserve": ["royal court", "tense atmosphere", "ancient setting"],
  "template_id": "cinematic-documentary",
  "slot": "title_card",
  "safe_area": "left_40",
  "palette": ["charcoal", "muted gold"]
}
```

  Generation readiness should fail or warn when a template slot requires
  constraints that are missing from the visual brief, such as subject position,
  safe area, aspect ratio, or text-free regions.

Implemented notes:

- Visual generation jobs now carry normalized `template_adaptation` metadata in addition to raw `template_direction`.
- Metadata records template id, render mode, influencing slots, script intent, must-preserve story facts, safe areas, palette, typography guidance, motion guidance, and avoid-rules.
- FAL still/image generation now uses template-adapted still prompts.
- FAL generated video and image-to-video paths now use template-adapted motion prompts.
- Still and motion prompt builders include safe-area, palette, negative-space, motion-pace, and avoid-rule requirements.
- Generation readiness warns when template direction exists but required adaptation fields are missing.
- Generation summaries now include first-class `template_adaptation` metadata per job.
- Generation cache invalidation already includes adaptation data through job params.

## Phase 14: Typography And Safe-Area QA

Purpose: Catch the problems that make template videos look amateur or make the
visuals drift away from the script.

Deliverables:

- Render still frames from final output.
- Inspect frames at title card and lower-third timestamps.
- Check:
  - text not clipped
  - text inside safe area
  - contrast against background
  - title duration long enough to read
  - caption density not too high
  - generated image does not contain unwanted text/logos
  - important subject not hidden by title layers
- script-critical subject, setting, and mood are still represented after
  template adaptation
- title and lower-third text do not add unsupported claims beyond the script
- Add QA report fields for AE/template issues.
- Add a manual review command:

  ```powershell
  obify ae review <episode>
  ```

Optional later enhancement:

- Vision-model QA for composition, brand fit, and text readability.

Status: Implemented.

- Added deterministic AE template review artifacts at `cache/ae/review.json`.
- Added title/lower-third frame extraction into `cache/ae/review-frames`.
- Added checks for direction artifact completeness, text fit, caption density,
  contrast-review readiness, safe-area metadata, subject occlusion guidance,
  script fidelity, unsupported title/lower-third claims, and unwanted
  image text/logo guardrails.
- Added QA report integration: when `cache/qa/report.json` exists, AE review
  results are merged under `after_effects` and a template-review check is
  appended to the QA check list.
- Added the manual review command:

  ```powershell
  obify ae review <episode>
  ```

- Review is deterministic today and treats visual/readability items that need
  actual frame understanding as warnings. A later vision-model pass can consume
  the same frame artifacts without changing the command surface.

## Phase 15: Render Supervision And Repair Loop

Purpose: Make the pipeline resilient when AE fails.

Deliverables:

- Parse AE and `aerender` logs.
- Detect common failures:
  - missing fonts
  - missing footage
  - expression errors
  - plugin missing
  - comp not found
  - render output not written
  - AE process did not start
  - scripting disabled
  - unsupported template feature
- Add repair recommendations.
- Add optional automatic fixes:
  - relink footage
  - substitute fonts when allowed
  - regenerate too-small media
  - shorten text
  - switch render mode
  - fallback to FFmpeg for selected pass
- Store repair attempts in `cache/ae/render-report.json`.

Status: Implemented.

- Added an AE render supervision classifier for common failures:
  missing fonts, missing footage, expression errors, missing plugins, missing
  comps, output not written, AE process startup failure, scripting disabled,
  unsupported template features, and unknown failures.
- Added structured `failures` and `repair_attempts` fields to
  `cache/ae/render-report.json`.
- Added repair recommendations for relinking footage, substituting fonts,
  regenerating media, shortening text, switching render modes, falling back to
  FFmpeg, installing dependencies, enabling scripting, and manual template
  fixes.
- Recorded configured hybrid/overlay FFmpeg fallback as an applied repair when
  the AE pass fails but the render can continue.
- Recorded unavailable fallback as a skipped repair when a failed AE pass must
  block the render.
- Production status now surfaces AE failure codes and includes structured
  failures/repair attempts in its artifact payload.

The current automatic repair layer applies only safe renderer-level fallbacks.
Template mutation, font substitution, footage relinking, and media regeneration
remain recommendation records until those actions can be performed with
template-specific guarantees.

## Phase 16: Template Library And Known-Good Adapters

Purpose: Build repeatable quality around tested templates.

Deliverables:

- Create an official local template library structure.
- Add known-good adapters for:
  - cinematic documentary
  - news explainer
  - kinetic Shorts
  - lower-third pack
  - intro/outro pack
- Add adapter versioning.
- Add compatibility snapshots.
- Add regression smoke tests for template adapters.
- Add docs for publishing/sharing adapters without redistributing paid AE
  template files.

Important licensing note:

Obify should store adapters and metadata separately from paid template assets.
Users must supply their own licensed template files.

Status: Implemented.

- Added a built-in adapter metadata library for:
  - cinematic documentary
  - news explainer
  - kinetic Shorts
  - lower-third pack
  - intro/outro pack
- Added adapter versioning, style profiles, required slot contracts, mapping
  guidance, smoke policy metadata, compatibility snapshots, and licensing
  flags.
- Added adapter commands:

  ```powershell
  obify ae adapter list
  obify ae adapter show <adapter>
  obify ae adapter export <adapter> <destination>
  obify ae adapter check <adapter> <template>
  ```

- Added adapter validation against installed template packages.
- Added regression tests that validate all built-in adapters, export metadata
  without copying assets, and check adapter/template compatibility.
- Documented the local library split between shareable adapter metadata and
  user-owned licensed template assets.

## Phase 17: Batch And Channel Workflows

Purpose: Make AE templates useful at channel scale.

Deliverables:

- Add channel-level default template:

  ```yaml
  render:
    renderer: after_effects
    template: cinematic-documentary
    mode: hybrid
  ```

- Support per-episode overrides.
- Add batch render compatibility checks.
- Cache template smoke status across episodes.
- Add production reports that include template ID, adapter version, smoke
  status, and AE render pass metadata.

Status: Implemented.

- Added channel-level AE defaults through `channel.yaml`:

  ```yaml
  render:
    renderer: after_effects
    template: cinematic-documentary
    mode: hybrid
    adapter: cinematic-documentary
  ```

- Episode `obify.yaml`/`config.yaml` render settings override channel defaults.
- Added `obify ae batch-check <channel>` to scan every episode in a channel and
  write `cache/ae/batch-compatibility.json`.
- Batch compatibility reports include effective template, render mode, adapter,
  compatibility class, adapter/template issues, and template smoke status.
- Smoke status is cached once per template ID inside the channel batch report.
- AE render reports now include adapter metadata and smoke status from the
  resolved template package.
- Production status now surfaces adapter metadata, smoke status, AE passes,
  failures, and repair attempts.

## Phase 18: Documentation And Operator UX

Purpose: Make the system understandable to users.

Status: Implemented.

- Added `docs/32-after-effects.md` as the main AE operator guide.
- Documented prerequisites, render modes, quickstart workflow, downloaded
  template setup, mapping examples, hybrid render behavior, agent-assisted
  install, template-aware generation, review/QA, channel operations, known-good
  adapters, troubleshooting, and known limitations.
- Linked the lower-level template package reference back to the operator guide.
- Captured the important operator caveats: arbitrary templates require mapping,
  not every template can be automated, third-party plugins and fonts may be
  required, and licensing remains the user's responsibility.

Deliverables:

- `docs/32-after-effects.md`
- Template package guide.
- Downloaded template setup guide.
- Troubleshooting guide.
- Mapping examples.
- Hybrid render examples.
- Agent-assisted template install walkthrough.
- Known limitations:
  - not every template can be fully automated
  - third-party AE plugins may be required
  - missing fonts may affect output
  - arbitrary templates require mapping
  - licensing remains the user's responsibility

## Phase 19: Security, Licensing, And Isolation

Purpose: Avoid dangerous or legally messy template handling.

Status: Implemented.

- Added a strict `trust` block to `template.obify.yaml` with reviewed/source
  notes, license confirmation, and user-supplied asset flags.
- Added deterministic template security assessment and
  `cache/security-report.json`.
- Added `obify ae template security <template>` with optional `--strict` mode.
- Security reports warn for unreviewed templates, missing source, unconfirmed
  licensing, non-user-supplied template assets, script-like package files, AE
  expression layers discovered during inspection, and missing inspection caches.
- Documented the licensing split between shareable adapter metadata and
  user-owned template assets, plus the limitation that the audit is an operator
  gate rather than a malware scanner.

Deliverables:

- Document that Obify does not redistribute Adobe templates or paid assets.
- Store adapter metadata separately from licensed `.aep` files.
- Warn when templates contain scripts or expressions.
- Consider a trust flag for templates:

  ```yaml
  trust:
    reviewed: false
    source: envato
    notes: User supplied locally.
  ```

- Never execute arbitrary external scripts outside AE without explicit user
  action.
- Keep destructive cleanup opt-in.

## Phase 20: Full `produce` Command

Purpose: Offer the smooth one-command experience after the staged system is
reliable.

Status: Implemented.

- Added `obify produce <episode>` as the one-command production orchestrator.
- Added `src/obify/produce.py` with a resumable staged pipeline and
  `cache/produce/report.json`.
- The pipeline coordinates planning, manifest compile, AE template security,
  compatibility, smoke policy, template-aware direction, generation readiness
  and generation, AE config export, rendering, QA, AE review, and production
  reporting.
- Added explicit operator controls for expensive or gated work:
  `--skip-generation`, `--skip-render`, `--skip-qa`, `--skip-review`,
  `--allow-unapproved-plan`, `--approve-template-risk`, `--provider`,
  `--max-cost`, and `--force`.
- Security warnings block by default until the operator passes
  `--approve-template-risk` after review.

Deliverables:

```powershell
obify produce <episode> --template <template> --renderer after-effects --premium
```

The command should orchestrate:

```text
plan readiness
plan
template compatibility
template-aware directing
manifest compile
generation readiness
generation
AE export
render readiness
AE/hybrid build
QA
production report
```

It should stop at review gates unless configured for fully automatic operation.

## Suggested Implementation Order

1. Optional dependency and renderer boundary.
2. Template package models and validation.
3. Template CLI.
4. AE inspection.
5. Manual mapping validation.
6. Compatibility classification.
7. AE config export.
8. Smoke rendering.
9. First production AE renderer.
10. Hybrid render mode.
11. Template-aware directing artifacts.
12. Agent-assisted mapping.
13. Template-aware generation.
14. Typography and safe-area QA.
15. Render supervision and repair loop.
16. Known-good template adapter library.
17. Channel and batch workflows.
18. Docs and operator UX.
19. Security and licensing hardening.
20. One-command `produce` workflow.

## Minimum Viable AE Milestone

The first milestone that proves the architecture is real:

```text
Install one known AE slideshow/title template
        |
        v
Manually map its slots
        |
        v
Export `cache/ae/render-config.json`
        |
        v
Smoke render the template
        |
        v
Render one Obify episode through AE
        |
        v
Run existing Obify QA
```

Success criteria:

- The existing FFmpeg workflow still works unchanged.
- AE support is optional.
- A missing AE installation produces a clear error.
- Template package validation catches bad mappings before render.
- Config export can be inspected without rendering.
- Smoke rendering proves the template works.
- Final render writes normal Obify render summary and QA report.

## Risks And Mitigations

Risk: downloaded templates are inconsistent.

Mitigation: inspect, classify, map, validate, and smoke test before use.

Risk: AE automation failures are hard to debug.

Mitigation: preserve generated configs, logs, render reports, and failed outputs.

Risk: agents hallucinate layer mappings.

Mitigation: agent mappings are proposals only; deterministic validation decides.

Risk: generated images do not fit template typography.

Mitigation: template-aware prompts, safe-area requirements, and typography QA.

Risk: some templates require third-party plugins.

Mitigation: inspection and smoke render classify unsupported dependencies early.

Risk: AE becomes a bottleneck for batch channels.

Mitigation: hybrid mode, cached smoke tests, pass-level retries, and FFmpeg
fallbacks where acceptable.

## Long-Term Vision

Obify should eventually support a template marketplace-like local experience:

```text
Template adapter installed
        |
        v
Obify understands the template's slots and style
        |
        v
Agents direct the episode to fit that visual language
        |
        v
Generation creates assets designed for those slots
        |
        v
After Effects renders the branded polish
        |
        v
Obify validates the output and prepares it for publishing
```

The strategic unlock is this:

```text
Same story.
Same production manifest.
Different professional visual skins.
```

That lets Obify become a flexible video production system rather than a single
renderer or a folder of generated assets.
