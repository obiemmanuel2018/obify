# Historical Obify V2 Clean Architecture Migration Plan

> Historical context only. The active source of truth for the next Obify
> milestone is `CREATIVE_ENGINE_PLAN.md`.
>
> Do not add new implementation phases to this file. Future work must follow
> the active gate in `CREATIVE_ENGINE_PLAN.md`.

This plan treats Obify as if we are starting fresh, but without throwing away
useful work blindly. The current implementation becomes a parts bin while we
build a clean, stable production pipeline.

The goal is not to add more features. The goal is to make Obify simple,
scalable, and excellent:

```text
Idea / source
  -> editorial
  -> script
  -> scenes
  -> voiceover
  -> real timing
  -> visuals and sound
  -> templates
  -> render segments
  -> assemble final video
  -> review
```

## Core Principles

1. Obify is a director/editor pipeline, not an After Effects wrapper.
2. Voiceover timing is the spine of the final video.
3. Agents create creative intent; pipeline stages turn intent into typed plans.
4. Renderers execute render jobs; renderers do not own editorial, timing, or agent logic.
5. Templates are optional creative tools behind a template abstraction.
6. FFmpeg-only output must always work without After Effects installed.
7. After Effects support must be optional, explicit, inspectable, and recoverable.
8. Every layer must have a narrow contract so it can scale without breaking other layers.
9. Old code is preserved until the v2 replacement is proven by tests and real examples.
10. We remove old code only after the new path has equivalent or better coverage.

## Target Folder Structure

```text
src/obify/
  app/
    cli/
    api/
    mcp/
    desktop/

  domain/
    episode.py
    scene.py
      script.py
      editorial.py
      timing.py
    assets.py
    templates.py
    render.py
    review.py

  pipeline/
    orchestrator.py
    context.py
    state.py
    stages/
      editorial_stage.py
      script_stage.py
      scene_stage.py
      voiceover_stage.py
      timing_stage.py
      visual_stage.py
      sound_stage.py
      template_stage.py
      render_stage.py
      assembly_stage.py
      review_stage.py

  agents/
    base.py
    producer.py
    story_editor.py
    scene_writer.py
    creative_director.py
    visual_director.py
    sound_director.py
    copy_director.py
    timing_director.py
    quality_reviewer.py
    publisher.py

  generation/
    providers/
      openai.py
      elevenlabs.py
      fal.py
    voiceover.py
    images.py
    video.py
    music.py
    sfx.py

  templates/
    registry.py
    models.py
    library.py
    assignment.py
    slots.py
    validation.py
    adapters/
      base.py
      after_effects.py
      remotion.py
      static.py

  renderers/
    base.py
    ffmpeg/
      renderer.py
      assembly.py
      filters.py
    after_effects/
      renderer.py
      inspector.py
      mapper.py
      runner.py
      scripts/
    remotion/
      renderer.py

  storage/
    projects.py
    artifacts.py
    manifests.py
    cache.py

  quality/
    checks.py
    visual_review.py
    audio_review.py
    publishability.py

  legacy/
    old_planning/
    old_ae_expansion/
```

## Target Episode Artifact Structure

```text
episode/
  script.md
  obify.yaml

  assets/
    voiceover/
    images/
    video/
    music/
    sfx/

  cache/
    pipeline/
      state.json
      run-report.json

    plans/
      episode-plan.json
      editorial-plan.json
      scene-plan.json
      timing-plan.json
      asset-plan.json
      template-plan.json
      render-plan.json
      assembly-plan.json

    reviews/
      timing-review.json
      asset-review.json
      render-review.json
      final-review.json

    templates/
      assignments.json
      slot-fill-plan.json

    renders/
      segments/
      final/

  dist/
    final.mp4
```

## V2 Pipeline Contract

The new pipeline should be readable as one spine:

```text
EditorialStage
  -> ScriptStage
  -> SceneStage
  -> VoiceoverStage
  -> TimingStage
  -> VisualStage
  -> SoundStage
  -> TemplateStage
  -> RenderStage
  -> AssemblyStage
  -> ReviewStage
```

Each stage must:

- accept a `PipelineContext`
- read typed input models
- write typed output models
- write one named artifact
- update `cache/pipeline/state.json`
- expose deterministic validation
- be independently testable
- be resumable

## Domain Models

V2 should start with a small set of domain models.

### EpisodePlan

Represents the full video intent.

Required fields:

- episode id
- title
- slug
- source/script path
- target format
- channel/profile metadata
- scenes
- production constraints

### EditorialPlan

Represents the editorial map before final scene writing.

Required fields:

- central promise
- viewer question
- editorial contract
- narrative beats
- truth boundaries
- source claims
- emotional/editorial arc
- downstream guidance

### ScenePlan

Represents written production scenes.

Required fields:

- scene id
- title
- voiceover text
- voiceover TTS text
- estimated duration
- source beat ids
- visual intent
- audio intent
- safety/truth constraints

### VoiceoverPlan

Represents generated or planned narration.

Required fields:

- scene id
- text
- TTS text
- provider
- model
- output path
- generation status

### TimingPlan

Represents actual timing after voiceover generation.

Required fields:

- scene id
- voiceover duration
- start time
- end time
- pauses
- visual beat timing
- retiming notes

### AssetPlan

Represents images, videos, music, ambience, and SFX.

Required fields:

- asset id
- scene id
- kind
- prompt or source path
- output path
- provider/model
- timing anchor
- generation status

### TemplatePlan

Represents template assignments without tying core logic to After Effects.

Required fields:

- scene id
- assignment id
- template id
- adapter type
- module id
- slot fill plan
- fit requirements
- fallback renderer

### RenderPlan

Represents render jobs.

Required fields:

- render job id
- scene id
- renderer
- input assets
- timing
- template assignment
- output segment path
- status

### AssemblyPlan

Represents final sequence assembly.

Required fields:

- ordered render segment paths
- final output path
- audio mix plan
- chapters
- target codec/settings

### ReviewReport

Represents quality and publish readiness.

Required fields:

- checks
- errors
- warnings
- repairs
- final verdict

## Agent Flow In V2

The current `planning/development/agents` flow is valuable and should be kept,
but moved and made first-class.

Current useful agent chain:

```text
Producer
  -> Story Editor
  -> Scene Writer
  -> Visual Director
  -> Sound & Music Designer
  -> Publisher
```

V2 should use this as:

```text
Creative Draft Pass:
  Producer Agent
  Story Editor Agent
  Scene Writer Agent

Production Direction Pass:
  Voiceover generation
  Timing reconciliation
  Visual Director Agent
  Sound Director Agent
  Creative Director / Template Agent
  Quality Reviewer Agent
```

Important rule:

```text
Agents create intent.
Pipeline stages validate and normalize intent.
Renderers execute normalized render jobs.
```

## Voiceover Timing Rule

Planning-time duration is only an estimate.

The real timing flow must be:

```text
Scene Writer estimates duration
Voiceover generator creates audio
Timing stage measures real audio duration
Timing stage updates scene timing
Visual stage creates/adjusts visual beats to actual timing
Sound stage places SFX/music against actual timing
Template stage assigns modules and slots using actual timing
Render stage executes final segment jobs
```

This means Visual Director and Sound Director should run after voiceover timing
is available, or they must run a second adjustment pass after timing.

## Phase 0: Freeze Current Work

Purpose: Stop adding features to the current messy architecture.

Tasks:

1. Stop adding new AE/package features to the current flow.
2. Mark current AE expansion/package work as experimental.
3. Keep all current code available for reference.
4. Do not delete old code yet.
5. Run current focused tests and record baseline.
6. Create a migration branch/checkpoint if desired.

Exit criteria:

- Current tests still pass.
- We know the current baseline before v2 work begins.
- No new features are added to legacy flow.

Status: Implemented initial checkpoint.

- Current AE/package work remains untouched and should be treated as experimental legacy work.
- No old code was deleted or moved.
- Baseline focused tests passed:
  `tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py`.
- Result: `150 passed`.

## Phase 1: Create V2 Skeleton

Purpose: Create the new folder structure without moving old code yet.

Tasks:

1. Create `src/obify/domain/`.
2. Create `src/obify/pipeline/`.
3. Create `src/obify/pipeline/stages/`.
4. Create `src/obify/agents/`.
5. Create `src/obify/storage/`.
6. Create `src/obify/quality/`.
7. Add `__init__.py` files.
8. Add placeholder module docstrings explaining ownership boundaries.
9. Add tests that import the new packages.

Exit criteria:

- New packages import cleanly.
- No existing behavior changes.
- Folder ownership is clear.

Status: Implemented initial skeleton.

- Added `src/obify/app/` with CLI/API/MCP/desktop adapter boundaries.
- Added `src/obify/domain/` with first-pass domain model shells.
- Added `src/obify/pipeline/` with context, immutable state, and a small orchestrator.
- Added `src/obify/pipeline/stages/` stage boundary modules.
- Added `src/obify/agents/` first-class agent package boundaries.
- Added `src/obify/storage/` storage boundary shells.
- Added `src/obify/quality/` quality boundary shells.
- Added `tests/unit/test_v2_structure.py`.
- V2 structure test passed: `3 passed`.

## Phase 2: Domain Model Foundation

Purpose: Define the typed models that every layer uses.

Tasks:

1. Implement `domain/episode.py`.
2. Implement `domain/scene.py`.
3. Implement `domain/script.py`.
4. Implement `domain/timing.py`.
5. Implement `domain/assets.py`.
6. Implement `domain/templates.py`.
7. Implement `domain/render.py`.
8. Implement `domain/review.py`.
9. Add JSON serialization helpers.
10. Add strict validation helpers.
11. Add round-trip tests for every model.

Exit criteria:

- Domain models do not import renderers, agents, storage, CLI, or providers.
- Models can round-trip to/from JSON.
- Model validation is deterministic.

## Phase 3: Artifact Storage Layer

Purpose: Stop scattering file paths across the codebase.

Tasks:

1. Implement `storage/artifacts.py`.
2. Define canonical artifact names:
   - `episode_plan`
   - `story_plan`
   - `scene_plan`
   - `voiceover_plan`
   - `timing_plan`
   - `asset_plan`
   - `template_plan`
   - `render_plan`
   - `assembly_plan`
   - `final_review`
   - `pipeline_state`
   - `run_report`
3. Implement `artifact_path(video_dir, name)`.
4. Implement `write_json(video_dir, name, data)`.
5. Implement `read_json(video_dir, name)`.
6. Implement artifact existence/readiness checks.
7. Add tests for all canonical paths.

Exit criteria:

- New v2 code never manually builds cache paths.
- All v2 artifacts go through storage APIs.

## Phase 4: Pipeline Context And State

Purpose: Create the central runtime contract for pipeline stages.

Tasks:

1. Implement `pipeline/context.py`.
2. Implement `pipeline/state.py`.
3. Define `PipelineContext`:
   - video dir
   - settings
   - artifact store
   - run id
   - selected mode
   - dry-run flags
4. Define `PipelineState`:
   - current stage
   - completed stages
   - failed stages
   - artifact readiness
   - next actions
5. Add `StageResult` model.
6. Add tests for state updates and resume behavior.

Exit criteria:

- Every stage can report status consistently.
- Resume/retry behavior has a common state model.

## Phase 5: Agent Abstraction

Purpose: Move current development agents into a clean first-class agent layer.

Tasks:

1. Create `agents/base.py`.
2. Define `AgentInput`, `AgentOutput`, `AgentProvider`.
3. Move or wrap current role specs:
   - producer
   - story editor
   - scene writer
   - visual director
   - sound/music designer
   - publisher
4. Keep current prompt content where useful.
5. Rename `sound_music_designer` to `sound_director` at the v2 boundary.
6. Keep backward compatibility wrappers until migration is complete.
7. Add agent output validation.
8. Add tests for prompt building and response parsing.

Exit criteria:

- Agents no longer live under `planning/development` in the v2 path.
- Agent outputs map to domain models or validated intermediate schemas.

## Phase 6: Editorial, Script, And Scene Stages

Purpose: Build the creative draft pass.

Tasks:

1. Implement `editorial_stage.py`.
   - call Producer/Story Editor agents or deterministic fallback
   - write `editorial-plan.json`
2. Implement `script_stage.py`.
   - read `script.md`
   - parse metadata
   - create source script model
3. Implement `scene_stage.py`.
   - call Scene Writer agent or deterministic fallback
   - write `scene-plan.json`
   - include voiceover and voiceover_tts
   - include estimated duration only
4. Add tests with deterministic fallbacks.
5. Add tests with stub agent provider.

Exit criteria:

- A script can become a structured scene plan without rendering.
- Estimated durations are clearly marked as estimates.

## Phase 7: Voiceover Generation Stage

Purpose: Generate narration audio before final timing decisions.

Tasks:

1. Implement `generation/voiceover.py` v2 interface.
2. Implement provider abstraction for voiceover.
3. Implement `voiceover_stage.py`.
4. Generate one voiceover asset per narrated scene.
5. Write `voiceover-plan.json`.
6. Store output paths under `assets/voiceover/`.
7. Support fake provider for tests.
8. Add tests for generated and skipped voiceover.

Exit criteria:

- Voiceover generation is separate from visual and render planning.
- Fake voiceover provider can produce deterministic test files.

## Phase 8: Timing Reconciliation Stage

Purpose: Make real voiceover duration the spine of the production.

Tasks:

1. Implement audio duration probing.
2. Implement `timing_stage.py`.
3. Read generated voiceover files.
4. Measure actual duration.
5. Update scene timings.
6. Create visual beat timing slots.
7. Create music/SFX timing anchors.
8. Write `timing-plan.json`.
9. Add timing review artifact.
10. Add tests with fake audio durations.

Exit criteria:

- Real audio duration replaces estimated scene duration.
- Downstream visual/sound/template stages use `TimingPlan`.

## Phase 9: Visual Direction Stage

Purpose: Create visual plans against real timing.

Tasks:

1. Implement `visual_stage.py`.
2. Call Visual Director agent after timing is known.
3. Require visual clips to reference scene ids and timing anchors.
4. Preserve `anchor_text` support.
5. Normalize clips into `AssetPlan`.
6. Generate visual asset requests.
7. Write `asset-plan.json` for visual assets.
8. Add tests for:
   - one clip per short scene
   - multiple clips for long scene
   - anchor text validation
   - safe-area hints

Exit criteria:

- Visual planning follows actual voiceover timing.
- Visual assets are renderer-agnostic.

## Phase 10: Sound Direction Stage

Purpose: Create music, ambience, and SFX plans against real timing.

Tasks:

1. Implement `sound_stage.py`.
2. Call Sound Director agent after timing and visual clips exist.
3. Validate SFX against visual clip ids.
4. Validate music arcs against scene ids.
5. Normalize music/SFX/ambience into `AssetPlan`.
6. Write sound asset requests.
7. Add tests for:
   - music arc across scenes
   - SFX keyed to visual clip
   - invalid clip id rejection

Exit criteria:

- Sound design is tied to actual timing and visual anchors.

## Phase 11: Asset Generation Stage

Purpose: Generate all non-voice assets behind stable provider interfaces.

Tasks:

1. Implement `generation/images.py`.
2. Implement `generation/video.py`.
3. Implement `generation/music.py`.
4. Implement `generation/sfx.py`.
5. Add provider registry.
6. Support fake provider for tests.
7. Write generation summaries.
8. Add retry and cost controls.
9. Add tests for each asset kind.

Exit criteria:

- Asset generation does not know about renderers.
- Providers can be swapped without changing pipeline stages.

## Phase 12: Template Abstraction

Purpose: Make templates renderer-neutral.

Tasks:

1. Implement `templates/models.py`.
2. Implement `templates/registry.py`.
3. Implement `templates/library.py`.
4. Implement `templates/assignment.py`.
5. Implement `templates/slots.py`.
6. Implement `templates/validation.py`.
7. Define template capability profiles:
   - supported adapter
   - module kinds
   - slot types
   - timing behavior
   - safe areas
   - renderer requirements
8. Add tests for template registration and assignment.

Exit criteria:

- Core pipeline can assign templates without knowing After Effects specifics.

## Phase 13: Template Stage

Purpose: Assign templates/modules/slots after timing and assets exist.

Tasks:

1. Implement `template_stage.py`.
2. If templates disabled, write a no-template `template-plan.json`.
3. If templates enabled, call Creative Director agent or deterministic router.
4. Choose scene template assignments.
5. Fill text slots.
6. Fill visual slots.
7. Validate fit constraints.
8. Keep FFmpeg fallback for every scene.
9. Add tests for:
   - no-template mode
   - single template mode
   - multi-template mode
   - missing template fallback
   - text length validation
   - visual safe-area validation

Exit criteria:

- Template assignment is optional.
- Template assignment does not break FFmpeg-only rendering.

## Phase 14: Renderer Contracts

Purpose: Define the boundary renderers must implement.

Tasks:

1. Implement `renderers/base.py` v2 contract.
2. Define `RenderJob`.
3. Define `RenderedSegment`.
4. Define renderer capability checks.
5. Define renderer error types.
6. Add tests with fake renderer.

Exit criteria:

- Renderers accept render jobs and output rendered segments.
- Renderers do not call agents.
- Renderers do not mutate story/timing/template plans.

## Phase 15: FFmpeg Renderer V2

Purpose: Make the FFmpeg path excellent and independent.

Tasks:

1. Implement `renderers/ffmpeg/renderer.py`.
2. Implement scene segment rendering.
3. Implement still/video visual composition.
4. Implement voiceover/music/SFX mixing.
5. Implement captions/overlays where needed.
6. Implement `renderers/ffmpeg/assembly.py`.
7. Add tests using fake/minimal media where possible.
8. Ensure FFmpeg-only video can complete end to end.

Exit criteria:

- Obify can produce a complete video without After Effects.
- FFmpeg path becomes the baseline production path.

## Phase 16: Render Stage

Purpose: Convert plans into render jobs and execute them.

Tasks:

1. Implement `render_stage.py`.
2. Read EpisodePlan, TimingPlan, AssetPlan, TemplatePlan.
3. Create render jobs per scene/segment.
4. Select renderer per job.
5. Execute render jobs.
6. Write `render-plan.json`.
7. Write rendered segment outputs under `cache/renders/segments/`.
8. Support resume/skipping completed segments.
9. Add tests for fake renderer and FFmpeg renderer.

Exit criteria:

- Render stage is renderer-neutral.
- Render jobs are inspectable before execution.

## Phase 17: Assembly Stage

Purpose: Assemble rendered segments into the final video.

Tasks:

1. Implement `assembly_stage.py`.
2. Read rendered segments.
3. Create `assembly-plan.json`.
4. Execute final assembly.
5. Write `dist/final.mp4`.
6. Include chapters/metadata where available.
7. Add tests for fake and FFmpeg assembly.

Exit criteria:

- Final video assembly is independent from individual renderers.

## Phase 18: Review Stage

Purpose: Make quality gates explicit.

Tasks:

1. Implement `quality/checks.py`.
2. Implement `visual_review.py`.
3. Implement `audio_review.py`.
4. Implement `publishability.py`.
5. Implement `review_stage.py`.
6. Check:
   - output exists
   - duration matches timing
   - audio tracks exist
   - visual segments exist
   - template fit warnings
   - publish readiness
7. Write `final-review.json`.
8. Add tests for pass/fail cases.

Exit criteria:

- The pipeline can say whether the final video is ready.
- Failures include clear repair actions.

## Phase 19: Pipeline Orchestrator

Purpose: Make one clean command path run the whole system.

Tasks:

1. Implement `pipeline/orchestrator.py`.
2. Define stage order.
3. Add stage selection and resume controls.
4. Add dry-run mode.
5. Add stop-after-stage support.
6. Add run report.
7. Add integration tests using fake providers/renderers.

Exit criteria:

- One orchestrator can run the v2 pipeline end to end.
- The orchestrator is the only place that knows full stage order.

## Phase 20: CLI V2

Purpose: Expose the clean pipeline without leaking internals.

Tasks:

1. Add `obify produce-v2` or migrate `obify produce`.
2. Add options:
   - `--renderer ffmpeg|after_effects|auto|fake`
   - `--templates on|off|auto`
   - `--dry-run`
   - `--stop-after`
   - `--resume`
   - `--force`
3. Print concise summary:
   - current state
   - output path
   - next action
   - key artifacts
4. Add CLI tests.

Exit criteria:

- Users can run a complete v2 production from CLI.
- CLI output is understandable.

## Phase 21: After Effects Adapter V2

Purpose: Add AE as an optional renderer/template adapter after FFmpeg baseline is solid.

Tasks:

1. Implement `templates/adapters/after_effects.py`.
2. Implement AE template capability profile.
3. Implement AE inspection wrapper.
4. Implement AE mapping wrapper.
5. Implement AE slot-fill translation.
6. Implement `renderers/after_effects/runner.py`.
7. Make AE render jobs consume the same `RenderJob` model.
8. Keep AE execution explicit.
9. Add tests with fake AE runner.
10. Add real AE smoke/integration tests as optional/manual.

Exit criteria:

- AE support plugs into v2 without changing core pipeline.
- FFmpeg-only path still works with no AE installed.

## Phase 22: Template Library And Creative Director

Purpose: Let Obify choose templates intelligently without making the system chaotic.

Tasks:

1. Build template library index from registered templates.
2. Add Creative Director agent.
3. Add deterministic validation around agent choices.
4. Limit active template palette.
5. Prefer consistent visual systems.
6. Add scene/module assignment scoring.
7. Add tests for:
   - intro scene template
   - timeline scene template
   - lower-third overlay
   - FFmpeg fallback

Exit criteria:

- Template choices are high-quality but controlled.

## Phase 23: Publisher And Thumbnail Flow

Purpose: Keep publishing outputs separate from video rendering.

Tasks:

1. Move publisher agent into v2.
2. Generate title/description/tags.
3. Generate thumbnail creative brief.
4. Optionally generate thumbnail asset.
5. Write `publish-plan.json`.
6. Add tests.

Exit criteria:

- Publishing assets are produced after story/video plan is stable.
- Publishing does not interfere with video rendering.

## Phase 24: Migration From Old Code

Purpose: Move useful old code into v2 and mark the rest legacy.

Tasks:

1. Inventory old modules.
2. Label each module:
   - migrate
   - wrap
   - keep legacy
   - delete later
3. Migrate useful agent prompts.
4. Migrate FFmpeg renderer internals.
5. Migrate provider integrations.
6. Migrate useful AE inspection/mapping code behind v2 adapters.
7. Stop importing old planning code from v2.
8. Add migration notes.

Exit criteria:

- V2 code does not depend on old planning/development paths except through approved wrappers.

## Phase 25: Compatibility Layer

Purpose: Avoid breaking existing channels/videos immediately.

Tasks:

1. Add converter from old `plan.json` to v2 `EpisodePlan`.
2. Add converter from old manifests where needed.
3. Add command to upgrade an episode cache.
4. Add docs for old vs v2.
5. Add tests using existing sample episodes.

Exit criteria:

- Existing projects can be upgraded or run through v2 with clear behavior.

## Phase 26: Real End-To-End Test Episodes

Purpose: Prove the new system on actual production examples.

Test episodes:

1. FFmpeg-only short narration video.
2. FFmpeg-only 10 minute documentary.
3. Template-disabled episode.
4. Template-enabled but no AE installed.
5. AE template prepared but not executed.
6. AE template executed manually/optionally.

Exit criteria:

- FFmpeg-only end to end works.
- Template optional behavior works.
- AE absence does not break the system.
- Reports clearly explain readiness and next steps.

## Phase 27: Delete Or Archive Old Code

Purpose: Remove old code only after v2 is proven.

Deletion rules:

1. Do not delete old code until v2 equivalent exists.
2. Do not delete old code until tests cover the replacement.
3. Do not delete old code if existing projects still need it without a compatibility path.
4. Move uncertain modules to `legacy/` first.
5. Delete only after at least one milestone release passes.

Tasks:

1. Move old planning internals to `legacy/old_planning/`.
2. Move old AE expansion internals to `legacy/old_ae_expansion/`.
3. Remove obsolete CLI commands or hide them as legacy.
4. Remove duplicate artifact writers.
5. Remove old tests only after v2 tests replace them.
6. Update docs.

Exit criteria:

- Obify source tree is clean.
- The main pipeline has one obvious path.
- Legacy code is either removed or clearly isolated.

## Phase 28: Documentation

Purpose: Make the system understandable to users and future developers.

Docs to write:

1. `docs/architecture.md`
2. `docs/production-flow.md`
3. `docs/agents.md`
4. `docs/templates.md`
5. `docs/renderers.md`
6. `docs/after-effects.md`
7. `docs/artifacts.md`
8. `docs/migration-v2.md`

Exit criteria:

- A new developer can understand Obify without reading the whole codebase.
- A user can understand how to use Obify with or without After Effects.

## Phase 29: Release Gate

Purpose: Decide when v2 becomes the main Obify path.

V2 becomes default only when:

1. FFmpeg-only produce works end to end.
2. Voiceover timing reconciliation works.
3. Visual and sound stages use real timing.
4. Template-disabled mode works.
5. Template-enabled preparation works.
6. AE not installed does not break normal usage.
7. Final review reports clear pass/fail.
8. CLI is simple.
9. Docs are written.
10. Old path is either migrated, wrapped, or isolated.

## Immediate Next Step

Start with Phase 0 and Phase 1 only.

Do not implement all phases at once.

The first implementation milestone is:

```text
Create v2 skeleton
Add domain model shells
Add artifact storage layer
Add tests proving the new structure imports cleanly
```

After that, build the pipeline one stage at a time.

## Implementation Log

### 2026-06-18: Phase 0 And Phase 1 Started

Status:

- Current old implementation is preserved as-is.
- Existing uncommitted work is treated as a parts bin, not deleted.
- V2 skeleton packages exist for `app`, `domain`, `pipeline`, `agents`, `storage`, and `quality`.
- V2 domain shells exist for episode, scene, script, timing, assets, templates, render, and review.
- V2 pipeline shells exist for context, state, orchestrator, and planned stage boundaries.
- V2 agent shells exist for producer, story editor, scene writer, creative director, visual director, sound director, copy director, timing director, quality reviewer, and publisher.
- V2 storage shells exist for project and artifact references.
- Import tests now verify the clean architecture skeleton imports without pulling old planning internals.

Next phase after this checkpoint:

```text
Phase 2: Domain Model Foundation
```

Phase 2 should turn the current lightweight dataclass shells into the real typed contracts for the full production flow, while still keeping FFmpeg-only output and optional templates as first-class requirements.

### 2026-06-18: Phase 2 Domain Model Foundation Started

Status:

- Episode contracts now describe target format, production mode, audience, tone, language, and constraints.
- Script contracts now distinguish narration, dialogue, titles, captions, and lower-third text.
- Scene contracts now include scene role, beat kind, links to script segments, desired template tags, and asset references.
- Voiceover timing is now explicit through `VoiceoverPlan`, `TimingPlan`, and cue-level script/beat links.
- Asset contracts now separate creative asset requests from resolved artifact references.
- Template contracts now describe slot definitions, slot fills, assignment scope, renderer type, and fallback renderer.
- Render contracts now include renderer jobs, input asset IDs, template assignment IDs, render status, and assembly audio/subtitle paths.
- Review contracts now include severity, category, artifact IDs, fix hints, and report metadata.
- Tests now prove a realistic production handoff can be modeled from script to voiceover timing to asset generation to template fill to render job.

Validation:

```text
tests/unit/test_v2_structure.py: 5 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 152 passed
```

Next phase:

```text
Phase 3: Artifact Storage Layer
```

Phase 3 should make project folders, cache paths, manifests, and typed artifact references reliable enough for future stages to read/write without each stage inventing its own filesystem conventions.

### 2026-06-18: Phase 3 Artifact Storage Layer Started

Status:

- `ProjectRef` now owns the v2 episode folder layout: cache, pipeline, plans, reviews, templates, renders, assets, manifests, dist, and final output path.
- `ProjectRef.ensure_layout()` creates the standard episode directories for a v2 run.
- `CacheLayout` now provides named paths for stage state, plans, reviews, template files, generated assets, and render outputs.
- `ArtifactRef` now carries artifact metadata and can serialize/deserialize itself through manifest-safe path values.
- `ArtifactRegistry` now provides an immutable artifact collection with add, lookup, kind filtering, and manifest round-trip support.
- `ManifestStore` now provides the JSON read/write boundary used by future pipeline stages.
- Tests now create a temporary episode layout, write an artifact manifest, read it back, and restore artifact references relative to the project root.

Validation:

```text
tests/unit/test_v2_structure.py: 6 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 153 passed
```

Next phase:

```text
Phase 4: Pipeline Context And State
```

Phase 4 should make stage handoffs reliable by giving `PipelineContext` access to project/storage helpers and by making `PipelineState` carry typed plan artifacts without each stage reaching into random files.

### 2026-06-18: Phase 4 Pipeline Context And State Started

Status:

- `PipelineContext` now builds `ProjectRef`, `CacheLayout`, and `ManifestStore` helpers for every pipeline run.
- `PipelineContext.for_project()` now creates a context directly from a project reference.
- `PipelineContext.ensure_layout()` now delegates standard v2 folder creation to storage.
- `PipelineState` now carries explicit typed handoffs for episode, script, scenes, timing, assets, templates, render, assembly, and review.
- `PipelineState` now carries an `ArtifactRegistry` for generated media and data artifacts.
- `PipelineState` remains immutable; every `with_*` method returns a new state.
- `PipelineState.require_episode()`, `require_script()`, and `require_timing()` provide clear errors when required upstream plans are missing.
- `PipelineStage` is now exported from `obify.pipeline` for stage implementations.
- Tests now verify context storage helpers, immutable typed state handoffs, artifact registry updates, and orchestrator behavior.

Validation:

```text
tests/unit/test_v2_structure.py: 8 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 155 passed
```

Next phase:

```text
Phase 5: Agent Abstraction
```

Phase 5 should turn the agent boundary into a clean, first-class contract. Agents should produce intent and notes only; stages should validate that intent into typed domain plans.

### 2026-06-18: Phase 5 Agent Abstraction Started

Status:

- `AgentInput` now defines the read-only packet a pipeline stage sends into an agent.
- `AgentResult` now carries creative intent, notes, structured messages, confidence, and metadata.
- `AgentResult` remains immutable and provides helper methods for intent, notes, and messages.
- `AgentMessage` now gives agent output traceability with info, warning, and error levels.
- `CreativeAgent` now has an explicit role and accepts `AgentInput` instead of raw unstructured dictionaries.
- Agent role modules now expose stable `AGENT_NAME` and `AGENT_ROLE` constants for producer, story editor, scene writer, creative director, visual director, sound director, copy director, timing director, quality reviewer, and publisher.
- `AgentRegistry` now provides immutable role-based lookup and execution for concrete agent implementations.
- Tests now prove an agent can be registered by role, receive stage-prepared context, and return creative intent without mutating files or typed pipeline state.

Validation:

```text
tests/unit/test_v2_structure.py: 9 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 156 passed
```

Next phase:

```text
Phase 6: Script, Story, And Scene Stages
```

Phase 6 should introduce the first real v2 stages that turn initial episode intent into script and scene plans. These stages can use agents, but their output must be typed domain contracts in `PipelineState`.

### 2026-06-18: Phase 6 Script, Story, And Scene Stages Started

Status:

- Initial implementation created script before scenes, but this was later corrected so story comes before script.
- See the architecture correction note below for the current canonical flow.

Validation:

```text
tests/unit/test_v2_structure.py: 10 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 157 passed
```

Next phase:

```text
Phase 7: Voiceover Generation Stage
```

Phase 7 should add the voiceover stage contract. For now it can support a deterministic/fake provider so the pipeline can produce a `VoiceoverPlan` and artifact reference without requiring a paid TTS provider.

### 2026-06-18: Phase 7 Voiceover Generation Stage Started

Status:

- `VoiceoverProvider` now defines the provider boundary for narration generation.
- `FakeVoiceoverProvider` now provides a deterministic placeholder provider for tests and local development.
- `VoiceoverStage` now requires a `ScriptPlan`, creates the standard voiceover cache path, and produces a `VoiceoverPlan`.
- The placeholder provider writes a transcript artifact at `cache/assets/voiceover/voiceover.fake.txt` instead of pretending to generate playable audio.
- `VoiceoverStage` now stores the voiceover inside a `TimingPlan`, making voiceover duration the current timing spine.
- `VoiceoverStage` now registers the generated voiceover artifact in `PipelineState.artifact_registry`.
- Tests now run story, script, scene, and voiceover stages together and verify the timing spine, artifact registration, and placeholder transcript file.

Validation:

```text
tests/unit/test_v2_structure.py: 11 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 158 passed
```

Next phase:

```text
Phase 8: Timing Reconciliation Stage
```

Phase 8 should convert the voiceover duration and script segments into concrete timing cues per scene/segment. Later, real TTS alignment can replace the deterministic cue allocation without changing downstream visual, sound, template, or render stages.

### 2026-06-18: Phase 8 Timing Reconciliation Stage Started

Status:

- `TimingStage` now requires script and voiceover timing input from upstream stages.
- `TimingStage` now creates one `TimingCue` per script segment when detailed cues are not already present.
- Cue allocation is deterministic and proportional to estimated segment duration.
- The final cue is pinned to the voiceover duration so downstream stages receive a complete timeline.
- `TimingStage` preserves the `VoiceoverPlan` and timing source metadata.
- `TimingStage` now writes concrete actual duration and start/end metadata back onto scenes.
- Scene beats now inherit cue start/end times when they do not already have explicit timing.
- Tests now run story, script, scene, voiceover, and timing stages together and verify cue timing, scene duration, and beat timing.

Validation:

```text
tests/unit/test_v2_structure.py: 12 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 159 passed
```

Next phase:

```text
Phase 9: Visual Direction Stage
```

Phase 9 should turn timed scenes and beats into `AssetRequest` records for images/video. The stage can optionally use the visual director agent, but it must output typed asset requests that later generation providers can fulfill.

### 2026-06-18: Phase 9 Visual Direction Stage Started

Status:

- `VisualStage` now turns timed scene beats into typed `AssetRequest` records.
- Default visual prompts are deterministic and include beat description, scene title, narration context, no-readable-text guidance, no-modern-object guidance, tone, and documentary style.
- Visual requests now preserve scene ID, beat ID, script segment ID, duration, timing metadata, and style tags.
- Image/video kind selection is based on beat kind, with image as the safe default.
- `VisualStage` can optionally call a registered `visual_director` agent for prompt intent.
- Agent output remains intent only; `VisualStage` still owns validation into typed `AssetRequest` records.
- Tests now verify deterministic visual requests and agent-assisted visual prompt selection.

Validation:

```text
tests/unit/test_v2_structure.py: 14 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 161 passed
```

Next phase:

```text
Phase 10: Sound Direction Stage
```

Phase 10 should create typed music and SFX `AssetRequest` records from timed scenes, while keeping voiceover as the timing spine and preserving FFmpeg-only compatibility.

### 2026-06-18: Phase 10 Sound Direction Stage Started

Status:

- `SoundStage` now creates typed audio `AssetRequest` records for episode music and scene-level SFX/ambience.
- Sound requests append to the existing `AssetPlan` instead of replacing visual requests.
- Music requests cover the full voiceover/timing duration and are marked to duck under voiceover.
- SFX requests are tied to scene IDs, actual scene duration, scene role, and start/end timing metadata.
- SFX requests are optional by default so missing ambience does not block FFmpeg-only video output.
- `SoundStage` can optionally call a registered `sound_director` agent for music/SFX prompt intent.
- Agent output remains intent only; `SoundStage` validates it into typed `AssetRequest` records.
- Tests now verify visual requests are preserved, music/SFX requests are appended, scene timing is preserved, and the sound director agent can provide prompt intent.

Validation:

```text
tests/unit/test_v2_structure.py: 16 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 163 passed
```

Next phase:

```text
Phase 11: Asset Generation Stage
```

Phase 11 should turn requested assets into resolved `AssetRef` records. It should start with deterministic placeholder generation for images, music, and SFX so the pipeline can run end to end without external providers, then later plug in real OpenAI/FAL/audio providers behind the same contract.

### 2026-06-18: Phase 11 Asset Generation Stage Started

Status:

- `AssetProvider` now defines the provider boundary for resolving `AssetRequest` records into files.
- `PlaceholderAssetProvider` now deterministically generates local placeholder files for requested images, video, music, SFX, voiceover-like assets, and data.
- `AssetStage` now resolves requested assets into typed `AssetRef` records.
- Generated asset paths use the standard cache layout under `cache/assets/{kind}/`.
- Resolved asset paths are stored relative to the episode root for portable manifests and renderer inputs.
- Generated assets are registered into `PipelineState.artifact_registry`.
- The stage skips requests that already have resolved assets, allowing future resume/cache behavior.
- Tests now run story, script, scene, voiceover, timing, visual, sound, and asset stages together and verify placeholder files, `AssetRef` records, and artifact registry entries.

Validation:

```text
tests/unit/test_v2_structure.py: 17 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 164 passed
```

Next phase:

```text
Phase 12: Template Abstraction
```

Phase 12 should define renderer-neutral template metadata, slots, adapters, and compatibility behavior. Templates must remain optional so FFmpeg-only production still works without After Effects or any template installed.

### 2026-06-18: Phase 12 Template Abstraction Started

Status:

- Added a v2 renderer-neutral template abstraction beside the existing older template package code.
- `TemplateSpec` now describes template ID, name, renderer, slots, tags, duration, supported scope, and metadata.
- `TemplateRegistry` now provides immutable in-memory registration, lookup, renderer filtering, and tag matching.
- `TemplateAdapter` now defines the neutral inspect/compatibility boundary for future FFmpeg, After Effects, Remotion, and static adapters.
- `StaticTemplateAdapter` now provides a built-in FFmpeg/static-compatible adapter with image, title, and voiceover slots.
- `TemplateCompatibilityReport` and `TemplateCompatibilityIssue` now describe adapter compatibility without tying the pipeline to After Effects.
- Domain template type exports now include `TemplateRenderer` and `TemplateSlotKind` for v2 template consumers.
- The new v2 exports are aliased in `obify.templates.__init__` to avoid colliding with older compatibility classes.
- Tests now verify static template inspection, registry lookup/tag matching, required slots, and renderer mismatch reporting.

Validation:

```text
tests/unit/test_v2_structure.py: 19 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 166 passed
```

Next phase:

```text
Phase 13: Template Stage
```

Phase 13 should use the v2 template abstraction to assign optional templates to scenes or beats. It should default to FFmpeg/static fallback behavior when no template library is configured.

### 2026-06-18: Phase 13 Template Stage Started

Status:

- `TemplateStage` now assigns optional templates to scenes using the v2 template abstraction.
- When no registry is configured, `TemplateStage` builds a static fallback registry from `StaticTemplateAdapter`.
- The default fallback template is `documentary-photo-card`, which is FFmpeg/static compatible.
- Template selection uses scene desired template tags when available, then falls back to any scene-compatible template.
- Scene assignments now fill text slots from scene titles.
- Image/video slots are filled from resolved scene assets.
- Audio slots are filled from the current voiceover path when available.
- Template assignments remain renderer-neutral and do not perform rendering.
- Tests now run the pipeline through asset generation and template assignment, verifying static fallback assignments and slot fills.

Validation:

```text
tests/unit/test_v2_structure.py: 20 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 167 passed
```

Next phase:

```text
Phase 14: Renderer Contracts
```

Phase 14 should define the renderer-neutral contract for converting typed render jobs into output segment files. Renderers must consume `RenderPlan` and resolved artifacts/templates, not own story, timing, agents, or asset generation.

### 2026-06-18: Phase 14 Renderer Contracts Started

Status:

- Added v2 renderer request/result/context contracts beside the existing legacy renderer API.
- `RendererContext` now carries project root and resolved artifact paths for render execution.
- `RenderJobRequest` now wraps one typed `RenderJob` plus renderer context.
- `RenderJobResult` now captures job ID, output path, renderer name, success, and message.
- `V2Renderer` now defines the renderer-neutral job execution protocol.
- `FakeV2Renderer` now writes deterministic render marker files for tests and local development.
- The old `RenderRequest`, `Renderer`, and `FakeRenderer` remain intact for legacy compatibility.
- Tests now verify one planned `RenderJob` can be executed through the v2 renderer contract without story, agent, template-selection, or asset-generation logic inside the renderer.

Validation:

```text
tests/unit/test_v2_structure.py: 21 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 168 passed
```

Next phase:

```text
Phase 15: FFmpeg Renderer V2
```

Phase 15 should add the first real renderer implementation behind the v2 renderer contract. It should still be simple and robust: consume planned jobs and resolved assets, render deterministic scene segments, and avoid owning pipeline decisions.

### 2026-06-18: Phase 15 FFmpeg Renderer V2 Started

Status:

- Added `FFmpegV2Renderer` beside the legacy `FFmpegRenderer`.
- `FFmpegV2Renderer` consumes `RenderJobRequest` and returns `RenderJobResult` through the v2 renderer contract.
- The v2 FFmpeg renderer does not import or own story, timing, agents, asset generation, or template selection.
- The current implementation writes deterministic FFmpeg render-plan segment files for local development and tests.
- This keeps the v2 renderer boundary stable while real media-provider outputs and full FFmpeg command generation are added later.
- The legacy `FFmpegRenderer` and old `SceneList` render path remain intact.
- Tests now verify the v2 FFmpeg renderer consumes a planned job and writes a deterministic output through the renderer contract.

Validation:

```text
tests/unit/test_v2_structure.py: 22 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 169 passed
```

Next phase:

```text
Phase 16: Render Stage
```

Phase 16 should create `RenderPlan` jobs from scenes, timing, templates, and resolved assets, then optionally execute those jobs through registered renderers.

### 2026-06-18: Phase 16 Render Stage Started

Status:

- `RenderStage` now creates one `RenderJob` per scene from timed scenes, resolved assets, and template assignments.
- Static template assignments are mapped to the FFmpeg renderer for fallback compatibility.
- Render jobs now include scene ID, output path, duration, template assignment ID, input asset IDs, status, and metadata.
- `RenderStage` defaults to planning-only mode so render planning can run without installed renderers.
- `RenderStage` can optionally execute jobs when a renderer registry is provided.
- Executed jobs update status to rendered/failed and register render artifacts.
- Missing renderer implementations fail only the affected jobs with explicit metadata.
- Tests now verify render planning and execution through `FFmpegV2Renderer`.

Validation:

```text
tests/unit/test_v2_structure.py: 23 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 170 passed
```

Next phase:

```text
Phase 17: Assembly Stage
```

Phase 17 should create the final assembly plan from rendered scene segments. It should keep assembly separate from segment rendering so FFmpeg, After Effects, Remotion, or other renderers can all feed the same final assembly path.

### 2026-06-18: Phase 17 Assembly Stage Started

Status:

- `AssemblyStage` now creates an `AssemblyPlan` from render job outputs.
- Assembly can require fully rendered jobs or accept planned/ready jobs for inspection mode.
- Segment paths are ordered from render jobs and remain relative to the episode root.
- Final output defaults to the project `dist/final.mp4` path.
- The current voiceover path is carried into the assembly plan as audio input.
- Assembly metadata records segment count, source render job IDs, and whether rendered segments were required.
- Assembly remains separate from segment rendering so FFmpeg, After Effects, Remotion, or future renderers can all feed the same final assembly path.
- Tests now verify assembly after executed v2 FFmpeg render jobs.

Validation:

```text
tests/unit/test_v2_structure.py: 24 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 171 passed
```

Next phase:

```text
Phase 18: Review Stage
```

Phase 18 should create a quality/review report from the typed pipeline state. It should check for missing required plans, missing assets, failed render jobs, empty assembly plans, and publishability blockers.

### 2026-06-18: Phase 18 Review Stage Started

Status:

- `ReviewStage` now creates a typed `ReviewReport` from the current pipeline state.
- Required plans are checked: episode, script, scenes, timing, assets, render, and assembly.
- Required unresolved asset requests are publishability errors.
- Placeholder generated assets are warnings, not blockers.
- Failed render jobs are errors.
- Ready/planned render jobs are warnings because they still need execution before publishing.
- Empty assembly plans and missing final output paths are errors.
- Review metadata records finding, error, and warning counts.
- Tests now verify a complete placeholder pipeline passes with warnings and an empty state fails with clear errors.

Validation:

```text
tests/unit/test_v2_structure.py: 26 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 173 passed
```

Next phase:

```text
Phase 19: Pipeline Orchestrator
```

Phase 19 should create the first reusable v2 production orchestrator preset that wires the stages together in the intended order, while keeping execution modes configurable.

### 2026-06-18: Phase 19 Pipeline Orchestrator Started

Status:

- Added `ProductionPipelineOptions` for configuring the standard v2 production pipeline.
- Added `build_production_orchestrator()` to create the reusable stage preset.
- Added `run_production_pipeline()` as the standard one-call v2 production entry point.
- The preset wires stages in the intended order: story, script, scene, voiceover, timing, visual, sound, asset, template, render, assembly, review.
- Render execution is configurable through `execute_render`.
- Assembly strictness is configurable through `require_rendered_assembly`.
- Review inclusion is configurable through `include_review`.
- A default FFmpeg v2 renderer is registered when render execution is enabled and no FFmpeg renderer is provided.
- Tests now verify the full preset in planning mode and render-execution mode.

Validation:

```text
tests/unit/test_v2_structure.py: 28 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 175 passed
```

Next phase:

```text
Phase 20: CLI V2
```

Phase 20 should expose the clean v2 pipeline through a simple CLI entry point without replacing the existing legacy commands yet.

### 2026-06-18: Phase 20 CLI V2 Started

Status:

- Added a new `obify v2` CLI group without replacing existing legacy commands.
- Added `obify v2 run EPISODE_DIR` as the first clean v2 command.
- The command accepts `--title`, `--prompt`, `--prompt-file`, `--execute-render`, `--require-rendered-assembly`, and `--skip-review`.
- The command runs the standard v2 production preset with the canonical editorial-first flow.
- Planning mode creates v2 cache artifacts and reports planned render jobs.
- Render-execution mode writes deterministic v2 FFmpeg segment outputs through the renderer contract.
- CLI output reports the flow, assembly output path, segment count, render job count, execution mode, and review result.
- Tests now verify planning mode and render-execution mode through `CliRunner`.

Validation:

```text
tests/unit/test_cli.py -k "v2_run": 2 passed
tests/unit/test_v2_structure.py: 28 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 175 passed
```

Known unrelated legacy CLI test status:

```text
tests/unit/test_cli.py: 109 passed, 9 failed
```

The failing full CLI tests are in older command surfaces around `init`, legacy create/plan/script scaffolding, manifest option text, and an existing renderer mock signature expectation. They are not from the new `obify v2 run` command, but they should be handled before treating the whole CLI suite as release-green.

Next phase:

```text
Phase 21: After Effects Adapter V2
```

Phase 21 should introduce the v2 After Effects adapter behind the renderer-neutral template abstraction, without making After Effects required for normal FFmpeg-only production.

### 2026-06-18: Architecture Correction - Editorial Before Script

Status:

- Corrected the canonical v2 flow from `script -> story` to `editorial -> script -> scene`.
- Renamed the domain/stage language from story to editorial so Obify can support news, explainers, tutorials, documentaries, and other non-fiction formats.
- Added `EditorialPlan` and `EditorialBeat` domain contracts.
- `EditorialStage` now creates the editorial structure from prompt/source/editorial text.
- `ScriptStage` now writes script segments from `EditorialPlan` when available, with fallback support for direct script text.
- Added `SceneStage` to convert `ScriptPlan` segments into scene plans and visual beats.
- `PipelineState` now carries `editorial` as a first-class typed handoff.
- `ReviewStage` now treats a missing editorial plan as an editorial error.
- The standard production preset now runs `EditorialStage -> ScriptStage -> SceneStage`.
- Tests now verify the corrected stage order and editorial-to-script metadata handoff.

Validation:

```text
tests/unit/test_v2_structure.py: 28 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 175 passed
```

### 2026-06-18: Phase 21 After Effects Adapter V2 Started

Status:

- Added `AfterEffectsEnvironment` as the v2 optional After Effects executable configuration.
- Added `AfterEffectsTemplateAdapter` behind the renderer-neutral v2 template abstraction.
- The adapter can inspect an AE template identity into a `TemplateSpec` without importing, scripting, or rendering After Effects.
- AE templates now advertise text, visual, and voiceover slots through the same typed slot model used by the rest of v2.
- Compatibility checks now report renderer mismatches, missing visual placeholders, missing After Effects app paths, and missing `aerender.exe`.
- After Effects remains optional: missing AE is a warning in planning mode and only becomes an error when `require_installed=True`.
- FFmpeg-only production is unaffected because AE support lives behind the template adapter boundary.
- Tests now verify planning without an AE installation, strict installation requirements, and clean import wiring.

Validation:

```text
tests/unit/test_v2_structure.py: 30 passed
tests/unit/test_cli.py -k "v2_run": 2 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 177 passed
```

Next phase:

```text
Phase 22: Template Library And Creative Director Routing
```

Phase 22 should connect the clean template abstraction to the creative decision layer: the system should be able to register multiple template specs, score/select scene-level templates, and keep FFmpeg/static and After Effects templates in the same library without forcing AE execution.

### 2026-06-18: Phase 22 Template Library And Creative Director Routing Started

Status:

- Added `TemplateCandidateScore`, `TemplateRoute`, and `TemplateRouter` to the v2 template abstraction.
- Template routing now scores scene-capable templates instead of using the first matching candidate.
- Scoring considers desired scene tags, scene role tags, visual slots, text slots, and renderer preference.
- `TemplateStage` now routes each scene through `TemplateRouter` and records the winning route reason.
- Template assignments now carry route score, candidate count, and ordered candidate template ids.
- Static/FFmpeg-compatible and After Effects templates can live in the same `TemplateRegistry`.
- Scene-level routing can select an After Effects template in planning mode without requiring AE to be installed or executed.
- The default pipeline still falls back to the built-in static template when no registry is provided.
- Tests now verify a timeline/history scene selects an AE timeline template over a static fallback while leaving execution optional.

Validation:

```text
tests/unit/test_v2_structure.py: 31 passed
tests/unit/test_cli.py -k "v2_run": 2 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 178 passed
```

Next phase:

```text
Phase 23: Renderer Capability Gating
```

Phase 23 should make render planning aware of renderer availability. If a selected template needs After Effects but AE execution is unavailable, Obify should either keep the job as planned/blocked with a clear reason or choose an allowed fallback renderer/template depending on production mode.

### 2026-06-18: Phase 23 Renderer Capability Gating Started

Status:

- Added `blocked` as a first-class v2 render job status.
- `RenderStage` now accepts an explicit list of available renderers.
- `RenderStage` now records requested renderer, available renderers, and capability decisions on each render job.
- If a scene selects an unavailable renderer, the stage can keep the job blocked with a clear `renderer_unavailable` reason.
- If configured with fallback policy, the stage can reroute an unavailable template renderer to the default available renderer.
- Blocked jobs are skipped during execution instead of being converted into generic renderer registration failures.
- `ReviewStage` now treats blocked render jobs as publishability errors with a clear fix hint.
- Tests now verify unavailable After Effects templates block by default, can fallback to FFmpeg when configured, and fail final review when still blocked.

Validation:

```text
tests/unit/test_v2_structure.py: 34 passed
tests/unit/test_cli.py -k "v2_run": 2 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 181 passed
```

Next phase:

```text
Phase 24: Production Mode Policy
```

Phase 24 should connect capability gating to user-facing production modes. For example, FFmpeg-only mode should prefer/fallback to FFmpeg-safe templates, AE mode should block if After Effects is unavailable, and hybrid mode should allow AE where available while falling back clearly where needed.

### 2026-06-18: Phase 24 Production Mode Policy Started

Status:

- Added `ProductionModePolicy` as the v2 policy object for renderer/template behavior.
- Added `production_mode` to `ProductionPipelineOptions`.
- Added a public `production_policy_for_options()` helper.
- The standard production preset now derives template renderer preference, available renderers, and unavailable-renderer policy from production mode.
- `ffmpeg` mode prefers static/FFmpeg-safe templates and falls back to FFmpeg when another renderer is unavailable.
- `after_effects` mode prefers After Effects and blocks unavailable AE render jobs instead of silently falling back.
- `hybrid` mode prefers After Effects creatively but allows FFmpeg fallback when AE is unavailable.
- `run_production_pipeline()` now reads `context.settings["production_mode"]` when explicit options are not provided.
- `obify v2 run` now accepts `--production-mode ffmpeg|after_effects|hybrid` and prints the chosen mode.
- Tests now verify production policies and CLI mode selection.

Validation:

```text
tests/unit/test_v2_structure.py: 37 passed
tests/unit/test_cli.py -k "v2_run": 3 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 184 passed
```

Next phase:

```text
Phase 25: Template Library Loading
```

Phase 25 should move beyond in-memory test registries by loading simple v2 template specs from episode/channel template library files. This gives Obify a practical place to install templates before deeper After Effects inspection and mapping are wired into v2.

### 2026-06-18: Phase 25 Template Library Loading Started

Status:

- Added `library_v2.py` for simple v2 template library loading without touching the older legacy template library module.
- Added `load_template_registry()` to load renderer-neutral `TemplateSpec` entries from YAML files or directories.
- Added conventional discovery for `episode/templates/template.library.yaml`, `templates.yaml`, `templates.yml`, and `*.template.yaml`.
- Added `TemplateLibraryLoadError` for malformed library files.
- Template library entries now support id, name, renderer, tags, duration, scope flags, slots, and metadata.
- `TemplateStage` now loads a registry from `context.settings["template_library_paths"]` and conventional episode template files before falling back to the built-in static template.
- The public `obify.templates` package now exports the v2 library loader helpers.
- Tests now verify loading an After Effects template spec from YAML and routing a scene through an episode-local template library.

Validation:

```text
tests/unit/test_v2_structure.py: 39 passed
tests/unit/test_cli.py -k "v2_run": 3 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 186 passed
```

Next phase:

```text
Phase 26: Scaffold Template Library Files
```

Phase 26 should update the v2-facing channel/video scaffolding so new projects have an obvious `templates/` location and a starter `template.library.yaml` showing users how to register FFmpeg/static and After Effects templates.

### 2026-06-18: Phase 26 Scaffold Template Library Files Started

Status:

- Channel creation now writes `templates/template.library.yaml`.
- Episode creation now writes `templates/template.library.yaml`.
- Starter libraries are valid v2 template library files with a safe `documentary-photo-card` static template.
- Starter libraries include a commented After Effects registration example for inspected/mapped AE templates.
- Channel command guides now explain the v2 scene-level template routing library file.
- Channel command guides still preserve the legacy AE package/adapters folder guidance.
- V2 template library discovery now includes channel-level libraries for episodes under `channels/<slug>/videos/<episode>`.
- Episode-level libraries are discovered after channel-level libraries so episode entries can override channel defaults by id.
- Tests now verify channel scaffold libraries, episode scaffold libraries, and channel+episode v2 discovery order.

Validation:

```text
tests/unit/test_v2_structure.py: 40 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_run": 5 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 187 passed
```

Next phase:

```text
Phase 27: V2 Template Library CLI
```

Phase 27 should add small v2 CLI commands to list and validate the discovered template library for an episode or channel. This gives users immediate feedback that their installed template specs are visible before running the full production pipeline.

### 2026-06-18: Phase 27 V2 Template Library CLI Started

Status:

- Added `obify v2 templates` as a small v2 template-library command group.
- Added `obify v2 templates list PROJECT` to show discovered template library files and loaded template specs.
- Added `obify v2 templates validate PROJECT` to fail clearly when no library exists or when a library is malformed.
- Validation errors now surface the v2 template library loader message directly in CLI output.
- The commands work for episode and channel paths through the same discovery logic used by `TemplateStage`.
- Tests now verify listing an After Effects template, successful validation, and malformed-library failure.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 6 passed
tests/unit/test_v2_structure.py: 40 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 187 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 8 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 28: Template Library Install Command
```

Phase 28 should add a small v2 command for registering a template spec into `templates/template.library.yaml` without users hand-editing YAML every time. It should stay metadata-only for now: no AE inspection, file copying, or rendering yet.

### 2026-06-18: Phase 28 Template Library Install Command Started

Status:

- Added `register_template_spec()` to write v2 template specs into a library file.
- Added `default_template_library_path()` for the canonical writable `templates/template.library.yaml`.
- Template registration inserts new specs or replaces existing specs with the same id.
- Added `obify v2 templates install PROJECT TEMPLATE_ID`.
- The install command supports renderer, name, routing tags, slots, package path metadata, custom metadata, and scene/episode support flags.
- Install is metadata-only: it does not copy template packages, inspect AE files, or render anything.
- Installed specs are validated by reloading the resulting library file before the command reports success.
- Tests now verify installing a new AE template spec, replacing an existing spec, and failing invalid slot input.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 9 passed
tests/unit/test_v2_structure.py: 40 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 187 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 11 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 29: Template Selection Preview
```

Phase 29 should add a dry preview that runs enough of the v2 planning/template stages to show which templates would be selected per scene, without rendering. This will make template routing understandable before users spend time generating media or invoking After Effects.

### 2026-06-18: Phase 29 Template Selection Preview Started

Status:

- Added `obify v2 templates preview PROJECT`.
- Preview runs only `EditorialStage`, `ScriptStage`, `SceneStage`, and `TemplateStage`.
- Preview does not run voiceover, timing, visual asset generation, render planning, assembly, or review.
- Preview uses the same production-mode renderer preference policy as the normal v2 pipeline.
- Preview prints scene count, assignment count, selected template per scene, renderer, route score, route reason, and candidate ids.
- Malformed template libraries fail clearly before preview output.
- Tests now verify previewed scene assignments and malformed-library failure.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 11 passed
tests/unit/test_v2_structure.py: 40 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 187 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 13 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 30: Template Library Docs And Command Guide Refresh
```

Phase 30 should update user-facing docs and command guide examples around the new v2 template library commands: list, validate, install, preview, and run with production modes.

### 2026-06-18: Phase 30 Template Library Docs And Command Guide Refresh Started

Status:

- Updated the command reference with the v2 template library workflow.
- Documented `obify v2 templates list`, `validate`, `install`, and `preview`.
- Documented `obify v2 run --production-mode ffmpeg|after_effects|hybrid`.
- Updated the After Effects guide to explain the difference between v2 template library metadata and deeper AE package inspection/mapping.
- Added v2 template library examples to the generated channel `command.md`.
- Added README pointers for the clean v2 template library workflow.
- Tests now verify the scaffolded command guide includes the new v2 template commands.

Validation:

```text
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 13 passed
tests/unit/test_v2_structure.py: 40 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 187 passed
```

Next phase:

```text
Phase 31: V2 State Persistence
```

Phase 31 should start persisting typed v2 stage outputs to `cache/plans`/`cache/pipeline` so the clean pipeline becomes inspectable and resumable instead of only returning in-memory state.

### 2026-06-18: Phase 31 V2 State Persistence Started

Status:

- Added `PipelineStatePersistence` as the v2 persistence helper.
- `PipelineOrchestrator` now persists inspectable JSON snapshots after each stage by default.
- Added `persist_state=False` for dry runs and previews that should not write pipeline artifacts.
- Stage snapshots are written under `cache/pipeline/<stage>/state.json`.
- The latest pipeline index is written to `cache/pipeline/latest/state.json`.
- Typed plan snapshots are written under `cache/plans`, including episode, editorial, script, scenes, timing, assets, templates, render, assembly, and review when present.
- `obify v2 templates preview` explicitly disables persistence so it remains a dry template-routing preview.
- Tests now verify stage snapshots, latest state, and plan files from a v2 production run.

Validation:

```text
tests/unit/test_v2_structure.py: 41 passed
tests/unit/test_cli.py -k "v2_": 11 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 188 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 13 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 32: V2 Inspect Command
```

Phase 32 should add a small CLI command to inspect persisted v2 pipeline state and plan artifacts from `cache/pipeline` and `cache/plans`, so users can understand what the clean pipeline produced without opening JSON files manually.

### 2026-06-18: Phase 32 V2 Inspect Command Started

Status:

- Added `obify v2 inspect PROJECT`.
- Inspect reads `cache/pipeline/latest/state.json`.
- Inspect lists persisted plan artifacts under `cache/plans`.
- Inspect summarizes scene count, artifact count, scene plan count, template assignments, render job statuses, and review status.
- Inspect fails clearly when no persisted v2 state exists yet.
- Tests now verify successful inspection after `obify v2 run` and missing-state failure.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 13 passed
tests/unit/test_v2_structure.py: 41 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 188 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 15 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 33: V2 Resume Skeleton
```

Phase 33 should add the first safe resume foundation: read persisted artifacts when present, report resumable stages, and prepare the state-loading contract before actual partial-stage skipping is enabled.

### 2026-06-18: Phase 33 V2 Resume Skeleton Started

Status:

- Added `PipelineResumeSnapshot` as a read-only summary of persisted v2 pipeline state.
- Added `load_resume_snapshot()` to read `cache/pipeline/latest/state.json`, completed stage snapshots, and available plan artifacts without running or rehydrating stages.
- Exported the resume snapshot contract from `obify.pipeline`.
- Added `obify v2 resume PROJECT`.
- The resume command reports latest stage, completed stages, available plans, scene count, artifact count, and clearly states that resume execution is not enabled yet.
- Missing persisted state fails clearly instead of creating new work.
- Tests now verify the snapshot loader, the missing-state behavior, and the CLI resume status command.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 15 passed
tests/unit/test_v2_structure.py: 43 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 190 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 17 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 34: V2 Stage Rehydration Contract
```

Phase 34 should define how persisted plan JSON becomes typed `PipelineState` again for safe partial resume. It should start with plan-by-plan loading contracts and validation, not stage skipping yet.

### 2026-06-18: Phase 34 V2 Stage Rehydration Contract Started

Status:

- Added `PipelineRehydrationError` for clear failures when persisted v2 plans cannot be loaded.
- Added `load_state_from_plans()` to rebuild typed `PipelineState` from persisted `cache/plans/*.json` artifacts.
- Rehydration now supports episode, editorial, script, scenes, timing, assets, templates, render, assembly, and review plans.
- The loader validates required fields, unknown fields, scene-plan shape, and nested dataclass/tuple structures.
- Exported the rehydration contract from `obify.pipeline`.
- Updated `obify v2 resume PROJECT` to validate that persisted plans are loadable into typed state before reporting resume readiness.
- Resume still does not execute or skip stages; it only proves the persisted typed state contract.
- Tests now verify full typed state rehydration, invalid plan rejection, and CLI resume failure for corrupted persisted plans.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 16 passed
tests/unit/test_v2_structure.py: 45 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 192 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 18 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 35: V2 Resume Runner Dry Contract
```

Phase 35 should add a dry resume runner contract that can decide which stage would run next from a typed rehydrated state, without executing the next stage yet.

### 2026-06-18: Phase 35 V2 Resume Runner Dry Contract Started

Status:

- Added `STANDARD_PRODUCTION_STAGE_ORDER` for the canonical v2 production resume order.
- Added `PipelineResumeDryRun` as the dry resume planning result.
- Added `plan_resume_dry_run()` to decide completed stages, next stage, and remaining stages from typed `PipelineState`.
- Stage completion is based on typed state, not only the persisted latest-stage marker.
- Completion checks distinguish voiceover from timing: voiceover needs a voiceover plan, timing needs timeline cues.
- Visual, sound, and asset completion are checked through asset request/asset resolution state.
- Updated `obify v2 resume PROJECT` to print the next stage and remaining stages while still refusing to execute resume work.
- Tests now verify complete-pipeline dry resume, partial-state next-stage selection, and CLI dry resume output.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 16 passed
tests/unit/test_v2_structure.py: 47 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 194 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 18 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 36: V2 Resume Runner Execute One Stage
```

Phase 36 should allow an explicitly requested resume dry run to execute exactly one next stage from rehydrated state, persist the result, and stop. It should still avoid open-ended multi-stage resume until one-stage resume is proven.

### 2026-06-18: Phase 36 V2 Resume Runner Execute One Stage Started

Status:

- Added `build_production_stages()` and `production_stage_by_name()` so resume uses the same standard v2 stage construction as normal production runs.
- Added `PipelineResumeStepResult` as the one-stage resume execution result.
- Added `execute_resume_next_stage()` to execute exactly one next stage from typed rehydrated state.
- One-stage resume persists the updated state and plan artifacts through the same `PipelineStatePersistence` boundary.
- `obify v2 resume PROJECT` remains status-only by default.
- Added `obify v2 resume PROJECT --execute-next-stage` to run one next stage and stop.
- Added `--production-mode ffmpeg|after_effects|hybrid` to resume so template/render stages use the same renderer policy as v2 runs.
- Complete pipelines no-op cleanly when one-stage resume is requested.
- Tests now verify direct one-stage execution, complete-pipeline no-op behavior, and CLI execution from a `--skip-review` run.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 17 passed
tests/unit/test_v2_structure.py: 49 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 196 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 19 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 37: V2 Resume Multi-Step Guardrails
```

Phase 37 should add guarded multi-step resume with explicit limits, clear stop conditions, and strong default safety. It should build on one-stage resume instead of bypassing it.

### 2026-06-18: Phase 37 V2 Resume Multi-Step Guardrails Started

Status:

- Added `PipelineResumeRunResult` as the guarded multi-step resume result.
- Added `execute_resume_until_stop()` to run multiple resume stages through the one-stage resume executor.
- Multi-step resume requires an explicit positive `max_steps`.
- Multi-step resume stops when the pipeline completes, when `max_steps` is reached, or when a stage fails to advance the next-stage cursor.
- `obify v2 resume PROJECT` remains status-only by default.
- Added `obify v2 resume PROJECT --execute-until-complete --max-steps N`.
- `--execute-next-stage` and `--execute-until-complete` are mutually exclusive.
- CLI output now reports executed stages, stop reason, next stage, and remaining stages.
- Tests now verify max-step stopping, complete stopping, max-step validation, CLI guarded execution, and invalid execution-mode combinations.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 19 passed
tests/unit/test_v2_structure.py: 52 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 199 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 21 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 38: V2 Resume Docs And Operator Guide
```

Phase 38 should document inspect/resume behavior, explain one-stage versus guarded multi-step resume, and update the command guide so users know the safe recovery workflow.

### 2026-06-18: Phase 38 V2 Resume Docs And Operator Guide Started

Status:

- Updated the command reference with `obify v2 inspect`.
- Documented status-only `obify v2 resume`.
- Documented one-stage resume with `--execute-next-stage`.
- Documented guarded multi-step resume with `--execute-until-complete --max-steps N`.
- Added v2 recovery guidance: inspect first, check typed resume readiness, execute one stage for safest recovery, use multi-step only with a known limit.
- Updated the README quick v2 command list with inspect/resume and the persisted-state recovery note.
- Updated the After Effects operator guide with v2 inspect/resume recovery guidance for interrupted template-oriented runs.
- Added the After Effects guide to the docs index.
- Updated generated channel `command.md` with v2 inspect/resume commands and safety language.
- Tests now verify scaffolded channel guides include v2 inspect and resume recovery commands.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 19 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 199 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 21 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 39: V2 Artifact Registry Rehydration
```

Phase 39 should rehydrate the artifact registry from persisted plans and generated asset paths, so resumed stages can reason about artifacts without relying only on plan-local fields.

### 2026-06-18: Phase 39 V2 Artifact Registry Rehydration Started

Status:

- `load_state_from_plans()` now rebuilds the v2 artifact registry after typed plan rehydration.
- Voiceover artifacts are restored from `TimingPlan.voiceover`.
- Generated/selected media artifacts are restored from `AssetPlan.assets`.
- Render artifacts are restored from rendered jobs, or from render output paths that already exist.
- Planned render jobs without rendered outputs are not treated as artifacts.
- Final assembly output is restored as an artifact only when the final output file exists.
- Rehydrated artifacts are rooted against the episode project path and include provenance metadata.
- Tests now verify voiceover/media artifact rehydration and rendered segment artifact rehydration.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 19 passed
tests/unit/test_v2_structure.py: 53 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 200 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 21 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 40: V2 Resume Render Context Hardening
```

Phase 40 should use the rehydrated artifact registry to harden render-context handoffs, especially for resumed render execution and future After Effects render jobs.

### 2026-06-18: Phase 40 V2 Resume Render Context Hardening Started

Status:

- Render planning now includes the episode voiceover asset id in each scene render job when voiceover exists.
- Render execution now builds renderer context from the artifact registry and validates declared `input_asset_ids` before invoking a renderer.
- Missing input artifact ids fail the render job clearly with `error: missing_input_artifacts`.
- Planned render jobs do not execute when required input artifacts are absent from the registry or filesystem.
- Resumed render execution can now use the artifact registry restored by `load_state_from_plans()`.
- Tests now verify rehydrated render execution and clean failure for missing input artifacts.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 19 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 21 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 41: V2 Resume Render CLI Scenario
```

Phase 41 should add a user-facing resume scenario for rendering: run through planning, stop before render execution, then resume render safely with `--execute-next-stage` or guarded multi-step execution.

### 2026-06-18: Phase 41 V2 Resume Render CLI Scenario Started

Status:

- Added `obify v2 run --stop-after STAGE` so users can intentionally create persisted checkpoints.
- `--stop-after template` gives a clean checkpoint before render planning/execution.
- Added `obify v2 resume --execute-render` so resumed render stages actually execute jobs instead of only planning them.
- Added `--require-rendered-assembly` to resume for future assembly-stage recovery scenarios.
- Resume still requires an explicit execution mode: status-only remains the default.
- Added a CLI scenario test that stops after template, resumes the render stage with `--execute-next-stage --execute-render`, and verifies the render plan/output.
- Updated the command reference with the render checkpoint/resume workflow.
- Updated generated channel `command.md` with render recovery commands.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 20 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 22 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 42: V2 Resume Assembly CLI Scenario
```

Phase 42 should add the next recovery scenario: resume from a rendered segment checkpoint into assembly, with `--require-rendered-assembly` ensuring only rendered jobs are assembled.

### 2026-06-18: Phase 42 V2 Resume Assembly CLI Scenario Started

Status:

- Added a CLI scenario test for checkpointing after rendered segments with `obify v2 run --execute-render --stop-after render`.
- Verified resume into assembly with `obify v2 resume --execute-next-stage --require-rendered-assembly`.
- Verified assembly plans include only rendered segment paths when `--require-rendered-assembly` is used.
- Updated the command reference with the rendered-checkpoint-to-assembly recovery workflow.
- Updated generated channel `command.md` with assembly recovery commands.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 21 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 23 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 43: V2 Resume Review CLI Scenario
```

Phase 43 should add the final recovery scenario for this resume stack: checkpoint after assembly, then resume review and publishability checks from persisted assembly/render/template state.

### 2026-06-18: Phase 43 V2 Resume Review CLI Scenario Started

Status:

- Added a CLI scenario test for checkpointing after assembly with `obify v2 run --execute-render --require-rendered-assembly --stop-after assembly`.
- Verified resume into review with `obify v2 resume --execute-next-stage`.
- Verified the review report is written after resume and passes for a complete rendered/assembled placeholder pipeline.
- Updated the command reference with the assembly-checkpoint-to-review recovery workflow.
- Updated generated channel `command.md` with review recovery commands.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 22 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 24 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 44: V2 Resume Workflow Polish
```

Phase 44 should polish the resume UX now that render, assembly, and review recovery scenarios exist: improve inspect/resume summaries, make stop reasons easier to read, and ensure the operator sees the next recommended command.

### 2026-06-18: Phase 44 V2 Resume Workflow Polish Started

Status:

- `obify v2 inspect` now reports the resumable next stage when persisted plans are loadable.
- `obify v2 inspect` now prints a recommended next command.
- `obify v2 resume` now prints a recommended next command after status-only, one-stage, or multi-step runs.
- Recommended commands are stage-aware:
  - render recommends `--execute-next-stage --execute-render`
  - assembly recommends `--execute-next-stage --require-rendered-assembly`
  - complete pipelines recommend `obify v2 inspect`
  - other stages recommend `--execute-next-stage`
- Guarded multi-step resume now includes a human-readable stop detail alongside the machine stop reason.
- Tests now verify complete, render, assembly, and multi-step recommendation output.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 22 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 24 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 45: V2 Resume Documentation Polish
```

Phase 45 should refresh the docs and generated command guide to mention recommended-command output and the refined operator loop.

### 2026-06-18: Phase 45 V2 Resume Documentation Polish Started

Status:

- Updated the README v2 quick workflow to explain that `inspect` and `resume` print the next resumable stage and a recommended command.
- Updated the command reference with the refined recovery loop:
  - inspect persisted state
  - read the `recommended command`
  - use status-only resume when validating typed state
  - execute one recommended stage for safest recovery
  - use guarded multi-step resume only with a known `--max-steps`
- Updated the After Effects operator guide so AE/hybrid users know when to include `--execute-render` or `--require-rendered-assembly`.
- Updated generated channel `command.md` guidance so new channel scaffolds teach the recommended-command handoff.
- Added a scaffold test assertion for the new generated command guide copy.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 22 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 24 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 46: V2 Resume Operator Examples
```

Phase 46 should add small, concrete operator examples around common resume checkpoints so the docs and tests demonstrate the exact output users should expect from `inspect` and `resume`.

### 2026-06-18: Phase 46 V2 Resume Operator Examples Started

Status:

- Added command-reference examples for the three common resume checkpoints:
  - template checkpoint before render
  - rendered checkpoint before assembly
  - assembly checkpoint before review
- Each example shows the operator command, the important output lines, and the reason for the recommended resume flag.
- Added an After Effects guide note pointing template operators to the concrete checkpoint examples.
- Added CLI tests proving the status-only/inspect output for render and assembly checkpoints:
  - `inspect` after `--stop-after template` recommends `--execute-next-stage --execute-render`
  - status-only `resume` after `--stop-after template` recommends `--execute-next-stage --execute-render`
  - status-only `resume` after `--stop-after render` recommends `--execute-next-stage --require-rendered-assembly`

Validation:

```text
tests/unit/test_cli.py -k "v2_": 25 passed
tests/unit/test_v2_structure.py: 55 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 202 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 27 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 47: V2 Resume Readiness Cleanup
```

Phase 47 should review the v2 resume surface for unnecessary duplication, stale wording, and small naming inconsistencies before adding more behavior.

### 2026-06-18: Phase 47 V2 Resume Readiness Cleanup Started

Status:

- Moved the stage-specific resume option rule into the pipeline resume module:
  - `render` requires `--execute-render`
  - `assembly` requires `--require-rendered-assembly`
  - other stages need no extra option beyond `--execute-next-stage`
- Updated the v2 CLI recommendation builder to use the shared resume option helper instead of embedding render/assembly string branches.
- Exported the helper through `obify.pipeline` for future operator surfaces.
- Cleaned stale resume contract wording from "future runner" to the current v2 resume behavior.
- Added direct structure tests for the stage-specific resume option helper.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 25 passed
tests/unit/test_v2_structure.py: 56 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 203 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 27 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 48: V2 Resume Diagnostics
```

Phase 48 should improve user-facing diagnostics for incomplete or blocked resume states, especially when persisted plans are missing or the next stage cannot safely execute.

### 2026-06-18: Phase 48 V2 Resume Diagnostics Started

Status:

- Added resume diagnostics to `obify v2 inspect` when persisted plans cannot be rehydrated.
- Added resume diagnostics to `obify v2 resume` when persisted plans are malformed or cannot be loaded.
- Added checkpoint/plan mismatch diagnostics when the latest persisted checkpoint is ahead of the typed state that can be rebuilt from `cache/plans`.
- Added missing-plan diagnostics for expected plan artifacts based on completed persisted stages.
- Added guarded next-stage execution failure diagnostics so resume failures point users toward inspect/retry steps instead of raw errors.
- Added CLI tests for malformed plan guidance and deleted-plan checkpoint mismatch behavior.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 27 passed
tests/unit/test_v2_structure.py: 56 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 203 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 29 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 49: V2 Resume Diagnostics Documentation
```

Phase 49 should document the new diagnostic messages and explain what users should do when Obify reports missing or malformed persisted plan artifacts.

### 2026-06-18: Phase 49 V2 Resume Diagnostics Documentation Started

Status:

- Added a command-reference diagnostics section for `resume diagnostic:` output.
- Documented malformed/unloadable plan guidance.
- Documented checkpoint/plan mismatch guidance when the latest checkpoint is ahead of loadable typed plans.
- Documented next-stage execution failure guidance.
- Added an After Effects operator note explaining that diagnostics usually mean `cache/plans` needs inspection or a stage needs rebuilding.
- Updated generated channel `command.md` guidance so new channels explain what to do when `resume diagnostic:` appears.
- Added scaffold test coverage for the generated diagnostic guidance.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 27 passed
tests/unit/test_v2_structure.py: 56 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 203 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 29 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 50: V2 Resume Stabilization Review
```

Phase 50 should review the v2 resume stack end-to-end, identify whether it is complete enough to stop adding resume work, and list any remaining cleanup before moving to another architecture area.

### 2026-06-18: Phase 50 V2 Resume Stabilization Review Started

Status:

- Reviewed the v2 resume stack end-to-end:
  - persisted pipeline snapshots
  - typed plan rehydration
  - artifact registry rehydration
  - status-only resume
  - one-stage resume
  - guarded multi-step resume
  - render checkpoint recovery
  - assembly checkpoint recovery
  - review checkpoint recovery
  - stage-aware recommended commands
  - operator diagnostics
  - command reference, AE guide, and scaffolded command guide coverage
- Decision: the v2 resume stack is stable enough to stop adding resume behavior for now.
- Decision: future resume work should be limited to fixes found during real production use, not speculative features.
- Remaining resume risks are known and acceptable for this stage:
  - no schema migration/version negotiation for old plan artifacts yet
  - no graphical repair UI yet
  - diagnostics are textual and operator-driven
  - real After Effects execution will still need additional renderer-specific failure handling when the AE runner is hardened
- Recommended next architecture focus: template/render production readiness, especially making scene-level template assignments, FFmpeg fallback, and future After Effects execution behave through one clean render contract.

Validation:

```text
Review-only phase. No code behavior changed.
Latest Phase 49 validation baseline remains:
tests/unit/test_cli.py -k "v2_": 27 passed
tests/unit/test_v2_structure.py: 56 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 203 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 29 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 51: V2 Template Render Contract Review
```

Phase 51 should review how template assignments become render jobs across FFmpeg, static templates, and future After Effects adapters, then identify the smallest cleanup needed before real AE execution work continues.

### 2026-06-18: Phase 51 V2 Template Render Contract Review Started

Status:

- Reviewed the current template-to-render path:
  - `TemplateStage` routes scenes to renderer-neutral template assignments.
  - `RenderStage` converts assignments into renderer-neutral render jobs.
  - unavailable template renderers can either block or fallback according to production mode.
  - render execution uses the `V2Renderer` protocol and artifact registry.
  - assembly consumes rendered segment paths without knowing the renderer family.
- Decision: the render contract direction is sound and should remain renderer-neutral.
- Identified one small gap: render jobs did not carry enough slot-fill metadata for future After Effects or Remotion runners to execute from the job alone.
- Added renderer-neutral template handoff metadata to render jobs:
  - `template_renderer`
  - `template_scope`
  - `template_slots`
- `template_slots` includes slot id, kind, value, asset id, and confidence for each slot fill.
- Added tests proving blocked AE jobs and normal FFmpeg fallback jobs preserve the template slot handoff metadata.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 27 passed
tests/unit/test_v2_structure.py: 56 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 203 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 29 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 52: V2 After Effects Render Adapter Contract
```

Phase 52 should add the smallest v2 After Effects renderer adapter shell that can consume render job template metadata, block clearly when AE execution is unavailable, and preserve FFmpeg fallback behavior.

### 2026-06-18: Phase 52 V2 After Effects Render Adapter Contract Started

Status:

- Added `AfterEffectsV2Renderer` as the v2 renderer shell for After Effects jobs.
- The v2 AE renderer consumes the renderer-neutral render job contract:
  - job id
  - scene id
  - duration
  - output path
  - template assignment id
  - template id
  - template renderer/scope
  - template slot fills
  - input asset ids
- The shell writes a handoff JSON file beside the expected output path.
- The shell returns a clear failed result while real AE v2 execution is unavailable.
- `RenderStage` now preserves renderer result messages in job metadata so failed AE shell jobs explain why they failed.
- Exported `AfterEffectsV2Renderer` from the After Effects renderer package.
- Added direct renderer contract tests and RenderStage integration tests proving AE shell failures are clear and handoff metadata is preserved.
- FFmpeg fallback behavior remains unchanged because v2 production policies still only use the AE renderer when it is explicitly registered.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 27 passed
tests/unit/test_v2_structure.py: 58 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 205 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 29 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 53: V2 AE Renderer Policy Wiring
```

Phase 53 should decide how and when the v2 production pipeline registers the AE renderer shell, so `after_effects` mode can either block before execution or produce a clear AE handoff failure without breaking `ffmpeg` and `hybrid` defaults.

### 2026-06-18: Phase 53 V2 AE Renderer Policy Wiring Started

Status:

- Added explicit AE shell registration to `ProductionPipelineOptions` with `use_after_effects_renderer_shell`.
- The v2 pipeline now registers `AfterEffectsV2Renderer` only when explicitly requested.
- Default behavior remains conservative:
  - `ffmpeg` mode still uses FFmpeg and falls back safely.
  - `hybrid` mode still keeps FFmpeg fallback available.
  - `after_effects` mode still blocks clearly if no AE renderer is registered.
- Added `--use-ae-renderer-shell` to `obify v2 run`.
- Added `--use-ae-renderer-shell` to `obify v2 resume`.
- Added tests proving the AE shell is not registered by default and is registered when requested.
- Added tests proving `after_effects` mode with the AE shell writes a handoff JSON and records a clear failed render job while execution remains unavailable.
- Added a CLI smoke test for `obify v2 run --production-mode after_effects --execute-render --use-ae-renderer-shell`.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 28 passed
tests/unit/test_v2_structure.py: 60 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 207 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 30 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 54: V2 AE Handoff Documentation
```

Phase 54 should document the AE renderer shell flag, explain that it writes a handoff JSON rather than performing real AE execution, and clarify the difference between blocked AE jobs and explicit AE shell handoff failures.

### 2026-06-19: Phase 54 V2 AE Handoff Documentation Started

Status:

- Documented `--use-ae-renderer-shell` in the v2 command reference.
- Explained that the AE renderer shell writes a `*.handoff.json` file and does not perform real After Effects rendering yet.
- Clarified blocked AE jobs versus explicit AE shell handoff failures:
  - blocked means no AE renderer was registered
  - failed shell handoff means the AE shell was registered, wrote the handoff, and stopped because real v2 AE execution is not implemented yet
- Added the AE shell workflow to the After Effects operator guide.
- Updated generated channel `command.md` guidance with the AE shell command and warning.
- Added scaffold test coverage for the generated AE shell guidance.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 28 passed
tests/unit/test_v2_structure.py: 60 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 207 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 30 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 55: V2 AE Handoff Inspection CLI
```

Phase 55 should add a small inspection command or inspect output enhancement that surfaces AE handoff JSON files so operators can see what would be sent to a future After Effects runner.

### 2026-06-19: Phase 55 V2 AE Handoff Inspection CLI Started

Status:

- Enhanced `obify v2 inspect` to surface AE handoff JSON files from `cache/renders`.
- Inspect now prints an `ae handoffs` section when `*.handoff.json` files exist.
- Each handoff summary includes:
  - relative handoff path
  - render job id
  - scene id
  - template id
  - handoff status
  - template slot count
- Unreadable handoff files are reported without crashing inspect.
- Added CLI test coverage proving `obify v2 inspect` reports handoffs created by `--use-ae-renderer-shell`.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 28 passed
tests/unit/test_v2_structure.py: 60 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 207 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 30 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 56: V2 AE Handoff Documentation Update
```

Phase 56 should document the new `obify v2 inspect` AE handoff summary and explain how operators use it after running with `--use-ae-renderer-shell`.

### 2026-06-19: Phase 56 V2 AE Handoff Documentation Update Started

Status:

- Updated the command reference to show the `obify v2 inspect` AE handoff summary after a shell run.
- Documented the important `ae handoffs` output fields:
  - handoff path
  - render job id
  - scene id
  - template id
  - handoff status
  - template slot count
- Updated the After Effects operator guide to explain how operators verify future AE runner input using `obify v2 inspect`.
- Updated generated channel `command.md` guidance to tell users to run `obify v2 inspect` after `--use-ae-renderer-shell`.
- Added scaffold test coverage for the generated AE handoff inspection guidance.

Validation:

```text
tests/unit/test_cli.py -k "v2_": 28 passed
tests/unit/test_v2_structure.py: 60 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 207 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 30 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 57: V2 Production Path Stabilization Review
```

Phase 57 should review whether the v2 template/render/resume/AE-handoff foundation is now stable enough to stop adding scaffolding and shift toward making one complete day-to-day v2 production path excellent.

### 2026-06-19: Phase 57 V2 Production Path Stabilization Review Started

Status:

- Reviewed the v2 foundation after the template/render/resume/AE handoff phases.
- Decision: the v2 scaffolding layer is now broad enough for the next product milestone.
- Stop adding more generic scaffolding for now unless it directly unlocks the day-to-day production path.
- Keep the old Obify implementation until the v2 path can reliably produce a normal creator episode end-to-end.
- Treat legacy cleanup as a later migration milestone, not the next immediate phase.

What v2 now has:

- A clean domain/pipeline/agent/generation/template/renderer/storage/quality package direction.
- A production pipeline spine with resumable stages.
- Scene-level template assignments and render-job metadata.
- FFmpeg-first rendering support as the default safe path.
- Explicit After Effects shell support for handoff inspection without pretending real v2 AE execution exists yet.
- CLI inspection that surfaces stage state, recommended resume commands, render jobs, and AE handoff files.
- Documentation for v2 commands, resume behavior, and AE operator flow.

Current product risks:

- The v2 path is still more of a production spine than a finished creator workflow.
- The day-to-day command story is not yet simple enough for a creator who wants idea-to-final-video.
- The v2 FFmpeg renderer path still needs to be validated as the primary complete render/assembly route, not only as metadata and planning.
- Real After Effects execution is still future work; the current shell creates inspectable handoff files only.
- The old `produce`/build-era flow and the new v2 flow still need a clear bridge before legacy cleanup is safe.

Architecture decision:

- Make FFmpeg-first v2 production excellent before deep AE execution work.
- Keep After Effects as an adapter layer, not the core pipeline.
- Let scene-level templates be the normal creative model.
- Use expansion/chunking only as a renderer/template capability for long sections, not as the main creative planning model.
- Cleanup old code only after v2 can handle a representative episode with scaffold, script, voice/timing, visuals, templates, render, assembly, review, and inspect/resume.

Validation:

```text
Review-only phase. No code behavior changed.
Latest baseline remains:
tests/unit/test_cli.py -k "v2_": 28 passed
tests/unit/test_v2_structure.py: 60 passed
tests/unit/test_v2_structure.py tests/unit/test_planning.py tests/unit/test_templates.py: 207 passed
tests/unit/test_cli.py -k "create_channel_uses_content_root or create_video_creates_expected_episode_skeleton or v2_": 30 passed
tests/unit/test_mcp_tools.py -k "create_channel or create_channel_episode": 2 passed
```

Next phase:

```text
Phase 58: V2 Day-To-Day Production Path
```

Phase 58 should make one simple FFmpeg-first v2 production path feel complete for a normal creator: create/scaffold an episode, run the v2 pipeline, inspect progress, render/assemble a usable output artifact, review the result, and document the simplest command flow. This phase should avoid new abstraction unless it directly improves that creator workflow.

### 2026-06-19: Phase 58 V2 Day-To-Day Production Path Started

Status:

- Added a creator-facing v2 final assembly package at `dist/final.obify.json`.
- The v2 assembly stage now writes the final assembly package whenever assembly runs.
- The package records:
  - package kind/version
  - planned final output path
  - current final output status
  - audio path
  - rendered-only assembly policy
  - segment job ids, scene ids, renderers, statuses, paths, and durations
- Registered the assembly package as a v2 assembly artifact.
- Added assembly package metadata to the persisted `assembly-plan.json`.
- Updated `obify v2 run` output to show:
  - assembly path
  - segment count
  - assembly manifest path
  - final output status
- Updated `obify v2 inspect` to show an assembly summary alongside scene, template, render, and review summaries.
- Updated the command reference with the current FFmpeg-first v2 creator path:

  ```powershell
  obify v2 run content/channels/the-footnoted/videos/episode-01 `
    --production-mode ffmpeg `
    --execute-render `
    --require-rendered-assembly
  ```

- Updated generated channel `command.md` guidance with the same FFmpeg-first v2 path.
- Kept the limitation explicit: v2 writes real FFmpeg segment MP4s and a final assembly package; final MP4 stitching remains a later renderer/assembly milestone.

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
tests/unit/test_v2_structure.py: 60 passed
```

Next phase:

```text
Phase 59: V2 Real FFmpeg Segment Rendering Spike
```

Phase 59 should decide and implement the smallest honest path from v2 render jobs to actual FFmpeg-produced video segments, using placeholder media only when real generated assets are unavailable. The goal is to replace the current `.txt` FFmpeg v2 render artifacts with real segment media without disrupting the old production renderer.

### 2026-06-19: Phase 59 V2 Real FFmpeg Segment Rendering Spike Started

Status:

- Changed v2 FFmpeg render job output paths from `.ffmpeg.txt` to `.ffmpeg.mp4`.
- Replaced the v2 FFmpeg marker-file writer with a real FFmpeg segment render.
- The first real v2 FFmpeg segment renderer intentionally uses FFmpeg built-in sources:
  - solid-color video derived from scene/job id
  - silent stereo audio
  - scene duration from the v2 render job
  - H.264 video and AAC audio in MP4
- Kept the old production `FFmpegRenderer` untouched.
- Kept After Effects v2 handoff behavior unchanged.
- Updated assembly and CLI expectations to use rendered `.mp4` segment paths.
- Updated docs and generated channel `command.md` guidance:
  - v2 now writes real FFmpeg segment MP4s
  - `dist/final.obify.json` remains the final assembly package
  - final MP4 stitching remains a later renderer/assembly milestone
- Kept pipeline-core tests deterministic by using `FakeV2Renderer` where the test is about stage behavior rather than FFmpeg execution.
- Added a CLI assertion that the rendered segment MP4 exists and is non-empty.

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
tests/unit/test_v2_structure.py: 60 passed
```

Next phase:

```text
Phase 60: V2 Final MP4 Assembly
```

Phase 60 should stitch rendered v2 segment MP4s into `dist/final.mp4` when assembly runs with rendered segments. It should keep `dist/final.obify.json` as the inspectable package manifest and update final output status from `planned` to `assembled` only when the final MP4 exists.

### 2026-06-19: Phase 60 V2 Final MP4 Assembly Started

Status:

- Updated `AssemblyStage` to attempt final MP4 stitching from rendered `.mp4` segment jobs.
- Assembly now writes `dist/final.mp4` when valid rendered segment MP4s are available.
- `dist/final.obify.json` remains the inspectable final assembly package.
- The final assembly package now records:
  - `final_output_status: assembled` when `dist/final.mp4` exists
  - `final_output_status: planned` plus `final_output_error` when stitching cannot safely complete
- Registered `dist/final.mp4` as an assembly artifact only after the file exists.
- Kept fake-render and invalid-segment paths safe: assembly records the planned/error state instead of pretending a final video exists.
- Updated docs and generated channel guidance so the day-to-day v2 path now says assembly writes `dist/final.mp4` when rendered MP4 segments are valid.
- Added CLI assertions that the final MP4 exists and is non-empty.

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
tests/unit/test_v2_structure.py: 60 passed
```

Next phase:

```text
Phase 61: V2 Asset-Driven FFmpeg Segments
```

Phase 61 should move the v2 FFmpeg segment renderer from solid-color placeholder video toward asset-driven segments. It should use resolved image/video assets when available, keep the solid-color fallback for missing placeholder assets, and preserve the simple FFmpeg-first creator path.

### 2026-06-19: Phase 61 V2 Asset-Driven FFmpeg Segments Started

Status:

- Updated `FFmpegV2Renderer` to inspect render job input asset ids through `RendererContext.artifacts`.
- Added source selection for resolved visual assets:
  - images: `.png`, `.jpg`, `.jpeg`, `.webp`
  - videos: `.mp4`, `.mov`, `.mkv`, `.webm`
- Image assets now render as timed MP4 segments using:
  - looped still input
  - scale/pad to 1280x720
  - silent stereo audio
  - scene/job duration from the render job
- Video assets now render as timed MP4 segments using:
  - looped video input
  - scale/pad to 1280x720
  - silent stereo audio for consistent segment audio streams
  - scene/job duration from the render job
- Kept the solid-color FFmpeg fallback when no usable image/video source exists.
- Updated renderer messages so inspectable render metadata can tell whether a segment came from a source asset or fallback color.
- Added focused renderer tests for:
  - fallback color rendering
  - image-asset rendering command selection
- Preserved the FFmpeg-first creator path: placeholder assets still produce valid segment MP4s and `dist/final.mp4`.

Validation:

```text
tests/unit/test_v2_structure.py: 61 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
```

Next phase:

```text
Phase 62: V2 Real Image Asset Smoke
```

Phase 62 should add a small deterministic image-producing provider or fixture path so the normal v2 pipeline can prove asset-driven FFmpeg rendering with an actual image file, not only a monkeypatched renderer command. This should stay local and cheap, without requiring paid image generation.

### 2026-06-19: Phase 62 V2 Real Image Asset Smoke Started

Status:

- Updated the default v2 placeholder asset provider so image requests now produce real PNG files instead of `.placeholder.txt` files.
- The generated image path is now `cache/assets/image/<asset-id>.png`.
- The deterministic PNG is local, cheap, and dependency-free:
  - 1280x720
  - stable color palette derived from asset id
  - simple bordered visual pattern
  - no paid generation provider required
- Image assets are still marked with `metadata.placeholder: true`, so review remains honest about publish readiness.
- The normal v2 FFmpeg-first path now proves the full local media path:
  - visual stage requests an image
  - asset stage writes a PNG
  - render stage passes the image artifact to `FFmpegV2Renderer`
  - renderer creates a segment from `visual-001.png`
  - assembly writes `dist/final.mp4`
- Added CLI smoke coverage proving render metadata says the segment was rendered from `visual-001.png`.
- Optimized PNG generation so focused tests stay fast enough for day-to-day iteration.

Validation:

```text
tests/unit/test_v2_structure.py: 61 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
```

Next phase:

```text
Phase 63: V2 Visual Asset Provider Boundary
```

Phase 63 should introduce a cleaner provider boundary for v2 image assets so the deterministic local PNG provider, future AI image generation, and imported user media can plug into the same asset stage without changing renderers or templates.

### 2026-06-19: Phase 63 V2 Visual Asset Provider Boundary Started

Status:

- Added a dedicated `ImageAssetProvider` protocol for v2 image assets.
- Added `DeterministicImageProvider` as the default local, dependency-free PNG provider.
- Updated `PlaceholderAssetProvider` to compose an image provider instead of owning image generation directly.
- Moved provider output suffix decisions behind the `AssetProvider.output_suffix(...)` boundary.
- Removed hardcoded image suffix selection from `AssetStage`.
- Added inspectable asset plan metadata for the selected image provider via `image_asset_provider`.
- Exported the new image provider types from `obify.pipeline.stages`.
- Added test coverage proving an alternate image provider can:
  - choose a different output suffix
  - write a different image file
  - return different dimensions
  - flow through the same asset stage and artifact registry
- Preserved the default FFmpeg-first path with `DeterministicImageProvider`.

Validation:

```text
tests/unit/test_v2_structure.py: 62 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
```

Next phase:

```text
Phase 64: V2 Imported Image Asset Provider
```

Phase 64 should add a first-class imported image provider for user-supplied media. It should resolve or copy a local image path from request metadata, preserve provenance in asset metadata, and fall back to the deterministic provider only when no valid imported source is available.

### 2026-06-19: Phase 64 V2 Imported Image Asset Provider Started

Status:

- Added `ImportedImageProvider` for user-supplied local image media.
- Supported metadata keys for imported images:
  - `source_path`
  - `local_path`
  - `image_path`
- Imported image behavior:
  - validates that the source exists
  - accepts `.png`, `.jpg`, `.jpeg`, and `.webp`
  - preserves the source extension in the cached asset output
  - copies the source file into `cache/assets/image/`
  - marks the resulting asset as non-placeholder
  - records provenance through `source_path`
- Fallback behavior:
  - falls back to `DeterministicImageProvider` when no valid source is available
  - records `fallback_provider`
  - records `import_fallback_reason`
- Expanded artifact registry metadata so imported image provenance is visible from both `AssetRef` and registered `ArtifactRef`.
- Exported `ImportedImageProvider` from `obify.pipeline.stages`.
- Added tests for:
  - direct provider import/copy behavior
  - fallback behavior for missing source
  - full `AssetStage` provenance preservation
- Preserved the default v2 FFmpeg-first path.

Validation:

```text
tests/unit/test_v2_structure.py: 65 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
```

Next phase:

```text
Phase 65: V2 User Media Request Wiring
```

Phase 65 should expose imported media through normal v2 asset requests. It should define how scene/visual planning can attach a user image path to an `AssetRequest`, then prove the full path from request metadata to imported image segment to final MP4.

### 2026-06-19: Phase 65 V2 User Media Request Wiring Started

Status:

- Added creator-facing visual media source wiring to `SceneStage`.
- Supported `visual_sources` and `media_sources` in pipeline settings.
- Supported list-based visual sources for simple scene-order media assignment.
- Supported mapping-based visual sources keyed by:
  - `scene_id`
  - `segment_id`
  - one-based scene index
  - zero-based scene index
- Supported dictionary entries that can carry `source_path`, `local_path`, or `image_path` plus additional media metadata.
- Preserved user media provenance on `SceneBeat.metadata`.
- Updated `VisualStage` to forward beat metadata into generated visual `AssetRequest.metadata`.
- Proved the request handoff from:
  - pipeline settings
  - to scene beat metadata
  - to visual asset request metadata
  - to imported cached image asset
  - to rendered FFmpeg segment
  - to assembled `dist/final.mp4`
- Kept imported media behind the asset provider boundary, so FFmpeg-only output still works and AI-generated assets can plug into the same path later.

Validation:

```text
tests/unit/test_v2_structure.py: 68 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 30 passed
```

Next phase:

```text
Phase 66: V2 Scaffold Media Inputs
```

Phase 66 should make imported media usable from the creator-facing channel/video scaffold and CLI flow. It should add clear media folders and example config fields so a user can place images/videos in a video project, reference them as `visual_sources`, and run the v2 pipeline without manually constructing Python state.

### 2026-06-19: Phase 66 V2 Scaffold Media Inputs Started

Status:

- Added `inputs/media/` to channel and video scaffolds.
- Added a v2 config block to newly scaffolded episode `obify.yaml` files:
  - `v2.production_mode`
  - `v2.visual_sources`
- Added `inputs.media_dir` to episode config so the intended media folder is discoverable.
- Updated generated channel `command.md` guidance with:
  - where creator-supplied scene media should live
  - a minimal `v2.visual_sources` YAML example
  - the existing FFmpeg-first v2 render command
- Updated `obify v2 run` to read merged channel/episode project config through `load_project_config`.
- Updated v2 settings resolution so CLI flags override config, config can provide defaults, and `story.md` becomes the prompt when no explicit prompt is passed.
- Normalized relative visual source paths such as `inputs/media/scene-01.png` against the episode directory.
- Added an `asset_provider` hook to `ProductionPipelineOptions`.
- Wired v2 CLI runs/resumes to use `ImportedImageProvider` automatically when visual media sources are configured.
- Proved the creator-facing path:
  - place a PNG under `inputs/media/`
  - reference it in episode `obify.yaml`
  - run `obify v2 run --execute-render --require-rendered-assembly`
  - imported image reaches `cache/assets/image/`
  - FFmpeg renders the segment
  - assembly writes `dist/final.mp4`

Validation:

```text
tests/unit/test_project.py: 3 passed
tests/unit/test_v2_structure.py: 68 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 31 passed
```

Next phase:

```text
Phase 67: V2 Imported Video Media Provider
```

Phase 67 should extend the same creator media path beyond still images. It should allow user-supplied local video clips to be selected or copied through v2 asset requests, preserve provenance, and prove that FFmpeg can render an imported video source into a scene segment and final MP4.

### 2026-06-19: Phase 67 V2 Imported Video Media Provider Started

Status:

- Added a `VideoAssetProvider` protocol for v2 video requests.
- Added `PlaceholderVideoProvider` as the dependency-free fallback for video requests.
- Added `ImportedVideoProvider` for user-supplied local video clips.
- Supported imported video source extensions:
  - `.mp4`
  - `.mov`
  - `.mkv`
  - `.webm`
- Expanded imported media source lookup to include `video_path`.
- Updated `PlaceholderAssetProvider` to compose both image and video providers.
- Added provider metadata for `video_asset_provider`.
- Updated `SceneStage` so visual source metadata can produce video beats when:
  - `kind: video`
  - `type: video`
  - `media_type: video`
  - `video_path` is present
  - `source_path` or `local_path` ends with a supported video extension
- Updated v2 CLI media path normalization to support `video_path`.
- Updated v2 CLI imported media provider wiring so configured visual sources use both:
  - `ImportedImageProvider`
  - `ImportedVideoProvider`
- Updated generated channel `command.md` guidance to show both image and video examples under `v2.visual_sources`.
- Proved the imported-video path:
  - config references `inputs/media/brook.mp4`
  - scene planning creates a video beat
  - visual planning creates a video asset request
  - asset stage imports the MP4 into `cache/assets/video/`
  - FFmpeg renders the imported video into a scene segment
  - assembly writes `dist/final.mp4`

Validation:

```text
tests/unit/test_v2_structure.py: 74 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 32 passed
```

Next phase:

```text
Phase 68: V2 Media Source Inspection
```

Phase 68 should add creator-visible inspection for configured media sources. It should let `obify v2 inspect` or a dedicated v2 media command show which configured sources were found, whether they were imported or fell back, their asset ids, cached paths, and which render jobs consumed them.

### 2026-06-19: Phase 68 V2 Media Source Inspection Started

Status:

- Added a media-source summary to `obify v2 inspect`.
- The inspect output now reads `asset-plan.json` and reports visual media assets by kind:
  - image
  - video
- The media summary reports:
  - total visual media asset count
  - imported count
  - placeholder count
  - fallback count
- Each media asset line reports:
  - asset id
  - asset kind
  - status (`imported`, `placeholder`, `fallback:<reason>`, or `generated`)
  - provider
  - cached path
  - original source path when available
  - render job ids that consumed the asset
- Added render-consumer lookup from `render-plan.json` via `input_asset_ids`.
- Added inspect coverage for:
  - imported image source
  - imported video source
  - missing configured source fallback
- This gives creators a direct way to answer: "Did Obify use my file, where did it put it, and which render used it?"

Validation:

```text
tests/unit/test_v2_structure.py: 74 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 33 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 69: V2 Media Source Command
```

Phase 69 should add a dedicated creator-facing command such as `obify v2 media inspect <episode>` that can inspect configured media before a full pipeline run. It should report missing files, unsupported extensions, inferred media kind, and the normalized source path so creators can fix media configuration before rendering.

### 2026-06-19: Phase 69 V2 Media Source Command Started

Status:

- Added a dedicated `obify v2 media inspect <episode>` command.
- The command reads the same normalized v2 project settings as `obify v2 run`.
- It inspects configured `v2.visual_sources` / media source entries before a production run.
- It reports:
  - configured source count
  - issue count
  - source label
  - readiness status
  - inferred media kind
  - normalized source path
  - file existence
  - extension support
- Supported preflight statuses:
  - `ready`
  - `missing_file`
  - `missing_path`
  - `unsupported_extension`
- Inference supports:
  - explicit `kind`, `type`, or `media_type`
  - `image_path`
  - `video_path`
  - supported image/video file extensions
- Added the command to generated channel `command.md` so creators see it before v2 production commands.
- Added coverage for:
  - ready image source
  - ready video source
  - missing configured file
  - unsupported extension
  - no configured media sources

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 35 passed
tests/unit/test_v2_structure.py: 74 passed
py_compile src/obify/cli/v2_commands.py src/obify/services/authoring.py: passed
```

Next phase:

```text
Phase 70: V2 Media Source Docs And Examples
```

Phase 70 should document the day-to-day creator media workflow in the command reference and v2/After Effects docs. It should include example `obify.yaml` snippets for images, videos, missing-file preflight, and the recommended order: scaffold, place media, inspect media, run v2, inspect output.

### 2026-06-19: Phase 70 V2 Media Source Docs And Examples Started

Status:

- Documented the v2 creator media workflow in the command reference.
- Added example episode media layout using `inputs/media/`.
- Added `obify.yaml` examples for:
  - image source
  - video source
  - explicit `kind: video`
- Documented `obify v2 media inspect <episode>` as the preflight step before production.
- Added sample preflight output for:
  - ready image source
  - ready video source
  - missing configured file
  - unsupported extension
- Updated the `obify v2 inspect` description so it mentions media sources used by the run.
- Updated the README v2 quick path to include `obify v2 media inspect`.
- Updated the After Effects operator guide with a v2 creator media source section, because AE templates also depend on clean placeholder media.
- Preserved the recommended order:
  - scaffold
  - place media in `inputs/media/`
  - configure `v2.visual_sources`
  - run `obify v2 media inspect`
  - run v2 production
  - run `obify v2 inspect`

Validation:

```text
docs grep for v2 media source examples: passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 35 passed
```

Next phase:

```text
Phase 71: V2 Media Source Report Artifact
```

Phase 71 should persist the media preflight/inspection result as a small JSON artifact under `cache/plans` or `cache/pipeline` so a later run can show exactly which configured media sources were inspected, which were ready, and which issues existed before production.

### 2026-06-19: Phase 71 V2 Media Source Report Artifact Started

Status:

- Updated `obify v2 media inspect <episode>` to persist a JSON report.
- The report is written to:
  - `cache/plans/media-source-report.json`
- The report includes:
  - artifact kind/version
  - project path
  - source count
  - issue count
  - ready boolean
  - per-source status rows
- The command prints the report path after issue count.
- The report is written even when no media sources are configured, so every preflight has an auditable artifact.
- Updated `obify v2 inspect` to show a concise media preflight summary when the report exists:
  - source count
  - issue count
  - ready state
- Updated tests to validate both terminal output and persisted report shape.
- Updated the command reference to mention the persisted report path.

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 35 passed
tests/unit/test_v2_structure.py: 74 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 72: V2 Media Preflight Gate
```

Phase 72 should let creators choose whether media issues are advisory or blocking. It should add a flag such as `--strict` to `obify v2 media inspect` and a production-run option or config setting that can stop `obify v2 run` when configured media sources are missing or unsupported.

### 2026-06-19: Phase 72 V2 Media Preflight Gate Started

Status:

- Added strict media preflight:
  - `obify v2 media inspect <episode> --strict`
- Strict media preflight now exits nonzero when configured media sources have issues.
- Strict preflight still writes `cache/plans/media-source-report.json` before failing.
- Added production-run media gate:
  - `obify v2 run <episode> --require-media-ready`
- `--require-media-ready` runs the same media inspection/report path before the production pipeline.
- If configured media has issues, v2 run now stops before pipeline plans/assets are generated.
- The blocking run output includes:
  - failure message
  - issue count
  - media report path
- Ready media sources pass through normally and still persist the media source report.
- Updated generated channel `command.md` recommendations to use:
  - `obify v2 media inspect ... --strict`
  - `obify v2 run ... --require-media-ready --execute-render --require-rendered-assembly`
- Updated command reference examples with strict preflight and production gate usage.
- Added coverage for:
  - strict media inspect failure
  - blocking v2 run when media is missing
  - successful v2 run with `--require-media-ready` when media is ready

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 38 passed
tests/unit/test_v2_structure.py: 74 passed
py_compile src/obify/cli/v2_commands.py src/obify/services/authoring.py: passed
```

Next phase:

```text
Phase 73: V2 Media Preflight Config Policy
```

Phase 73 should allow the media readiness policy to live in episode/channel config, not only CLI flags. For example, `v2.media_policy: strict` or `v2.require_media_ready: true` should make `obify v2 run` enforce media readiness by default while still allowing an explicit CLI override later if needed.

### 2026-06-19: Phase 73 V2 Media Preflight Config Policy Started

Status:

- Added v2 config support for:
  - `v2.require_media_ready: true`
  - `v2.media_policy: strict`
- `obify v2 run` now enforces media readiness when either config setting is active.
- The existing CLI flag `--require-media-ready` still enforces media readiness explicitly.
- Added visible advisory defaults to new episode scaffolds:
  - `v2.media_policy: advisory`
  - `v2.require_media_ready: false`
- Updated the command reference with config-based policy examples.
- Added tests proving:
  - `v2.require_media_ready: true` blocks missing media without requiring a CLI flag
  - `v2.media_policy: strict` blocks missing media without requiring a CLI flag
  - ready media still passes with the explicit CLI gate
  - new video scaffolds include the advisory policy defaults

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 40 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py src/obify/core/project.py: passed
```

Next phase:

```text
Phase 74: V2 Media Policy Override
```

Phase 74 should add an explicit CLI override for config policy, such as `--media-policy advisory|strict`, so operators can temporarily relax or enforce media readiness for a single run without editing `obify.yaml`.

### 2026-06-19: Phase 74 V2 Media Policy Override Started

Status:

- Added one-off CLI media policy override for v2 production runs:
  - `obify v2 run <episode> --media-policy strict`
  - `obify v2 run <episode> --media-policy advisory`
- `--media-policy strict` enforces media readiness for that run even if config is advisory.
- `--media-policy advisory` relaxes strict config for that run, allowing missing media to fall back.
- Kept `--require-media-ready` as an explicit strict gate.
- Updated command reference with both override examples.
- Updated generated channel `command.md` guidance with a note about using advisory mode intentionally.
- Added tests proving:
  - strict CLI override blocks missing media when config is advisory
  - advisory CLI override relaxes strict config

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 42 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py src/obify/services/authoring.py: passed
```

Next phase:

```text
Phase 75: V2 Media Policy Status In Inspect
```

Phase 75 should make `obify v2 inspect` and media reports show the effective media policy used by preflight/run, including whether it came from config or CLI override where available.

### 2026-06-19: Phase 75 V2 Media Policy Status In Inspect Started

Status:

- Added effective media policy metadata to `cache/plans/media-source-report.json`.
- The media report now includes:
  - `media_policy`
  - `media_policy_source`
  - `media_required`
- Tracked policy source for:
  - default advisory behavior
  - config policy
  - CLI media policy override
  - CLI `--require-media-ready`
- Updated `obify v2 inspect` to print media preflight policy summary when a media report exists:
  - source count
  - issue count
  - ready state
  - effective policy
  - policy source
- Updated command reference text to describe the media policy report fields.
- Added tests proving report/inspect policy metadata for:
  - default advisory preflight
  - CLI strict gate
  - config strict gate
  - config `require_media_ready`

Validation:

```text
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 42 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 76: V2 Media Preflight Reuse In Run Output
```

Phase 76 should make `obify v2 run` print a concise media preflight summary whenever it performs a media gate, not only on failure, so operators can see policy/source/report path in successful runs too.

### 2026-06-19: Phase 76 V2 Media Preflight Reuse In Run Output Started

Status:

- Reused the persisted media source report summary inside `obify v2 run` whenever a media gate is performed.
- Successful strict runs now print:
  - source count
  - issue count
  - ready state
  - effective media policy
  - policy source
  - media report path
- Failure paths still print the explicit failure reason and media report path after the summary.
- Updated the command reference to describe the strict run preflight summary.
- Added test coverage proving successful `--require-media-ready` runs surface the policy/source/report summary.

Validation:

```text
tests/unit/test_cli.py -k "media_policy or require_media_ready or media_inspect or imports_visual_sources": 10 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 42 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 77: V2 Media Inspect Strict Policy Metadata
```

Phase 77 should make `obify v2 media inspect --strict` write report metadata that matches the command behavior: `media_policy=strict`, `media_policy_source=cli`, and `media_required=true`.

### 2026-06-19: Phase 77 V2 Media Inspect Strict Policy Metadata Started

Status:

- Updated `obify v2 media inspect --strict` to pass strict CLI policy settings into the media report writer.
- Strict media inspection now records:
  - `media_policy: strict`
  - `media_policy_source: cli`
  - `media_required: true`
- Added tests for strict inspect reports when sources have issues and when sources are ready.
- Updated the command reference to document strict inspect report metadata.

Validation:

```text
tests/unit/test_cli.py -k "media_policy or require_media_ready or media_inspect or imports_visual_sources": 11 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 43 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 78: V2 Media Policy Summary In Media Inspect Output
```

Phase 78 should make `obify v2 media inspect` print the effective media policy/source/required status directly in the command output, so users do not need to open the JSON report to understand the active policy.

### 2026-06-19: Phase 78 V2 Media Policy Summary In Media Inspect Output Started

Status:

- Added a direct policy line to `obify v2 media inspect` output:
  - effective media policy
  - policy source
  - whether media is required
- Advisory/default inspect output now shows `policy: advisory source=default required=false`.
- Strict inspect output now shows `policy: strict source=cli required=true`.
- Updated tests for advisory inspect, strict inspect failure, strict inspect success, and empty media config.
- Updated the command reference to document the policy output line.

Validation:

```text
tests/unit/test_cli.py -k "media_policy or require_media_ready or media_inspect or imports_visual_sources": 11 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 43 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 79: V2 Media Inspect Config Policy Output
```

Phase 79 should add targeted coverage for `obify v2 media inspect` when strict policy comes from `obify.yaml`, proving the output and report show `media_policy=strict`, `media_policy_source=config`, and `media_required=true`.

### 2026-06-19: Phase 79 V2 Media Inspect Config Policy Output Started

Status:

- Added targeted media inspect coverage for strict policy coming from `obify.yaml`.
- Covered both config forms:
  - `v2.media_policy: strict`
  - `v2.require_media_ready: true`
- Proved command output shows `policy: strict source=config required=true`.
- Proved saved media reports record:
  - `media_policy: strict`
  - `media_policy_source: config`
  - `media_required: true`
- Updated the command reference to document config-derived strict output/report behavior.

Media preflight foundation status:

- The v2 media preflight lane is now good enough for the foundation.
- Defer richer media intelligence, such as duration probing, aspect ratio checks, crop guidance, thumbnail extraction, or auto-fit scoring, until the scene/template/render contract is hardened.

Validation:

```text
tests/unit/test_cli.py -k "media_policy or require_media_ready or media_inspect or imports_visual_sources": 13 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 45 passed
tests/unit/test_project.py tests/unit/test_v2_structure.py: 77 passed
py_compile src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 80: V2 Scene Template Render Contract Audit
```

Phase 80 should leave media preflight work and audit the full scene-to-template-to-asset-to-render contract. The goal is to identify and then close any gaps where a planned scene, selected template, requested visual, generated/imported asset, render job, or final assembly can drift out of sync.

### 2026-06-19: Phase 80-84 Scene Template Contract Bundle Started

Scope:

- Phase 80: audit scene-to-template-to-render drift risks.
- Phase 81: add deterministic scene-template contract report.
- Phase 82: connect contract findings into review/inspect.
- Phase 83: add tests and docs for the contract spine.
- Phase 84: harden required/optional template slot handling.

Status:

- Added `obify.quality.scene_template_contract` as a deterministic contract audit utility.
- The contract report ties each scene to:
  - template assignment
  - template renderer
  - filled slot count
  - slot asset ids
  - visual asset ids
  - render job id/status/inputs
  - assembly inclusion
  - scene-level contract issues
- `ReviewStage` now writes `cache/plans/scene-template-contract.json`.
- Review metadata now records contract path, readiness, and issue count.
- Contract drift becomes review findings under the `template` category.
- `obify v2 inspect` now prints a concise scene-template contract summary:
  - scene count
  - issue count
  - ready state
  - report path
- Added tests proving:
  - a fully executed and assembled v2 pipeline is contract-ready
  - a missing assembly segment is caught as `assembly_missing_scene_segment`
  - CLI inspect displays the scene-template contract summary
- Template assignments now record:
  - required slot ids
  - optional slot ids
  - filled slot ids
  - missing required slot ids
  - missing optional slot ids
- The contract report now flags missing required template slots as errors and missing optional slots as warnings.
- Updated the command reference to document the contract report.

Validation:

```text
tests/unit/test_v2_structure.py -k "scene_template_contract or review_stage or render_stage or assembly_stage or production_pipeline_preset": 14 passed
tests/unit/test_cli.py -k "v2_run_command_execute_render or v2_run_command_planning_mode or v2_": 43 passed
tests/unit/test_v2_structure.py -k "template_stage or scene_template_contract or review_stage or render_stage or assembly_stage or production_pipeline_preset": 19 passed
tests/unit/test_v2_structure.py: 78 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 45 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/pipeline/stages/template_stage.py src/obify/quality/scene_template_contract.py src/obify/pipeline/stages/review_stage.py src/obify/cli/v2_commands.py: passed
```

Next phase:

```text
Phase 85: V2 Creative Director Template Selection Contract
```

Phase 85 should introduce the clean Creative Director contract for scene-level template selection: a simple structured recommendation artifact that can choose template intent per scene while the deterministic router and contract report remain the source of truth.

### 2026-06-19: Phase 85-87 Creative Director Template Selection Bundle Started

Scope:

- Phase 85: introduce the Creative Director recommendation contract.
- Phase 86: let deterministic template routing consume recommendations.
- Phase 87: prove recommendation behavior with tests and docs.

Status:

- Added `TemplateRecommendation` as the structured Creative Director intent for one scene.
- `TemplateRouter.route_scene` now accepts an optional recommendation.
- A valid `preferred_template_id` can select a specific installed scene-capable template.
- `preferred_tags` boost deterministic candidate scoring when an exact template id is missing or not usable.
- `avoid_template_ids` removes templates from consideration.
- `TemplateStage` can now accept an optional `AgentRegistry` and call the `creative_director` agent once per scene.
- Template assignment metadata now records Creative Director recommendation details for traceability.
- Deterministic routing and the scene-template contract remain the source of truth; the agent only provides intent.
- Added tests proving:
  - exact Creative Director template preference is honored
  - tag preference can guide selection when template id is missing
  - avoided templates are excluded from candidates
- Updated the command reference to document Creative Director influence and deterministic safety.

Validation:

```text
tests/unit/test_v2_structure.py -k "template_stage or TemplateRouter or creative_director": 7 passed
tests/unit/test_v2_structure.py: 81 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 45 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/domain/creative.py src/obify/domain/__init__.py src/obify/templates/abstraction.py src/obify/pipeline/stages/template_stage.py src/obify/cli/v2_commands.py tests/unit/test_v2_structure.py: passed
```

Next phase:

```text
Phase 88-90: V2 Creative Director Pipeline Wiring Bundle
```

Phase 88-90 should wire Creative Director recommendations into the standard production pipeline options and CLI-facing flow, so production runs can use registered Creative Director agents without manually constructing `TemplateStage`.

### 2026-06-19: Phase 88-90 Creative Director Pipeline Wiring Bundle Started

Scope:

- Phase 88: pass optional agent registries through production pipeline options.
- Phase 89: expose a deterministic config-backed Creative Director for CLI runs.
- Phase 90: add tests/docs proving configured recommendations work end to end.

Status:

- `ProductionPipelineOptions` now accepts an optional `AgentRegistry`.
- Standard production stages now pass that registry into:
  - `VisualStage`
  - `SoundStage`
  - `TemplateStage`
- Added `ConfiguredCreativeDirectorAgent`, a deterministic agent backed by project config.
- `obify v2 run` and `obify v2 resume` now build an agent registry when template recommendations are configured.
- Supported config forms:
  - `v2.template_recommendations`
  - `v2.creative_director.template_recommendations`
- Configured recommendations support:
  - `template_id`
  - `preferred_template_id`
  - `tags`
  - `preferred_tags`
  - `avoid_template_ids`
  - `reason`
  - `confidence`
- Added tests proving:
  - production pipeline options pass agents into `TemplateStage`
  - CLI `obify v2 run --stop-after template` uses configured recommendations
- Updated the command reference with the deterministic config format.

Validation:

```text
tests/unit/test_v2_structure.py -k "production_pipeline_options_pass_agents or template_stage_uses_creative or template_stage_ignores_creative": 4 passed
tests/unit/test_cli.py -k "configured_creative_director_template_recommendation or v2_run_command_accepts_production_mode": 2 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 46 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/agents/configured.py src/obify/agents/__init__.py src/obify/pipeline/presets.py src/obify/cli/v2_commands.py tests/unit/test_v2_structure.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 91-93: V2 Creative Director Inspectability Bundle
```

Phase 91-93 should make Creative Director recommendations easier to inspect after a run: summarize recommendation usage in `obify v2 inspect`, include counts in template-plan metadata, and add docs/tests around operator visibility.

### 2026-06-19: Phase 91-93 Creative Director Inspectability Bundle Started

Scope:

- Phase 91: add Creative Director usage counts to template-plan metadata.
- Phase 92: expose usage counts in `obify v2 inspect`.
- Phase 93: add tests/docs for operator visibility.

Status:

- Template plans now record:
  - `creative_director_used_count`
  - `creative_director_recommended_count`
  - `creative_director_avoided_template_count`
- `obify v2 inspect` now prints a compact Creative Director template summary when recommendations were used.
- Updated tests proving metadata counts and inspect output for configured recommendations.
- Updated the command reference with the inspect summary example.

Validation:

```text
tests/unit/test_v2_structure.py -k "production_pipeline_options_pass_agents or template_stage_uses_creative or template_stage_ignores_creative": 4 passed
tests/unit/test_cli.py -k "configured_creative_director_template_recommendation": 1 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 46 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/pipeline/stages/template_stage.py src/obify/cli/v2_commands.py tests/unit/test_v2_structure.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 94-96: V2 Template Preview Creative Director Bundle
```

Phase 94-96 should make `obify v2 templates preview` use the same configured Creative Director recommendations as `obify v2 run`, then show recommendation metadata in preview output without writing production artifacts.

### 2026-06-19: Phase 94-96 Template Preview Creative Director Bundle Started

Scope:

- Phase 94: make `obify v2 templates preview` use configured Creative Director recommendations.
- Phase 95: show recommendation metadata in preview output.
- Phase 96: prove preview remains non-mutating.

Status:

- `obify v2 templates preview` now builds the same config-backed Creative Director agent registry as `obify v2 run`.
- Preview template routing now honors configured recommendations without executing the production pipeline.
- Preview output now includes per-scene Creative Director details when recommendations are used:
  - preferred template id
  - preferred tags
  - avoided template ids
- Added tests proving:
  - preview uses configured recommendations
  - preview prints Creative Director metadata
  - preview does not write template plans or render artifacts
- Updated the command reference to document recommendation-aware preview behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 3 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 47 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 97-99: V2 Template Preview Slot Visibility Bundle
```

Phase 97-99 should enrich `obify v2 templates preview` with slot readiness visibility: required/optional/filled/missing slot counts per scene, so creators can spot template-content gaps before running production.

### 2026-06-19: Phase 97-99 Template Preview Slot Visibility Bundle Started

Scope:

- Phase 97: show template slot readiness in preview output.
- Phase 98: include missing required/optional slot ids when present.
- Phase 99: add tests/docs for slot visibility before production.

Status:

- `obify v2 templates preview` now prints a slot readiness line per assignment:
  - required slot count
  - optional slot count
  - filled slot count
  - missing required slot count
  - missing optional slot count
- Preview now prints explicit missing required and optional slot ids when present.
- Added tests proving:
  - preview shows slot readiness for normal assignments
  - preview shows missing optional slots
  - preview shows missing required slots
  - preview remains non-mutating
- Updated the command reference to document slot readiness visibility.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 4 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 48 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 100-102: V2 Template Preview Asset-Aware Slot Fill Bundle
```

Phase 100-102 should make `obify v2 templates preview` optionally include visual/voiceover placeholder planning before template routing, so preview can show realistic slot fill readiness when creator media or generated asset intent exists without executing asset generation.

### 2026-06-19: Phase 100-102 Template Preview Asset-Aware Slot Fill Bundle Started

Scope:

- Phase 100: add optional placeholder asset simulation to template preview.
- Phase 101: use preview-only visual/voiceover refs for slot filling.
- Phase 102: prove preview remains non-mutating.

Status:

- Added `obify v2 templates preview --with-placeholder-assets`.
- Asset-aware preview now:
  - builds script and scenes
  - creates an in-memory estimated timing plan
  - creates visual asset requests
  - converts requests into in-memory preview `AssetRef` objects
  - adds an in-memory preview voiceover reference
  - routes templates after placeholder refs exist
- Preview slot readiness now reflects simulated image/video/audio availability.
- The feature does not write:
  - `cache/plans/template-plan.json`
  - preview image/video files
  - preview voiceover files
  - render artifacts
- Added tests proving required image/audio slots can be filled by preview placeholders without filesystem writes.
- Updated the command reference for `--with-placeholder-assets`.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 5 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 49 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 103-105: V2 Template Preview Creator Media Bundle
```

Phase 103-105 should make asset-aware template preview prefer configured creator media sources when present, so preview can distinguish real imported visual intent from synthetic placeholder visual intent before production.

### 2026-06-19: Phase 103-105 Template Preview Creator Media Bundle Started

Scope:

- Phase 103: classify preview visual refs as creator media or synthetic placeholders.
- Phase 104: expose preview asset source counts in output.
- Phase 105: prove creator media preview remains non-mutating.

Status:

- Asset-aware template preview now detects configured visual source metadata from `visual_sources`.
- Preview `AssetRef` objects now record:
  - `creator_media`
  - `synthetic_placeholder`
  - `source`
  - `source_path`
- Preview now prints a compact asset source summary:
  - visual preview asset count
  - creator media count
  - synthetic placeholder count
- Creator media preview uses the configured source path for slot fill value without copying the file into cache.
- Added tests proving:
  - configured creator media fills image slots during preview
  - creator media is counted separately from synthetic placeholders
  - preview does not write imported/generated image files
- Updated command reference with the creator media preview summary.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 6 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 50 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 106-108: V2 Template Preview Slot Detail Bundle
```

Phase 106-108 should make preview optionally show per-slot fill details, including slot id, kind, source asset id, and whether the value came from creator media, synthetic preview, text, or voiceover.

### 2026-06-19: Phase 106-108 Template Preview Slot Detail Bundle Started

Scope:

- Phase 106: add optional per-slot detail output to template preview.
- Phase 107: classify slot fill sources.
- Phase 108: add tests/docs for detailed preview output.

Status:

- Added `obify v2 templates preview --show-slot-details`.
- Detailed preview now prints one line per filled template slot:
  - slot id
  - slot kind
  - source classification
  - asset id
  - value preview
- Slot fill source classifications include:
  - `creator_media`
  - `synthetic_preview`
  - `text`
  - `voiceover`
  - `asset`
  - `literal`
- Added tests proving:
  - synthetic preview image slots show `source=synthetic_preview`
  - creator media image slots show `source=creator_media`
  - text and voiceover slots are classified clearly
- Updated the command reference for `--show-slot-details`.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 6 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 50 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 109-111: V2 Template Preview Summary Report Bundle
```

Phase 109-111 should add an optional JSON output mode for `obify v2 templates preview`, so UI/desktop/API surfaces can consume the same preview data without scraping terminal text.

### 2026-06-19: Phase 109-111 Template Preview Summary Report Bundle Started

Scope:

- Phase 109: design a structured template preview payload.
- Phase 110: add JSON stdout mode.
- Phase 111: add tests/docs for structured preview consumers.

Status:

- Added `obify v2 templates preview --json`.
- JSON mode prints only structured JSON to stdout.
- The JSON preview payload includes:
  - kind/version
  - project path
  - production mode
  - placeholder asset mode
  - scene and assignment counts
  - preview asset source summary
  - assignments
  - candidates
  - slot readiness
  - slot fill details
  - Creative Director metadata
- JSON preview remains non-mutating and does not write template plans.
- Added tests proving JSON output is parseable and includes creator media slot details.
- Updated the command reference for `--json`.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 7 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 51 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 112-114: V2 Template Preview Recommendations QA Bundle
```

Phase 112-114 should add warnings to preview JSON/text when Creative Director recommendations cannot be honored, such as missing template ids, avoided selected templates, or recommendations that produce empty candidate sets.

### 2026-06-19: Phase 112-114 Template Preview Recommendations QA Bundle Started

Scope:

- Phase 112: detect Creative Director template recommendations that preview could not honor.
- Phase 113: expose recommendation warnings in text and JSON preview output.
- Phase 114: add tests/docs for recommendation QA before production.

Status:

- Added preview-only recommendation QA warnings for:
  - missing or filtered preferred template ids
  - preferred templates that were not selected
  - empty candidate sets after recommendation filters
  - selected templates that still appear in the avoid list
- `obify v2 templates preview` now prints `recommendation warning:` lines under affected scene assignments.
- `obify v2 templates preview --json` now includes:
  - top-level `warning_count`
  - top-level `warnings`
  - per-assignment `warnings`
- Added tests proving missing Creative Director template ids are reported in both human-readable and JSON preview output.
- Updated the command reference to describe recommendation warnings.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 9 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 53 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 115-117: V2 Template Preview Publishability Gate Bundle
```

Phase 115-117 should turn preview findings into a simple publishability/readiness signal for UI and creator workflows, so Obify can say whether a scene-template plan is safe to continue, needs media, or needs template configuration fixes.

### 2026-06-19: Phase 115-117 Template Preview Publishability Gate Bundle Started

Scope:

- Phase 115: compute a deterministic readiness status from preview findings.
- Phase 116: expose readiness in text and JSON preview output.
- Phase 117: add tests/docs for creator-facing preview readiness.

Status:

- Added top-level preview readiness statuses:
  - `ready`
  - `needs_media`
  - `needs_template_config`
  - `blocked`
- Added per-assignment readiness to JSON preview output.
- Readiness is deterministic and based on existing trusted preview facts:
  - missing required template slots
  - Creative Director recommendation warnings
  - missing assignment coverage
- Human preview now prints a compact readiness line with blocker, warning, and action counts.
- JSON preview now includes:
  - top-level `readiness`
  - per-assignment `readiness`
- Added tests proving `ready`, `needs_media`, and `needs_template_config` statuses.
- Updated command reference with the preview readiness signal.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 9 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 53 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 118-120: V2 Template Preview Strict Gate Bundle
```

Phase 118-120 should add an optional strict preview mode that exits non-zero when readiness is not `ready`, giving automation, desktop UI, and CI-style workflows a safe way to block production before render.

### 2026-06-19: Phase 118-120 Template Preview Strict Gate Bundle Started

Scope:

- Phase 118: add an optional strict gate to template preview.
- Phase 119: keep strict JSON output parseable for API/UI consumers.
- Phase 120: add tests/docs for strict preview gating.

Status:

- Added `obify v2 templates preview --strict`.
- Strict preview exits with code `1` when top-level readiness is not `ready`.
- Human-readable strict preview still prints the full preview plus a concise failure line and required actions.
- JSON strict preview prints clean structured JSON only, then exits non-zero when readiness is not `ready`.
- Added tests proving:
  - strict preview fails on `needs_media`
  - strict preview passes on `ready`
  - `--json --strict` remains parseable while failing
- Updated command reference with strict gate behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 12 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 56 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 121-123: V2 Template Preview Fix Suggestions Bundle
```

Phase 121-123 should make readiness actions more specific per scene and slot, so Obify can say exactly which scene/template/slot or recommendation to fix before production.

### 2026-06-19: Phase 121-123 Template Preview Fix Suggestions Bundle Started

Scope:

- Phase 121: add structured fix suggestions to preview readiness.
- Phase 122: print creator-readable fix lines in text preview.
- Phase 123: add tests/docs for scene/template/slot-specific fixes.

Status:

- Added top-level and per-assignment `readiness.fixes`.
- Fix suggestions now identify:
  - missing required slots by scene id, assignment id, template id, and slot id
  - Creative Director recommendation warnings by scene id, assignment id, template id, and warning code
- Human preview now prints compact `fix:` lines when readiness is not ready.
- Kept the existing broad `actions` list stable for simple CLI output and strict gate messages.
- Added tests proving:
  - missing required slots produce specific text fixes
  - JSON readiness includes slot-specific fix payloads
  - Creative Director recommendation warnings produce structured fix payloads
- Updated the command reference with fix suggestion behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 12 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 56 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 124-126: V2 Template Preview Scene Coverage Bundle
```

Phase 124-126 should make preview explicitly report scene coverage by template assignment, so Obify can detect duplicated, missing, or orphaned assignments before render planning.

### 2026-06-19: Phase 124-126 Template Preview Scene Coverage Bundle Started

Scope:

- Phase 124: compute scene coverage for template preview assignments.
- Phase 125: expose coverage in text and JSON preview output.
- Phase 126: add tests/docs for complete and drifted coverage states.

Status:

- Added `scene_coverage` to JSON preview output.
- Human preview now prints a compact scene coverage line:
  - total scenes
  - assigned scenes
  - missing scene assignments
  - duplicated scene assignments
  - orphaned scene assignments
- Coverage detects:
  - scenes with no template assignment
  - scenes with more than one template assignment
  - assignments pointing at unknown scene ids
- Preview readiness now treats incomplete scene coverage as blocked and emits structured fix suggestions.
- Added tests proving:
  - normal preview reports complete scene coverage
  - JSON preview includes full coverage details
  - coverage helper detects missing, duplicated, and orphaned assignments
- Updated command reference with scene coverage behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 13 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 57 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 127-129: V2 Template Preview Slot Coverage By Kind Bundle
```

Phase 127-129 should summarize required and filled slot coverage by slot kind, so creators can quickly see whether problems are image, video, audio, text, or data related.

### 2026-06-19: Phase 127-129 Template Preview Slot Coverage By Kind Bundle Started

Scope:

- Phase 127: record slot kind metadata on template assignments.
- Phase 128: summarize preview slot coverage by kind.
- Phase 129: add tests/docs for kind-level slot coverage.

Status:

- Template assignments now record `slot_kinds` metadata.
- JSON preview now includes `slot_coverage` with:
  - total required, filled required, and missing required slot counts
  - total optional, filled optional, and missing optional slot counts
  - by-kind counts for text, image, video, audio, color, data, and unknown
  - exact missing required/optional slot references per kind
- Human preview now prints:
  - a compact total slot coverage line
  - per-kind required, filled required, missing required, and optional missing counts
- Added tests proving:
  - missing image slots are counted as image, not unknown
  - fully asset-filled previews report complete slot coverage
  - template stage preserves slot kind metadata for missing slots
- Updated the command reference with slot coverage behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 13 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 57 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/stages/template_stage.py tests/unit/test_cli.py tests/unit/test_v2_structure.py: passed
```

Next phase:

```text
Phase 130-132: V2 Template Preview Asset Source Coverage Bundle
```

Phase 130-132 should summarize which filled visual/audio slots came from creator media, synthetic preview assets, voiceover, text, or literal values, giving creators a quick source-quality view before production.

### 2026-06-19: Phase 130-132 Template Preview Asset Source Coverage Bundle Started

Scope:

- Phase 130: summarize filled template slot sources.
- Phase 131: expose source-quality coverage in text and JSON preview output.
- Phase 132: add tests/docs for creator media, synthetic preview, voiceover, and text sources.

Status:

- Added `asset_source_coverage` to JSON preview output.
- Human preview now prints a compact asset source coverage line with counts for:
  - creator media
  - synthetic preview assets
  - voiceover
  - text
  - literal values
- JSON source coverage includes:
  - filled slot count
  - counts grouped by source
  - counts grouped by slot kind
  - exact slot refs for each filled source
- Added tests proving:
  - synthetic preview images, voiceover, and text are counted in text preview
  - creator media image slots are counted in JSON preview
  - non-asset text-only previews still report source coverage
- Updated the command reference with asset source coverage behavior.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview": 13 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 57 passed
tests/unit/test_v2_structure.py: 82 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/stages/template_stage.py tests/unit/test_cli.py tests/unit/test_v2_structure.py: passed
```

Next phase:

```text
Phase 133-135: V2 Template Preview Final Template Readiness Bundle
```

Phase 133-135 should consolidate preview coverage, readiness, fixes, and strict gating into a final stable template readiness contract that production run/review can reuse instead of duplicating preview logic.

### 2026-06-19: Phase 133-135 Template Preview Final Template Readiness Bundle Started

Scope:

- Phase 133: extract preview readiness into a reusable quality contract.
- Phase 134: persist the contract during production review.
- Phase 135: expose the contract in preview, inspect, tests, and docs.

Status:

- Added `obify.quality.template_readiness`.
- Added reusable `build_template_readiness_report(state)` with:
  - scene coverage
  - slot coverage
  - asset source coverage
  - recommendation warnings
  - readiness status/actions/fixes
- `obify v2 templates preview --json` now includes nested `template_readiness` while preserving existing flat fields for UI/API compatibility.
- `ReviewStage` now writes `cache/plans/template-readiness.json`.
- `ReviewStage` metadata now records:
  - `template_readiness_path`
  - `template_readiness_status`
  - `template_readiness_action_count`
- `obify v2 inspect` now prints a compact `template readiness:` summary when the report exists.
- Added tests proving:
  - preview exposes the reusable template readiness contract
  - review writes the readiness artifact
  - inspect reports readiness status
  - the reusable report can be built directly from typed pipeline state
- Updated command reference with the persisted template readiness contract.

Validation:

```text
tests/unit/test_cli.py -k "templates_preview or v2_inspect_reports_persisted_state": 14 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 57 passed
tests/unit/test_v2_structure.py: 83 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/stages/review_stage.py src/obify/quality/template_readiness.py tests/unit/test_cli.py tests/unit/test_v2_structure.py: passed
```

Next phase:

```text
Phase 136-138: V2 Production Template Gate Bundle
```

Phase 136-138 should allow production runs to enforce template readiness before render, so `v2 run` can stop after template planning when required slots, coverage, or recommendation issues make rendering unsafe.

### 2026-06-19: Phase 136-138 Production Template Gate Bundle Started

Scope:

- Phase 136: add a production pipeline stage that persists template readiness before render.
- Phase 137: add an optional production gate that blocks unsafe template plans.
- Phase 138: expose the gate through CLI/config/resume and add tests/docs.

Status:

- Added `TemplateReadinessStage`.
- Standard v2 production now runs:
  - `template`
  - `template_readiness`
  - `render`
- The stage always writes `cache/plans/template-readiness.json`.
- Added `ProductionPipelineOptions.require_template_ready`.
- Added `obify v2 run --require-template-ready`.
- Added `obify v2 resume --require-template-ready`.
- Added config support:

```yaml
v2:
  require_template_ready: true
```

- When enforced, production stops before render if template readiness is not `ready`.
- `load_state_from_plans` now rehydrates the `template_readiness` marker so resume/inspect know the stage is complete.
- Added tests proving:
  - `--require-template-ready` blocks a required-video template before render when no video asset is available
  - readiness artifacts are written before failure
  - no render plan is produced after a failed gate
  - inspect/resume still treat completed production as complete after rehydration
- Updated command reference with production template gate behavior.

Validation:

```text
tests/unit/test_cli.py -k "require_template_ready or v2_run_command_uses_configured_creative_director_template_recommendation or v2_inspect_reports_persisted_state": 3 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 58 passed
tests/unit/test_v2_structure.py: 83 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/presets.py src/obify/pipeline/resume.py src/obify/pipeline/persistence.py src/obify/pipeline/stages/template_readiness_stage.py src/obify/services/authoring.py tests/unit/test_cli.py tests/unit/test_v2_structure.py: passed
```

Next phase:

```text
Phase 139-141: V2 Template Gate Operator UX Bundle
```

Phase 139-141 should improve the operator experience around failed template gates by printing concise scene/template/slot fix lines directly from production run and resume failures.

### 2026-06-19: Phase 139-141 Template Gate Operator UX Bundle Started

Scope:

- Phase 139: print actionable fix lines when `v2 run --require-template-ready` fails.
- Phase 140: print the same fix lines when `v2 resume --require-template-ready` fails.
- Phase 141: add tests/docs for failed gate operator UX.

Status:

- Failed production template gates now print:
  - the readiness status
  - a `template readiness fixes:` heading
  - one `template fix:` line per fix, capped to the first eight fixes
- Fix lines include:
  - fix kind
  - scene id
  - template id
  - slot id
  - human-readable message
- The same output path is used for `v2 run` and `v2 resume`.
- Added tests proving:
  - `v2 run --require-template-ready` prints exact missing-slot fix lines
  - `v2 resume --require-template-ready` prints the same fix lines from a template checkpoint
- Updated command reference with failed gate fix-line behavior.

Validation:

```text
tests/unit/test_cli.py -k "require_template_ready": 2 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 59 passed
tests/unit/test_v2_structure.py: 83 passed
tests/unit/test_project.py: 3 passed
py_compile src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 142-144: V2 Template Readiness Cleanup Bundle
```

Phase 142-144 should remove duplicated preview-only readiness helpers that are now superseded by `obify.quality.template_readiness`, keeping the template readiness implementation simple and centralized.

### 2026-06-19: Phase 142-144 Template Readiness Cleanup Bundle Started

Scope:

- Phase 142: expose the remaining reusable per-assignment readiness helpers from `obify.quality.template_readiness`.
- Phase 143: remove duplicated template preview readiness, slot coverage, source coverage, recommendation warning, and fix-building helpers from the CLI.
- Phase 144: update tests to depend on the shared readiness contract instead of CLI-private helpers.

Status:

- Added public quality helpers:
  - `assignment_readiness`
  - `recommendation_warnings`
  - existing `slot_fill_source`
  - existing `slot_coverage_kind_order`
- `v2 templates preview` now builds assignment warnings/readiness from `obify.quality.template_readiness`.
- CLI slot fill display now uses the shared `slot_fill_source` helper.
- CLI slot coverage display now uses the shared slot kind ordering.
- Removed duplicate CLI implementations for:
  - template preview readiness
  - scene coverage wrapper
  - slot coverage
  - asset source coverage
  - recommendation warning construction
  - assignment fix construction
  - slot fill source detection
- Updated the scene coverage drift test to import from `obify.quality.template_readiness`.

Validation:

```text
py_compile src/obify/cli/v2_commands.py src/obify/quality/template_readiness.py tests/unit/test_cli.py: passed
tests/unit/test_cli.py -k "template": 26 passed, 1 unrelated legacy init-config failure
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 59 passed
tests/unit/test_v2_structure.py -k "template": 18 passed
tests/unit/test_v2_structure.py: 83 passed
tests/unit/test_project.py: 3 passed
```

Next phase:

```text
Phase 145-147: V2 Template Readiness Contract Tests Bundle
```

Phase 145-147 should add direct unit coverage for `obify.quality.template_readiness` so the centralized readiness contract is protected independently of CLI preview and production tests.

### 2026-06-19: Phase 145-147 Template Readiness Contract Tests Bundle Started

Scope:

- Phase 145: add direct tests for ready and missing-media template readiness reports.
- Phase 146: add direct tests for Creative Director recommendation warnings and scene assignment drift.
- Phase 147: add direct tests for slot source classification, slot coverage, and review finding conversion.

Status:

- Added direct readiness contract coverage for:
  - ready template assignment reports
  - missing required media slots
  - Creative Director recommendation mismatch warnings
  - missing, duplicate, and orphaned scene-template assignment drift
  - creator media, synthetic preview, voiceover, text, and literal slot source classification
  - standalone slot coverage by slot kind
  - conversion from readiness reports to review findings
- The centralized `obify.quality.template_readiness` module is now protected independently from CLI preview output and production gate tests.
- Existing pipeline-level template readiness coverage remains in place.

Validation:

```text
py_compile src/obify/quality/template_readiness.py tests/unit/test_v2_structure.py: passed
tests/unit/test_v2_structure.py -k "template_readiness_contract or template_readiness_report": 7 passed
tests/unit/test_v2_structure.py: 89 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 59 passed
tests/unit/test_project.py: 3 passed
```

Next phase:

```text
Phase 148-150: V2 Template Readiness Docs And Operator Examples Bundle
```

Phase 148-150 should document the final centralized template readiness contract, including where reports are written, how operators interpret `ready`, `needs_media`, `needs_template_config`, and `blocked`, and how this supports FFmpeg-first plus optional After Effects production.

### 2026-06-19: Phase 148-150 Template Readiness Docs And Operator Examples Bundle Started

Scope:

- Phase 148: document the shared template readiness JSON contract and report locations.
- Phase 149: document the operator meaning of `ready`, `needs_media`, `needs_template_config`, and `blocked`.
- Phase 150: document how the readiness gate fits FFmpeg-first, hybrid, and optional After Effects production.

Status:

- Added a `V2 Template Readiness Contract` section to the command reference.
- Documented the stable report shape:
  - `kind: obify.v2.template_readiness`
  - `scene_coverage`
  - `slot_coverage`
  - `asset_source_coverage`
  - `readiness`
  - `warnings`
- Documented where readiness reports appear:
  - `obify v2 templates preview --json`
  - `cache/plans/template-readiness.json` during `--require-template-ready`
  - `cache/plans/template-readiness.json` during review/inspect
- Added a readiness status table with operator actions.
- Added an operator flow showing preview, stop after template, and resume with the readiness gate.
- Added a `V2 Template Readiness Before AE` section to the After Effects guide.
- Clarified that AE package validation, mapping, security, and smoke-render checks still apply after template readiness passes.
- Clarified that operators should not spend time on AE handoff/mapping/render work until template readiness is `ready`.

Validation:

```text
rg "V2 Template Readiness Contract|V2 Template Readiness Before AE|template-readiness.json|needs_template_config|needs_media|template fix" docs/10-command-reference.md docs/32-after-effects.md: passed
No code paths changed in this phase.
```

Next phase:

```text
Phase 151-153: V2 Template Readiness Inspect And Resume Polish Bundle
```

Phase 151-153 should make inspect/resume output around `template_readiness` more operator-friendly, including clearer next commands after a template checkpoint and compact status/fix summaries from the persisted readiness report.

### 2026-06-19: Phase 151-153 Template Readiness Inspect And Resume Polish Bundle Started

Scope:

- Phase 151: make template checkpoint recommendations safer by including the readiness gate flag.
- Phase 152: make `obify v2 inspect` print richer persisted template readiness details.
- Phase 153: make status-only `obify v2 resume` print the same readiness/fix summary and update docs/tests.

Status:

- `resume_option_flags_for_stage("template_readiness")` now returns `--require-template-ready`.
- `obify v2 inspect` now prints, when `template-readiness.json` exists:
  - readiness status/action/warning/report line
  - scene coverage summary
  - slot coverage summary
  - asset source coverage summary
  - compact `template fix:` lines when readiness is not `ready`
- Status-only `obify v2 resume` now prints the same persisted template readiness summary and fixes.
- Failed enforced readiness gates keep the existing focused failure output.
- Template checkpoint recommendations now say:

```text
obify v2 resume <episode> --execute-next-stage --require-template-ready
```

- Missing-plan checkpoint repair still recommends rebuilding the missing `template` stage without the readiness flag.
- Updated command reference to match inspect/resume behavior.
- Added tests proving:
  - inspect prints persisted non-ready readiness details and fixes
  - status-only resume prints persisted non-ready readiness details and fixes
  - template checkpoint recommendations include `--require-template-ready`
  - missing-plan checkpoint mismatch still recommends rebuilding the missing stage

Validation:

```text
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/resume.py tests/unit/test_cli.py: passed
tests/unit/test_cli.py -k "template_readiness or require_template_ready or template_checkpoint": 7 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 61 passed
tests/unit/test_v2_structure.py: 89 passed
tests/unit/test_project.py: 3 passed
rg "V2 Template Readiness|--require-template-ready|template slot coverage|template asset sources|template readiness fixes|template_readiness" docs/10-command-reference.md src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 154-156: V2 Template Readiness Config And Defaults Polish Bundle
```

Phase 154-156 should make the template readiness gate easier to configure at channel/video level, ensure generated scaffolds document the default, and keep FFmpeg-only episodes working without forcing AE complexity.

### 2026-06-19: Phase 154-156 Template Readiness Config And Defaults Polish Bundle Started

Scope:

- Phase 154: make generated episode config expose the template readiness gate explicitly.
- Phase 155: update generated channel command guides with the safe default and the stricter production path.
- Phase 156: add tests/docs proving config-level enforcement works while FFmpeg-only drafts remain simple.

Status:

- New episode scaffolds now include:

```yaml
v2:
  production_mode: ffmpeg
  media_policy: advisory
  require_media_ready: false
  require_template_ready: false
  visual_sources: []
```

- The default remains `false`, so FFmpeg-only drafts and early template experiments are not blocked by template gate strictness.
- Existing config support for `v2.require_template_ready: true` is now covered by a direct CLI test.
- Generated `command.md` now explains:
  - keep `require_template_ready: false` for early FFmpeg-only drafts
  - set `v2.require_template_ready: true` when templates should become a production gate
  - use `--require-template-ready` when resuming the template readiness stage
- Render recovery examples now include the readiness gate between template selection and render.
- Command reference now documents the scaffold default and when to turn it on.

Validation:

```text
py_compile src/obify/core/project.py src/obify/services/authoring.py src/obify/cli/v2_commands.py tests/unit/test_cli.py: passed
tests/unit/test_cli.py -k "require_template_ready or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 5 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
tests/unit/test_v2_structure.py: 89 passed
tests/unit/test_project.py: 3 passed
rg "require_template_ready: false|require_template_ready: true|--require-template-ready|require_template_ready" src/obify/core/project.py src/obify/services/authoring.py docs/10-command-reference.md tests/unit/test_cli.py: passed
```

Next phase:

```text
Phase 157-159: V2 Template Library Selection Defaults Bundle
```

Phase 157-159 should tighten the scene-template selection defaults so simple FFmpeg/static templates stay the default path, while configured Creative Director recommendations and installed AE templates can influence routing without surprising operators.

### 2026-06-19: Phase 157-159 Template Library Selection Defaults Bundle Completed

Scope:

- Phase 157: make renderer policy dominate incidental scene/tag matches during template scoring.
- Phase 158: prove static/FFmpeg stays the safe default, AE wins when the renderer policy allows it, and explicit Creative Director recommendations can override the default.
- Phase 159: document the operator-facing template selection rule.

Status:

- Template routing now treats renderer policy as the primary selection signal.
- In default/FFmpeg mode, static or FFmpeg-compatible templates remain preferred even when an installed AE template has stronger matching tags.
- In After Effects or hybrid routing, AE templates can naturally win because `after_effects` is first in the renderer preference policy.
- A Creative Director `preferred_template_id` can still explicitly select a specific AE template when the scene needs it.
- The command reference now explains that AE templates do not surprise-take-over FFmpeg jobs; they win in AE/hybrid modes or through explicit Creative Director selection.

Validation:

```text
py_compile src/obify/templates/abstraction.py tests/unit/test_v2_structure.py: passed
tests/unit/test_v2_structure.py -k "template_stage or production_mode_policy": 13 passed
tests/unit/test_v2_structure.py: 91 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
tests/unit/test_project.py: 3 passed
rg "Template selection follows this renderer policy|defaults_to_safe_static|can_prefer_after_effects|explicit_creative_director_ae|1000\\.0" docs/10-command-reference.md tests/unit/test_v2_structure.py src/obify/templates/abstraction.py: passed
```

Next phase:

```text
Phase 160-162: V2 Template Routing Metadata And Explainability Bundle
```

Phase 160-162 should make template routing explain itself in persisted plans and inspect output, including renderer policy, selected reason, candidate ranking, and why an AE/static template was chosen for each scene.

### 2026-06-19: Phase 160-162 Template Routing Metadata And Explainability Bundle Completed

Scope:

- Phase 160: add a stable route selection kind to template routing.
- Phase 161: persist a structured routing explanation on each template assignment.
- Phase 162: expose the explanation through template preview text/JSON and document the operator contract.

Status:

- `TemplateRoute` now records `selection_kind` as `scored`, `creative_director_preferred`, or `fallback`.
- Each assignment now keeps the legacy quick fields plus a structured `routing_explanation` object with:
  - selected template id
  - selected renderer
  - selected score
  - selected reason
  - selection kind
  - renderer preference policy
  - Creative Director override state
  - ranked candidates with scores and reasons
- Template preview text now prints:

```text
selected by: <selection_kind>; renderer policy: <policy>
ranked: <template>[<renderer>]=<score>, ...
```

- Template preview JSON now includes the same data under
  `assignments[].routing_explanation`.
- Command reference now documents the explanation fields and how operators should
  read the preview output.

Validation:

```text
py_compile src/obify/templates/abstraction.py src/obify/pipeline/stages/template_stage.py src/obify/cli/v2_commands.py tests/unit/test_v2_structure.py tests/unit/test_cli.py: passed
tests/unit/test_v2_structure.py -k "template_stage or TemplateRoute": 10 passed
tests/unit/test_cli.py -k "templates_preview": 13 passed
tests/unit/test_v2_structure.py: 91 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
rg "routing_explanation|selected by:|selection_kind|Template Routing Metadata And Explainability" ...: passed
```

Next phase:

```text
Phase 163-165: V2 Template Routing Persisted Inspect Bundle
```

Phase 163-165 should make saved production artifacts and `obify v2 inspect`
surface the same route explanation after a real run, so operators can diagnose
template choices from persisted plans without rerunning preview.

### 2026-06-19: Phase 163-174 Template Render And Assembly Close-Out Bundle Completed

Scope:

- Phase 163-165: make persisted `obify v2 inspect` show template route explanations.
- Phase 166-168: ensure render jobs consume scene-template assignments cleanly for FFmpeg/static and AE/hybrid paths.
- Phase 169-171: harden AE renderer-shell handoff and failure metadata.
- Phase 172-174: polish multi-template final assembly metadata so rendered chunks remain traceable to scenes/templates.

Status:

- `obify v2 inspect` now prints persisted template route summaries from `template-plan.json`, including selected template, renderer, selection kind, score, renderer policy, and top ranked candidates.
- Render jobs now inherit `template_routing_explanation` from their template assignments while preserving existing template id, renderer, scope, slot fill, requested renderer, fallback, and block metadata.
- Failed renderer executions now record normalized failure metadata with `error=renderer_failed` and `failure_stage=render_execution` when a renderer returns an unsuccessful result.
- The AE v2 renderer shell handoff now includes:
  - template route explanation
  - template slots
  - input asset ids
  - `execution_supported`
  - `failure_code`
  - `failure_message`
- Final assembly manifests now include per-segment template assignment id, template id, template renderer, requested renderer, fallback renderer, and route explanation.
- Command reference and After Effects guide now document persisted route summaries and richer AE handoff fields.

Validation:

```text
py_compile src/obify/pipeline/stages/render_stage.py src/obify/pipeline/stages/assembly_stage.py src/obify/renderers/after_effects/renderer.py src/obify/cli/v2_commands.py tests/unit/test_v2_structure.py tests/unit/test_cli.py: passed
tests/unit/test_v2_structure.py -k "render_stage or after_effects_renderer or assembly_stage or production_pipeline_after_effects_shell": 10 passed
tests/unit/test_cli.py -k "v2_inspect or after_effects_shell": 7 passed
tests/unit/test_v2_structure.py: 91 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
tests/unit/test_project.py: 3 passed
```

Next phase:

```text
Phase 175-177: V2 Templating Final Verification And Cleanup Decision Bundle
```

Phase 175-177 should run the broader v2 validation set, document the final
templating status, and decide whether to move next into real AE execution,
product UX polish, or legacy cleanup.

### 2026-06-19: Phase 175-177 V2 Templating Final Verification And Cleanup Decision Bundle Completed

Scope:

- Phase 175: run the broader v2 validation set after the templating close-out.
- Phase 176: document the current v2 templating boundary in one operator-facing place.
- Phase 177: make the cleanup/next-track decision explicit.

Status:

- Added `docs/33-v2-templating-status.md`.
- Linked the status doc from `docs/index.md`.
- Added a pointer from the v2 template command reference to the status doc.
- Documented the current truth:
  - FFmpeg/static templating is the primary complete production path.
  - Hybrid can use AE-capable routing while retaining FFmpeg fallback.
  - After Effects v2 supports planning, routing, readiness, render handoff, and inspectable handoff manifests.
  - Real v2 After Effects execution is not complete yet.
  - Legacy planning/build/produce/AE package code should not be removed yet.
- Architect recommendation recorded:
  - choose real AE execution next if downloaded AE templates are the immediate differentiator
  - otherwise polish the FFmpeg/static creator UX first
  - do legacy cleanup after the v2 user flow is stable or after the product explicitly defers real AE execution

Validation:

```text
tests/unit/test_v2_structure.py: 91 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
tests/unit/test_project.py: 3 passed
rg "V2 templating status|33-v2-templating-status|real AE execution|Do not remove legacy" docs/index.md docs/10-command-reference.md docs/33-v2-templating-status.md plan.md: passed
```

Next phase:

```text
Phase 178-180: V2 Real After Effects Execution Bridge Bundle
```

Phase 178-180 should begin the real AE execution track by connecting selected v2
AE template assignments to installed AE template packages, validating mapping
readiness, and producing an executable AE render config from a v2 render job.

### 2026-06-19: Phase 178-180 V2 Nexrender After Effects Execution Bridge Bundle Completed

Scope:

- Phase 178: replace the v2 AE execution direction with Nexrender instead of `after-effects-automation`.
- Phase 179: convert Obify v2 AE render jobs into Nexrender job JSON from installed template packages and validated mappings.
- Phase 180: keep FFmpeg/static defaults intact while making Nexrender failures inspectable and recoverable.

Status:

- Removed `after-effects-automation` from the Python `after-effects` optional dependency group.
- Added `package.json` with optional Nexrender packages:
  - `@nexrender/cli`
  - `@nexrender/core`
  - `@nexrender/worker`
  - `@nexrender/action-encode`
- Added `src/obify/renderers/after_effects/nexrender.py` with:
  - `export_nexrender_job`
  - `build_nexrender_job`
  - `execute_nexrender_job`
  - `NexrenderRunner`
  - clear handoff/failure metadata for missing mapping, missing CLI, execution failure, and missing output.
- Updated `AfterEffectsV2Renderer` so executable v2 AE jobs use the Nexrender bridge.
- Kept the default `--use-ae-renderer-shell` behavior safe: it still writes an inspectable handoff unless explicit executable Nexrender execution is configured by the renderer.
- Nexrender job JSON now includes:
  - AE project file URI
  - render composition
  - data assets for text slots
  - image/video/audio assets for media slots
  - postrender encode action
  - Obify route/template/job metadata
- AE doctor now checks for Nexrender CLI instead of `after-effects-automation`.
- V2 docs now describe Nexrender as the AE execution bridge and `@nexrender/worker` as the later scale-out path after local execution is proven.
- Legacy AE package/render code still contains `ae_automation` references and should be migrated or removed in a later legacy cleanup pass, not during this v2 bridge phase.

Validation:

```text
py_compile src/obify/renderers/after_effects/nexrender.py src/obify/renderers/after_effects/renderer.py src/obify/renderers/after_effects/__init__.py src/obify/cli/ae_commands.py tests/unit/test_v2_structure.py tests/unit/test_templates.py: passed
tests/unit/test_v2_structure.py -k "nexrender or after_effects_renderer or after_effects_shell or production_pipeline_after_effects_shell": 8 passed
tests/unit/test_templates.py -k "ae_doctor or smoke_execute": 2 passed
tests/unit/test_v2_structure.py: 94 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 62 passed
tests/unit/test_project.py: 3 passed
rg "after-effects-automation|@nexrender|nexrender_execution|export_nexrender_job|Nexrender CLI" ...: passed
```

Next phase:

```text
Phase 181-183: V2 Nexrender Real Template Smoke Bundle
```

Phase 181-183 should take one real downloaded AE template package, verify its
manifest/mapping/inspection, generate a Nexrender job from an actual Obify scene,
and attempt a controlled local Nexrender render with After Effects installed.

### 2026-06-19: Phase 181-183 V2 Nexrender Execution Opt-In Bundle Completed

Scope:

- Phase 181: expose a clear v2 CLI switch for real Nexrender execution while keeping handoff mode safe by default.
- Phase 182: make resume use the same Nexrender execution option as fresh v2 runs.
- Phase 183: verify that the CLI can generate Nexrender job JSON from a mapped AE package and report a useful failure when the Nexrender CLI is missing.

Status:

- Added `ProductionPipelineOptions.execute_after_effects_renderer`.
- Kept `use_after_effects_renderer_shell` as the registration/handoff flag.
- Added `--execute-nexrender` to `obify v2 run`.
- Added `--execute-nexrender` to `obify v2 resume`.
- `--execute-nexrender` implies the AE renderer shell and builds `AfterEffectsV2Renderer(executable=True, settings=loaded_cli_settings)`.
- The default FFmpeg/static path is unchanged.
- `--use-ae-renderer-shell` still writes handoff manifests without launching Nexrender.
- `--execute-nexrender` now exports real Nexrender job JSON from a mapped template package, then either runs the local Nexrender CLI or writes a clear handoff when the CLI is unavailable.
- Updated v2 command docs, AE docs, and the v2 templating status page to show the difference between handoff-only and executable Nexrender mode.

Validation:

```text
py_compile src/obify/cli/v2_commands.py src/obify/pipeline/presets.py tests/unit/test_cli.py tests/unit/test_v2_structure.py: passed
tests/unit/test_v2_structure.py -k "executable_after_effects_renderer or production_stages_register_after_effects or nexrender or after_effects_shell": 7 passed
tests/unit/test_cli.py -k "execute_nexrender or after_effects_shell": 2 passed
tests/unit/test_v2_structure.py: 95 passed
tests/unit/test_cli.py -k "v2_ or create_channel_uses_content_root or create_video_creates_expected_episode_skeleton": 63 passed
tests/unit/test_project.py: 3 passed
```

Next phase:

```text
Phase 184-186: Real Downloaded AE Template Local Smoke Bundle
```

Phase 184-186 should use the downloaded lower-thirds AE template package on this
machine, inspect or map the actual comp/layer names, generate a real Obify
Nexrender job for it, and attempt a controlled local render only after the
template package is proven ready.

### 2026-06-19: Phase 184-186 Real Downloaded AE Template Local Smoke Bundle Completed

Scope:

- Phase 184: extract and wrap the downloaded lower-thirds template as an Obify AE template package.
- Phase 185: verify local After Effects/aerender availability and attempt real project inspection.
- Phase 186: capture the real-world onboarding blocker and harden Obify diagnostics.

Status:

- Confirmed the downloaded zip exists:
  - `C:\Users\Emmanuel Obi\Downloads\Free_Lower_Thirds_Templates_After_Effects_source_892.zip`
- Extracted the vendor package into:
  - `scratch/ae-real-smoke/extracted`
- Created a temporary Obify package wrapper:
  - `scratch/ae-real-smoke/packages/free-lower-thirds/template.obify.yaml`
- Confirmed the package loads through Obify package validation.
- Confirmed After Effects and aerender exist at:
  - `D:\Adobe After Effects 2025\Adobe After Effects 2025\Support Files\AfterFX.exe`
  - `D:\Adobe After Effects 2025\Adobe After Effects 2025\Support Files\AfterFX.com`
  - `D:\Adobe After Effects 2025\Adobe After Effects 2025\Support Files\aerender.exe`
- Confirmed AE startup automation was initially blocked by real app modals:
  - crash repair options
  - disk cache warning
- Confirmed a tiny JSX smoke script can write a file after those modals are cleared.
- Confirmed `aerender.exe` can open the downloaded project enough to report:
  - `this project must be converted from version 9.0 (Macintosh Intel)`
- Real inspection still did not produce `cache/inspection.json`, so the true comp/layer names are not available yet.
- Added `--timeout-sec` to `obify ae template inspect`.
- Updated `inspect_template_package()` to accept `timeout_sec`.
- Hardened missing-inspection errors to include After Effects process output when available.
- Added a local assessment artifact:
  - `scratch/ae-real-smoke/ASSESSMENT.md`

Decision:

- Do not proceed to Nexrender render for this template yet.
- This vendor project must be opened, converted, and saved once in the installed AE version before scripted inspection can reliably map comps/layers.
- Obify should treat this as a normal vendor template onboarding blocker and present it clearly to users.

Validation:

```text
py_compile src/obify/templates/inspection.py src/obify/cli/ae_commands.py: passed
tests/unit/test_templates.py -k "template_inspection": 4 passed
load_template_package(scratch/ae-real-smoke/packages/free-lower-thirds): passed
aerender.exe -project scratch/.../spot pack 4.aep: passed, reported AE 9 Macintosh conversion requirement
```

Next phase:

```text
Phase 187-189: AE Vendor Template Onboarding Hardening Bundle
```

Phase 187-189 should make Obify detect and explain common vendor-template
onboarding blockers before rendering: startup modals, old-project conversion,
missing scripting execution, disk-cache warnings, missing plugins/effects, and
"inspection did not write output" diagnostics. After that, retry the lower-thirds
template once the project is converted and saved.

### 2026-06-19: Phase 187-189 AE Vendor Template Onboarding Hardening Bundle Completed

Scope:

- Phase 187: add a reusable AE vendor-template onboarding preflight report.
- Phase 188: expose project probing through the template CLI before inspection/render.
- Phase 189: verify the preflight against the real downloaded lower-thirds template.

Status:

- Added `src/obify/templates/onboarding.py`.
- Added `assess_template_onboarding()` and structured `TemplateOnboardingReport`.
- Preflight writes:
  - `cache/onboarding-report.json`
- Static preflight now reports:
  - missing After Effects app
  - missing `aerender`
  - missing AE project file
  - missing, invalid, or dry-run inspection caches
  - mapping not ready
  - template security/trust review needed
- Optional project probing runs `aerender -project` and detects:
  - old vendor projects requiring conversion
  - missing effect/plugin signals
  - project probe failure or timeout
- Added:
  - `obify ae template preflight <template>`
  - `--probe-project`
  - `--timeout-sec`
  - `--strict`
- `ready_for_inspection` and `ready_for_render` now remain false for blockers
  such as project conversion, missing inspection, incomplete mapping, missing
  effects, or unresolved trust review.
- Updated AE doctor guidance and template package/quickstart docs.
- Real downloaded `free-lower-thirds` template now correctly reports:
  - `ready_for_inspection=False`
  - `ready_for_render=False`
  - `inspection_missing`
  - `mapping_not_ready`
  - `template_security_review_needed`
  - `project_conversion_required`

Validation:

```text
py_compile src/obify/templates/onboarding.py src/obify/templates/__init__.py src/obify/cli/ae_commands.py tests/unit/test_templates.py: passed
tests/unit/test_templates.py -k "template_onboarding or template_inspection or ae_template_cli": 11 passed
real free-lower-thirds preflight with aerender probe: passed
```

Next phase:

```text
Phase 190-192: Converted Template Inspection And Mapping Bundle
```

Phase 190-192 starts only after the lower-thirds `.aep` has been manually
converted and saved by After Effects. It should then run real inspection,
generate a mapping proposal from actual comps/layers, validate the reviewed
mapping, and export a real Nexrender job from an Obify v2 scene.

### 2026-06-19: Phase 190-192 Converted Template Inspection And Mapping Bundle Completed

Scope:

- Phase 190: inspect the user-converted lower-thirds project through real After Effects scripting.
- Phase 191: create and validate a reviewed mapping from actual project comps and layers.
- Phase 192: export a real Obify v2 Nexrender job and verify the execution handoff boundary.

Status:

- Copied the user-converted project into the isolated Obify smoke package:
  - `After Effects/spot pack 4 (converted).aep`
- Added test-only local AE settings at:
  - `scratch/ae-real-smoke/settings.yaml`
- Project preflight now passes the real `aerender` project-open probe.
- Hardened the inspector to prefer `AfterFX.com` over the GUI-hosted
  `AfterFX.exe` on Windows; the prior GUI host timed out, while the console
  host completed real inspection in 28 seconds.
- Real inspection produced:
  - `cache/inspection.json`
  - `cache/layer-index.json`
- The real project contains a 10.04-second `Lowerthird 01` module with:
  - primary text: `Text 01 / First Line Here 01`
  - secondary text: `Text 02 / SECOND LINE HERE 02`
  - optional logo: `Image logo / Square logo.png`
- Updated the smoke manifest and added reviewed:
  - `template.mapping.yaml`
- Chose `Lowerthird 01`, not the 24.62-second `Final Comp` demo timeline, as
  the renderer target. The module is explicitly modelled as a repeatable,
  bounded lower-third overlay.
- Mapping validation passes.
- Nexrender exports now include the mapping composition target per asset. This
  makes nested precomp edits deterministic instead of relying on globally
  unique layer names.
- Exported a real v2 smoke job:
  - `scratch/ae-real-smoke/cache/ae/nexrender/free-lower-thirds-smoke.json`
- The smoke job correctly targets `Lowerthird 01` and maps the title/subtitle
  into `Text 01` and `Text 02` respectively.
- The real handoff correctly stops at:
  - `nexrender_cli_unavailable`
- Preflight remains intentionally not render-ready until the user confirms the
  vendor template's licence and marks its trust review complete. Inspection,
  mapping, and project-open checks are all now ready.

Validation:

```text
tests/unit/test_templates.py -k "template_inspection or template_onboarding": 7 passed
tests/unit/test_v2_structure.py -k "nexrender_export": 1 passed
obify ae template inspect free-lower-thirds: passed (28.3 seconds)
obify ae template map validate free-lower-thirds: passed
real Nexrender job export and missing-CLI handoff: passed
```

Next phase:

```text
Phase 193-195: Local Nexrender Runtime And First Render Proof
```

Phase 193-195 installs the already-declared Node Nexrender packages, verifies
`nexrender-cli`, executes the reviewed smoke job against the converted project,
and validates the resulting MP4 with ffprobe. It must preserve the existing
trust/licence gate: execution requires an explicit user review decision before
the template is treated as production-ready.

### 2026-06-19: Phase 193-195 Local Nexrender Runtime And First Render Proof Completed

Scope:

- Phase 193: install and resolve the local Nexrender runtime.
- Phase 194: execute the real converted lower-thirds package through Obify v2.
- Phase 195: validate the produced MP4 and harden execution diagnostics.

Status:

- Corrected the Nexrender encode-action dependency to the peer-compatible
  `@nexrender/action-encode ^1.1.4`.
- Installed the local Nexrender runtime and verified `nexrender-cli v1.63.3`.
- Added local `node_modules/.bin` discovery for the v2 renderer.
- The renderer now passes configured `aerender.exe` directly to Nexrender.
- Added `after_effects.nexrender_work_dir` so operators can route the copied
  project, intermediate render, and Nexrender work away from a constrained
  system drive.
- Added package-level `nexrender.output_module` and `nexrender.output_ext`.
  This lets vendor projects declare H.264/MP4 rather than relying on Nexrender's
  AVI default.
- Added composition targeting to Nexrender assets, so nested precomp text
  layers are mutated deterministically.
- Initial real attempts exposed Adobe memory and disk-space failures. The smoke
  job was then routed to `D:/Obify/nexrender-work`, where it completed.
- Real output produced:
  - `scratch/ae-real-smoke/cache/renders/free-lower-thirds-smoke.mp4`
- `ffprobe` verified:
  - H.264 video
  - 1920x1080
  - 25 fps
  - 10.04 seconds
- Visual inspection confirmed the rendered lower-third displays the supplied
  title and subtitle in the intended template region.
- Nexrender failure handoffs now inspect accessible Adobe logs and summarize
  disk-space or render-memory exhaustion for operators.
- The vendor template remains deliberately not production-trusted until its
  licence and trust review are explicitly confirmed.

Validation:

```text
tests/unit/test_v2_structure.py -k "nexrender": 5 passed
py_compile src/obify/core/settings.py src/obify/renderers/after_effects/nexrender.py: passed
real Nexrender lower-third render: passed (138.4 seconds)
ffprobe real output: H.264, 1920x1080, 25 fps, 10.04 seconds
visual smoke frame: title and subtitle rendered correctly
```

Next phase:

```text
Phase 196-198: Template Trust, Asset Replacement, And Production Readiness
```

Phase 196-198 will formalize the operator trust/licence approval step, prove
image/logo replacement using a real supplied asset, and add production
readiness checks around output, disk work directories, and render recovery.

### 2026-06-19: Phase 196-198 Template Trust, Asset Replacement, And Production Readiness Completed

Scope:

- Phase 196: require an explicit operator trust and licence approval action.
- Phase 197: prove real mapped image/logo replacement against the vendor project.
- Phase 198: add production readiness checks for Nexrender work-drive capacity.

Status:

- Added `obify ae template trust <template> --confirm-license`.
  - It records `trust.reviewed=true` and `trust.license_confirmed=true` only
    after an explicit operator command.
  - Obify does not approve third-party template licensing automatically.
- Added `after_effects.nexrender_min_free_gb` (default `10`) and preflight
  reporting for an undersized configured `nexrender_work_dir`.
- Inspection now records footage `source_width` and `source_height`, enabling
  adapters to understand vendor placeholder footprints.
- Added mapping-level `asset_treatment` with `full_color` and `alpha_mask`.
- Real vendor-template asset proof:
  - a generated full-color logo replacement confirmed that the mapped source
    was replaced but revealed this vendor comp derives visible logo color from
    source alpha.
  - a transparent 1080x1080 replacement then rendered successfully and visibly
    replaced the vendor `YOUR LOGO HERE` placeholder.
  - the `logo` mapping is now explicitly marked `asset_treatment: alpha_mask`.
- The real output remains H.264, 1920x1080, 25 fps, 10.04 seconds and visibly
  contains the supplied title, subtitle, and transparent logo treatment.
- The downloaded test template is still not production-trusted until the user
  chooses to run the explicit trust command after their own licence review.

Validation:

```text
tests/unit/test_templates.py -k "template_trust or template_onboarding": 5 passed
py_compile settings, mapping, security, onboarding, and AE CLI modules: passed
real template map validation: passed
real D-drive preflight: passed technically; only explicit trust/licence review remains
real transparent-logo replacement render: passed
visual frame review: alpha logo mark correctly replaced vendor placeholder
```

Next phase:

```text
Phase 199-201: Production Render Policy And Multi-Template Episode Smoke
```

Phase 199-201 should enforce production trust policy in v2 execution, prove
scene-level routing across an FFmpeg scene and AE template scene in one episode,
then run final assembly and review on that mixed-render output.

### 2026-06-19: Phase 199-201 Production Render Policy And Multi-Template Episode Smoke Completed

Scope:

- Phase 199: enforce template trust at the v2 production Nexrender execution boundary.
- Phase 200: prove a mixed FFmpeg and AE render plan can assemble correctly.
- Phase 201: verify the mixed final output and renderer-routing manifest.

Status:

- Production `--execute-nexrender` now requires a clean template security
  report. Unapproved packages produce a structured
  `template_trust_not_approved` handoff rather than launching Adobe.
- Handoff-only AE planning remains available for inspection before the operator
  has approved a downloaded package.
- Added stream-signature probing before final FFmpeg concat.
  - compatible segments retain the fast stream-copy path.
  - differing renderer outputs are normalized to 1920x1080, 25fps H.264 before
    final assembly, preventing FFmpeg from silently accepting incompatible
    segments.
- Real mixed render smoke used:
  - a freshly rendered 1280x720/30fps FFmpeg scene
  - the real 1920x1080/25fps AE lower-third scene
- First smoke exposed the FFmpeg concat false-success case: it produced a
  first-stream-shaped output that did not contain both intended durations.
  The stream-signature gate fixed this before production use.
- Corrected mixed final output:
  - `scratch/ae-real-smoke/dist/final.mp4`
  - H.264, 1920x1080, 25fps, 12.04 seconds
- `final.obify.json` records both the FFmpeg template scene and the AE template
  scene, including renderer and routing metadata.
- Visual review confirmed the FFmpeg opening plate and the later AE lower-third
  appear correctly in the normalized final output.

Validation:

```text
tests/unit/test_v2_structure.py -k "nexrender or assembly": 8 passed
py_compile nexrender renderer, production presets, assembly stage, and v2 CLI: passed
real mixed assembly: passed
ffprobe mixed final: H.264, 1920x1080, 25fps, 12.04 seconds
visual review: both FFmpeg and AE segments present
```

Next phase:

```text
Phase 202-204: Audio-Conscious Mixed Assembly And Production CLI Proof
```

Phase 202-204 should preserve or deliberately mix audio during normalized
mixed-render assembly, then run a real trusted-template v2 CLI production
command end-to-end using the production policy rather than a direct smoke
script.

### 2026-06-19: Phase 202-204 Audio-Conscious Mixed Assembly And Production CLI Proof Completed

Scope:

- Phase 202: preserve an audio timeline during normalized mixed-render assembly.
- Phase 203: verify the real mixed final has video and AAC audio.
- Phase 204: prove trusted and untrusted v2 production CLI policy paths.

Status:

- Normalized mixed assembly now probes each segment's media streams and duration.
- Segments with audio retain it after resampling to 48 kHz.
- Visual-only segments receive duration-matched generated silence before the
  video/audio concat, keeping scene timing intact.
- Real mixed final was rerun and verified:
  - H.264 video, 1920x1080, 25fps
  - AAC audio
  - 12.045 seconds
- Production CLI proof now covers both paths with test-owned template fixtures:
  - explicitly trusted template reaches the Nexrender runtime path and writes a
    normal missing-CLI handoff when no runner is available.
  - untrusted template is blocked before Nexrender with
    `template_trust_not_approved`.
- The downloaded lower-thirds project remains unapproved in its local manifest;
  no licence decision was made on the user's behalf.

Validation:

```text
tests/unit/test_cli.py -k "execute_nexrender" tests/unit/test_v2_structure.py -k "nexrender or assembly": 13 passed
py_compile mixed assembly, Nexrender bridge, renderer, and v2 CLI: passed
real audio-aware mixed assembly: passed
ffprobe final: H.264 1920x1080 25fps plus AAC, 12.045 seconds
```

Next phase:

```text
Phase 205-207: Episode Audio Mix And Human Approval Workflow
```

Phase 205-207 should mix the episode voiceover/music/SFX intentionally over
the assembled scene timeline, add a human approval checkpoint for the final
render, and make the resulting publishability decision explicit in v2 state.

### 2026-06-19: Phase 205-207 Episode Audio Mix And Human Approval Workflow Completed

Scope:

- Phase 205: mix available voiceover, music, and SFX into assembled video.
- Phase 206: make audio-mix status resumable and visible to review.
- Phase 207: persist a separate human publishability decision.

Status:

- Added `AudioMixStage` to the standard v2 production pipeline after assembly.
- Audio mix behavior:
  - preserves assembled video
  - mixes voiceover at primary level, music as a quieter bed, and SFX at a
    moderate level
  - writes `cache/reviews/audio-mix.json`
  - updates the persisted assembly output and `audio_mix_status`
  - skips transparently when no real audio files are available
- Resume and automated review now understand the audio-mix stage; a failed mix
  becomes a publishability error.
- Added `obify v2 approve <episode>` with decisions:
  - `approve`
  - `approve_with_notes`
  - `revision_requested`
- Approval writes `cache/reviews/human-approval.json` against the exact final
  output. A plain publish approval requires a passing automated review; notes
  are required for annotated approvals and revision requests.
- Real audio smoke mixed a local voice track into the mixed FFmpeg/AE final:
  - `scratch/ae-real-smoke/dist/final.audio.mp4`
  - H.264 video plus audible AAC audio
  - 12.053 seconds
  - measured mean volume: `-30.1 dB`
- No human approval was recorded for the downloaded vendor-template episode;
  that decision remains with the user.

Validation:

```text
tests/unit/test_v2_structure.py -k "audio_mix or human_approval or nexrender or assembly": 10 passed
py_compile audio mix, review, approval, CLI, and resume modules: passed
real voice-track audio mix: passed
ffprobe final.audio.mp4: H.264 video plus AAC audio
```

Next phase:

```text
Phase 208-210: Final V2 Cleanup And Operator Acceptance Runbook
```

Phase 208-210 should consolidate the finished v2 workflow into a concise
operator runbook, identify and remove deprecated AE automation remnants only
after replacement coverage is confirmed, and run one final acceptance checklist
across FFmpeg-only, AE-only, and hybrid paths.

### 2026-06-19: Phase 208-210 Final V2 Cleanup And Operator Acceptance Completed

Scope:

- Phase 208: publish one supported V2 operator workflow.
- Phase 209: remove the superseded direct After Effects automation runtime.
- Phase 210: confirm FFmpeg, AE/Nexrender, and hybrid acceptance coverage.

Status:

- Added `docs/34-v2-production-runbook.md`, covering FFmpeg-only, AE template
  onboarding, hybrid/Nexrender rendering, recovery, and human approval.
- Retired the old `AfterEffectsRenderer`, `ae_automation` environment setup,
  direct JSX package runner, and its test suite. V2 `AfterEffectsV2Renderer`
  is now the sole executable AE boundary.
- Legacy renderer selectors accept only FFmpeg/fake. A programmatic request for
  the removed AE renderer fails with an explicit migration command rather than
  attempting an unavailable dependency.
- Kept AE package inspection, mapping, security review, and template-library
  commands because they support the V2 Nexrender route.
- The direct automation cleanup scan has no source or test references left.
- Acceptance coverage now includes FFmpeg rendering and assembly, AE Nexrender
  handoff/execution policy, and mixed FFmpeg/AE assembly with normalized video
  and an AAC audio timeline. Resume tests now reflect the real
  `assembly -> audio_mix -> review` sequence.

Validation:

```text
py_compile changed execution/CLI modules: passed
tests/unit/test_v2_structure.py tests/unit/test_cli.py tests/unit/test_planning.py
  -k "v2 or nexrender or audio_mix or human_approval or package_execution": 170 passed
deprecated automation reference scan: clean
```

Next phase:

```text
Phase 211+: Creator Experience And Provider-Backed Production Acceptance
```

The architecture is complete enough to stop structural work. The next work
should be product proof: run real provider-backed episodes, verify more vendor
templates, and improve creator-facing workflow only where that proof exposes a
need.

### 2026-06-19: Architecture Decision - Hard V2 Cutover

Decision:

- Obify V2 is the only source of truth.
- There will be no V1 compatibility layer, legacy command aliases, or retained
  legacy runtime packages in the shipped project.
- Existing capability is migrated only when it is required by the V2 pipeline;
  otherwise it is deleted with its tests and documentation.

Implementation sequence:

```text
Phase 211: V2 Public Surface Cutover
  - make `obify` register only V2 commands
  - move the root settings/project adapters under `app/`
  - remove V1 CLI command registration and V1 command docs

Phase 212: V2 Runtime Independence
  - move the small configuration, project, and media utilities V2 actually uses
    out of `core/`
  - replace old FFmpeg SceneList coupling with V2 render contracts
  - remove V2 imports from V1 `core`, `planning`, `produce`, and orchestration

Phase 213: V2 Provider And Template Independence
  - retain only provider adapters used by V2 voice, image, video, music, and SFX
  - fold AE package inspection/mapping/Nexrender support into the V2 template
    boundary
  - delete old template expansion, package execution, and template direction
    systems

Phase 214: Delete V1 And Rebuild Tests
  - delete obsolete CLI, core, generation, planning, produce, services,
    orchestration, and old template modules
  - delete V1-only tests and replace retained behavior with V2 contract tests
  - make the full test suite and documentation describe only V2

Phase 215: Clean-Slate Production Acceptance
  - run FFmpeg-only, AE-only, and hybrid acceptance from the V2 public CLI
  - run a real provider-backed episode after provider credentials are configured
  - verify no Python import or CLI command references retired V1 modules
```

Current audit finding:

- The public `obify` command still registers V1 command modules beside `v2`.
- V2 currently relies on a limited set of old infrastructure: settings/project
  loading, legacy FFmpeg types, and AE package discovery/mapping helpers.
- These are migration inputs, not a reason to retain V1. They must be relocated
  or rewritten before their source packages are deleted.

### 2026-06-19: Phase 211 V2 Public Surface Cutover Completed

Status:

- `obify` now registers only the production pipeline commands: `run`, `media`,
  `templates`, `inspect`, `resume`, and `approve`.
- The nested `obify v2` public namespace is removed. New operator commands use
  `obify run`, `obify inspect`, and the other root-level commands.
- Added `app/cli/root.py` as the V2-only public CLI root.
- Moved V2 project configuration loading to `app/projects.py`; the V2 CLI no
  longer imports project configuration from the old `core.project` module.
- Updated the production runbook and README examples to use the root command
  surface.

Validation:

```text
py_compile V2 root/project/CLI modules: passed
public CLI contract and root run test: passed
```

Next phase:

```text
Phase 212: V2 Runtime Independence
```

Move the remaining configuration and media/render contracts that V2 borrows
from the old runtime, then remove those V1 dependencies rather than retaining
them as hidden implementation detail.

### 2026-06-20: Phase 212 V2 Runtime Independence Completed

Status:

- Added `app/settings.py`, a V2-owned runtime settings model for content roots,
  FFmpeg, and After Effects/Nexrender. The public CLI no longer loads the old
  planning, generation, research, or renderer settings model.
- Existing settings files can contain retired blocks during migration; V2 reads
  only its own fields rather than making a V1 configuration block a runtime
  requirement.
- Added `renderers/v2.py` for V2 render-job contracts and the test renderer.
  The V2 pipeline no longer imports the old `SceneList` rendering boundary.
- Added `renderers/ffmpeg/v2.py` for V2 scene rendering and made the FFmpeg
  package export only that V2 renderer.
- V2 pipeline, app, agent, domain, storage, and active renderer modules now
  have no imports of legacy `core` settings/models/timeline code.

Validation:

```text
tests/unit/test_v2_structure.py
  -k "nexrender or public_cli or render or assembly or audio_mix or human_approval": 32 passed
V2 runtime legacy-core import scan: clean
```

Next phase:

```text
Phase 213: V2 Provider And Template Independence
```

Move the remaining AE package discovery/mapping and any retained provider
adapters behind V2-owned template and generation boundaries, then delete their
legacy counterparts.

### 2026-06-20: Phase 213 V2 Provider And Template Independence Completed

Status:

- Added `templates/ae_v2.py`, a compact V2 AE package contract containing only
  scoped package lookup, manifest loading, Nexrender mapping validation, and
  explicit trust assessment/approval.
- Nexrender no longer imports legacy template discovery, mapping, models, or
  security modules.
- Added root CLI package commands:
  - `obify templates ae validate <package>`
  - `obify templates ae trust <package> --confirm-license`
- V2 retains its own provider protocols in pipeline stages. It has no runtime
  dependency on the old generation/provider implementation; real provider
  adapters will be added directly to those V2 protocols in product acceptance.
- The old AE inspection, expansion, package-execution, and template-direction
  systems are not part of the V2 runtime and are now deletion candidates.

Validation:

```text
tests/unit/test_v2_structure.py -k "nexrender or public_cli or template_validates": 10 passed
V2 runtime legacy template/provider import scan: clean
```

Next phase:

```text
Phase 214: Delete V1 And Rebuild Tests
```

Delete every non-V2 CLI, runtime package, and V1-only test/doc. Keep only the
V2 app, domain, pipeline, agents, storage, quality, renderer, template, and
provider contracts that the V2 public surface imports.

### 2026-06-20: Phase 214 Delete V1 And Rebuild Tests Completed

Status:

- Deleted V1 CLI commands and moved the installed entrypoint to
  `app/cli/main.py`. The shipped command no longer imports an `obify.cli`
  package or exposes V1 aliases.
- Deleted the old core, planning, generation, orchestration, services,
  publishing, research, media, MCP, shorts, and `produce` implementations.
- Deleted V1-only FFmpeg, AE, template expansion, inspection, package, and
  adapter code. Only the V2 renderer, Nexrender bridge, V2 template library,
  and compact AE package contract remain.
- Deleted V1 tests and integration tests. The remaining test suite is the V2
  contract suite in `tests/unit/test_v2_structure.py`.
- Replaced the README and docs index with V2-only operator documentation.
- Simplified project dependencies and removed retired MCP/research/legacy
  provider entrypoints.

Validation:

```text
compileall src: passed
tests/unit/test_v2_structure.py: 103 passed
V1 import/command scan: clean
V2 entrypoint scan: clean
```

### 2026-06-20: Phase 215 Clean-Slate Production Acceptance Completed

Status:

- Reinstalled the editable package with its V2-only `app/cli/main.py` entrypoint.
  `obify --help` now exposes only `run`, `media`, `templates`, `inspect`,
  `resume`, and `approve`.
- Ran the installed `obify run` command end-to-end in FFmpeg mode. It created an
  assembled, reviewed final MP4 with H.264 video and AAC audio, then `obify
  inspect` successfully loaded its persisted plans and recommended root-level
  recovery commands.
- Re-ran the AE/Nexrender and mixed-assembly contract coverage from the V2 test
  suite.
- Removed remaining user-facing migration language such as `obify v2` from
  runtime output and recovery guidance.

Validation:

```text
installed `obify run` FFmpeg acceptance: passed
ffprobe final.mp4: H.264 video plus AAC audio
tests/unit/test_v2_structure.py -k "public_cli or nexrender or assembly": 11 passed
full V2 contract suite: 103 passed
```

Next phase:

```text
Phase 216: Provider-Backed Generation And Creative Production Proof
```

The clean V2 system currently uses its deterministic local asset and voiceover
providers by default. The next product phase must add real image, video, voice,
music, and SFX provider adapters directly to the V2 provider protocols, then
run a credentialed episode acceptance test. No V1 provider code will return.

### Phase 216 Continuity Requirement

Character continuity is a release requirement, not an optional image-provider
feature. The V2 implementation must include:

```text
characters/
  registry.py          # canonical character IDs, locked traits, wardrobe, era
  references.py        # candidate and approved reference-set versions
  continuity.py        # scene appearance requirements and blocking validation

generation/providers/fal/
  images.py            # normal image model and reference-capable image model
  uploads.py           # approved reference-image upload boundary
  capabilities.py      # per-model reference argument/mode support
```

Rules:

- The Story Editor and Scene Writer identify recurring characters by canonical
  IDs; the Visual Director states who is visible in each visual request.
- An approved, versioned reference set is required for `high` character lock.
- Normal visual requests use `image_model`; requests with locked characters use
  `image_reference_model` through Fal, which can itself point at an OpenAI,
  Flux, Imagen, or another supported model.
- The Fal adapter uploads approved references and uses the configured reference
  argument shape (`list` or `single`) for the selected model.
- Each generated asset records the character IDs, reference-set version, model,
  prompt, and whether reference conditioning was used.
- A missing reference set or an incapable model blocks high-lock generation.
  V2 must not silently retry without references; any downgrade requires an
  explicit operator-approved policy and is surfaced to review.
- Quality review compares generated scenes against the expected character and
  reference-set metadata before publish approval.

### 2026-06-20: Phase 216a Continuity And Fal Image Routing Completed

Status:

- Added a V2-owned `CharacterRegistry`, `CharacterProfile`, continuity binding,
  and persisted `ContinuityPlan`. The pipeline now runs `ContinuityStage` after
  visual direction and before asset generation.
- Visual requests can declare `character_ids` or `visible_characters`. The
  stage resolves those canonical identities to approved local reference images
  and records the selected lock/reference-set metadata on each request.
- `high` lock is a hard production gate: a missing character registry entry,
  missing reference image, or high-lock character without approved references
  stops before image/video generation. It cannot silently downgrade.
- Added the V2 Fal image-provider boundary. It routes ordinary requests to
  `generation.image.model` and continuity-bound requests to
  `generation.image.reference_model`; the latter may be an OpenAI image model
  accessed through Fal. Generated asset metadata records the selected model,
  reference usage, character IDs, and reference-set IDs.
- System `settings.yaml` now owns only Fal/ElevenLabs credential environment
  variable names. The simple creator-facing `generation` policy owns selected
  models and requires image generation to go through Fal.

Validation:

```text
tests/unit/test_v2_structure.py: 106 passed
compileall src: passed
git diff --check: passed
```

Next phase:

```text
Phase 216b-218: Live Provider Clients, Audio Providers, And Credentialed Episode Proof
```

Implement the concrete Fal transport (including reference-image upload and
download), ElevenLabs voice/music/SFX adapters, select them from the V2
generation policy, then run one real credentialed episode. The provider
transport will be isolated below the existing contracts so the pipeline and
renderers remain unchanged.

### 2026-06-20: Phase 216b Live Fal And ElevenLabs Voice Clients Completed

Status:

- Added `FalSdkImageClient`, a concrete optional-SDK transport that uploads
  approved local references, passes the configured reference argument shape,
  subscribes to the configured Fal model, and downloads the generated image.
  The SDK dependency is now available as `obify[providers]`.
- Added creator-facing generation configuration for Fal reference input shape:
  `reference_argument` and `reference_mode` (`list` or `single`). This avoids
  baking a particular model's conditioning contract into the pipeline.
- Added the concrete ElevenLabs narration HTTP transport and
  `ElevenLabsVoiceoverProvider`. It writes MP3 output and requires `ffprobe`
  to measure the actual generated duration before the timing stage receives
  it; there is no estimate fallback for real narration.
- `obify run` and `obify resume` now select these adapters only when the merged
  channel/episode generation policy explicitly supplies an image model or a
  voice ID and voice model. Existing local preview runs retain deterministic
  assets and fake narration by default.

Validation:

```text
tests/unit/test_v2_structure.py: 109 passed
compileall src: passed
git diff --check: passed
```

Remaining provider work:

```text
Phase 217: Dedicated music and SFX provider contracts
Phase 218: Credentialed end-to-end production episode and review proof
```

### 2026-06-20: Phase 217 Music And SFX Provider Contracts Completed

Status:

- Added `RoutedAssetProvider`, allowing the V2 asset stage to route each asset
  kind to a dedicated provider while retaining explicit fallbacks for everything
  not configured for live generation.
- Added ElevenLabs music and SFX adapters. Music and SFX write normal MP3
  artifacts, preserve their planned timing metadata, and identify their exact
  generator in the asset manifest.
- Channel policy now enables those providers independently:
  `generation.music.enabled` and `generation.sfx.enabled`. They are off by
  default, so a user does not accidentally incur generation cost merely by
  configuring an ElevenLabs key for narration.
- Creator-provided visual sources still take priority. When present, Fal is
  used only as the image fallback; it does not overwrite supplied media.

Validation:

```text
tests/unit/test_v2_structure.py: 110 passed
compileall src: passed
```

Next phase:

```text
Phase 218: Credentialed End-To-End Production Episode And Review Proof
```

Use a test channel with an explicit Fal image model, ElevenLabs voice ID/model,
and optional music/SFX enabled. Run the public CLI through generation, real
timing, render, assembly, audio mix, automated review, and human approval.

### 2026-06-20: Phase 218 Credentialed Provider Acceptance Completed

Status:

- Created a dedicated, non-production `provider-acceptance` channel and ran a
  live V2 episode through the public CLI using Fal image generation and
  ElevenLabs narration.
- Fal generated the planned visual through `fal-ai/flux/dev`. ElevenLabs
  generated George's narration, and `ffprobe` measured the actual voiceover at
  `13.839` seconds before visual timing/rendering continued.
- FFmpeg executed the scene render, assembly, and audio mix. The final test
  output is H.264 video plus AAC audio at 1280x720/25fps, 13.866 seconds.
- Automated review passed with two expected warnings: music and SFX remained
  disabled for this core provider-connectivity proof and were represented as
  placeholders.
- A human `approve_with_notes` record was written. It approves provider and
  connectivity proof only; the generated visual showed too much flowing water
  to meet the intended dry-brook creative brief, so it is explicitly not an
  approved creative-quality reference.

Validation:

```text
public CLI live provider run: completed
Fal image asset: provider=fal, model=fal-ai/flux/dev
ElevenLabs voiceover: provider=elevenlabs, duration source=ffprobe
final video: H.264/AAC, 1280x720, 25fps, 13.866 seconds
automated review: passed with two expected placeholder-audio warnings
human approval: approve_with_notes recorded
```

### 2026-06-20: Phase 219 Visual Quality Contract Completed

Status:

- Added a persisted `VisualQualityPlan` immediately after asset generation and
  before template assignment. It records one typed decision per generated image
  or video: `approved`, `retry`, `blocked`, or `needs_human_review`.
- Added a reviewer boundary. The default metadata reviewer intentionally does
  not claim to understand image pixels; real generated media is marked as
  requiring human/vision review unless a vision-capable reviewer returns an
  explicit decision.
- Placeholder visuals remain preview warnings. Enforced quality mode can block
  unresolved, retry, or blocked visual assets before templates and rendering
  consume them.
- Automated review now surfaces visual-quality decisions with repair guidance,
  making a technical media-generation pass distinct from creative readiness.
- The pipeline, resume state, persisted plan snapshots, and CLI stop-stage
  surface all include `visual_quality`.

Validation:

```text
tests/unit/test_v2_structure.py: 111 passed
compileall src: passed
git diff --check: passed
```

Next phase:

```text
Phase 220: Bounded Visual Repair Executor
```

Use `retry` decisions to create a stronger repair request, retain failed
attempts for audit, replace only the selected scene asset, enforce a per-asset
attempt/cost budget, and rerun visual review before templates can proceed.

### 2026-06-20: Phase 220 Bounded Visual Repair Executor Completed

Status:

- Added `VisualRepairStage` after visual-quality review and before template
  assignment. A `retry` decision creates a new immutable asset request such as
  `visual-001--repair-01`; the original asset and its decision remain in the
  episode record.
- Repair requests preserve timing, character/reference metadata, and creative
  context while replacing the prompt with the reviewer-provided repair prompt.
- Each repair loop has an explicit `max_attempts` budget. Exhausted repair
  paths become a typed blocked decision; enforced quality cannot silently
  continue into templates.
- Successful repair records `selected_asset_ids`. Template filling now
  prioritizes that explicit approved replacement rather than taking whichever
  scene asset happens to be first in storage.
- Enforced quality correctly accepts a resolved repair lineage while retaining
  the original retry decision for audit.

Validation:

```text
tests/unit/test_v2_structure.py: 112 passed
compileall src: passed
git diff --check: passed
```

Next phase:

```text
Phase 221: Template-Aware Visual Direction
```

Pass selected template slot requirements, crop/safe-area hints, and visual
grammar into visual direction before media generation so assets are composed
for their actual scene/template rather than only as standalone images.

### 2026-06-20: Phase 221 Template-Aware Visual Direction Completed

Status:

- Added a persisted `TemplateDirectionPlan` between timing and visual
  direction. It selects a scene-capable template early enough to guide media
  composition, without filling template slots before media exists.
- Visual requests now carry the selected template ID, renderer, required and
  visual slot IDs, and template composition/safe-area hints. Default visual
  prompts include these composition instructions.
- The late `TemplateStage` honors that earlier direction, preventing the
  generated visual from being composed for one template and later assigned to
  another.
- The stage is part of resume, plan persistence, and the public CLI stage
  surface.

Validation:

```text
tests/unit/test_v2_structure.py: 113 passed
compileall src: passed
git diff --check: passed
```

Next phase:

```text
Phase 222-224: Vision Review Provider And Live Repair Proof
```

Add a real vision-capable quality-review provider, bind it to the visual
quality contract, then rerun the dry-brook acceptance episode to prove that a
semantic miss produces a bounded repair attempt and only the approved repair
reaches template/render selection.

### 2026-06-20: Phase 222 Agent Vision Review Contract Completed

Status:

- Added `AgentVisualQualityReviewer`, which supplies the generated asset path,
  original visual brief, template composition direction, and continuity context
  to a registered `quality_reviewer` agent.
- The agent must return a structured `approved`, `retry`, `blocked`, or
  `needs_human_review` decision. Invalid output falls back safely to human
  review rather than being treated as approval.
- A `retry` result carries explicit hard-constraint misses and a repair prompt,
  which flows directly into the bounded repair executor added in Phase 220.
- Production automatically uses this reviewer whenever a `quality_reviewer`
  agent is registered; otherwise it retains the conservative metadata reviewer.

Validation:

```text
tests/unit/test_v2_structure.py: 114 passed
compileall src: passed
```

Remaining external boundary:

```text
Phase 223-224: Configure a vision-capable quality-review agent and rerun the
live dry-brook repair proof.
```

The agent needs actual image-input capability. A text-only agent cannot verify
whether flowing water appears in a generated picture, so Obify will not claim
semantic quality until a vision model/provider is selected and configured.

### 2026-06-20: Phase 223 Optional OpenAI Vision Reviewer Adapter Completed

Status:

- Added an optional OpenAI Responses API vision transport and a reviewer that
  returns the same typed visual-quality decision used by all other reviewers.
- The transport sends the actual generated image with a strict decision schema,
  so output is constrained to approval, retry, blocking, or human-review plus
  a reason, repair prompt, and hard-constraint misses.
- Settings now accept `providers.openai.api_key`. Channel/episode policy uses
  `quality.visual.provider`, `quality.visual.model`, `quality.visual.enforce`,
  and `quality.visual.max_repair_attempts`.
- No OpenAI request is made unless that channel policy explicitly selects the
  provider and model. Fal remains the image generation provider.

Validation:

```text
tests/unit/test_v2_structure.py: 115 passed in a clean run
focused FFmpeg rendered-media tests: 2 passed
compileall src: passed
```

Next phase:

```text
Phase 224: Live Semantic Repair Acceptance
```

Configure an OpenAI API key and a vision-capable model for the isolated
provider-acceptance channel, then run the dry-brook scenario with enforced
quality and a one-attempt repair budget.

### 2026-06-20: Phase 224 Live Semantic Repair Acceptance Completed

Status:

- Ran a live enforced-quality test in isolated `provider-acceptance` episode
  002 using deliberately noncompliant imported flowing-brook media.
- OpenAI vision returned `retry` for the source image because the brook had
  flowing water rather than a dry streambed.
- Obify generated one Fal repair attempt under the configured budget. The
  repair still visibly contained flowing water; OpenAI returned `retry` again
  with hard misses for a non-dry brook and flowing water.
- The repair budget was exhausted and Obify blocked before template assignment,
  render, assembly, or publish approval. It did not silently use either weak
  image.
- Hardened blocked-repair persistence: downstream template/render/assembly
  plans are invalidated whenever a repair changes media inputs, and a blocked
  repair now persists its audit record before returning a clean CLI block.

Validation:

```text
live OpenAI vision: source=retry (flowing water)
live Fal repair: generated once
live OpenAI vision: repair=retry (flowing water remains)
pipeline result: blocked before render, as intended
tests/unit/test_v2_structure.py: 115 passed
```

Next phase:

```text
Phase 225-227: Repair Prompt Strengthening And Creative Quality Calibration
```

Strengthen repair prompts with explicit negative visual constraints, optional
reference/crop guidance, and candidate scoring; then calibrate the bounded
attempt policy using a small real-world quality test set before enabling it for
production channels.

### 2026-06-20: Phase 225-227 Repair Prompt Strengthening Completed

Status:

- Added a deterministic repair-prompt compiler inside the visual repair stage.
  Repair attempts now combine the original brief, reviewer rejection reason,
  reviewer repair prompt, hard constraint misses, and template composition
  hints into a stronger regeneration brief.
- Added hard negative constraint guidance for the live dry-brook failure mode:
  repair prompts explicitly forbid flowing water, rivers, streams, currents,
  waterfalls, wet channels, reflective water paths, and other active-water
  cues while asking for a dry streambed.
- Repair attempts now preserve template composition guidance such as safe-area
  hints, so the regenerated asset is still composed for its selected template.
- Repair requests strip import-only metadata such as `source_path`,
  `image_path`, `video_path`, and `imported`, preventing Obify from accidentally
  re-importing the rejected media as the repair.
- Repair prompt provenance is persisted on each repair request:
  prompt version, prompt source, positive constraints, negative constraints,
  and the prompt inputs used to compile the repair.

Validation:

```text
focused visual repair tests: 2 passed
tests/unit/test_v2_structure.py: 116 passed
compileall src: passed
```

Next phase:

```text
Phase 228-230: Live Repair Retry Calibration
```

Rerun the isolated provider-acceptance dry-brook failure with the stronger
repair prompt, inspect whether Fal now removes flowing water, and then decide
whether production channels should use one attempt, two attempts, or a
model-specific escalation rule for stubborn misses.

### 2026-06-20: Phase 228-230 Live Repair Retry Calibration Completed

Status:

- Reran isolated `provider-acceptance` episode 002 from a clean generated
  cache using the strengthened repair prompt compiler.
- The deliberately imported source image was rejected by OpenAI vision for
  visible flowing water.
- Obify created `visual-001--repair-01` with the compiled repair prompt,
  including explicit hard negatives for flowing water, streams, currents, wet
  channels, reflective water paths, and active water.
- Fal generated a repair that OpenAI vision approved: dry streambed, exposed
  stones/cracked earth, only shallow still puddles, no flowing water, no
  readable text, and no modern objects.
- Template assignment selected the approved repair asset instead of the
  rejected source image.
- Final FFmpeg render, assembly, and audio mix completed. The final video is
  assembled at `dist/final.audio.mp4` with duration `16.341` seconds.
- Review reporting was polished: a rejected source visual no longer creates a
  publish warning when an approved selected repair resolves the same root
  visual. The original retry remains in `visual-quality-plan.json` as audit
  evidence.
- The final review now passes with only the two expected provider-acceptance
  warnings for disabled placeholder music and SFX.

Validation:

```text
live source visual: retry
live repair visual: approved
selected template image slot: visual-001--repair-01
live final review: passed with 2 expected audio placeholder warnings
focused review/repair tests: 3 passed
tests/unit/test_v2_structure.py: 117 passed
compileall src: passed
```

Decision:

- Keep the default production repair budget at one attempt for now when using
  the stronger prompt compiler. The live failure mode that previously blocked
  now resolves in one repair.
- Revisit two-attempt or model-escalation policy only after we collect more
  failed real-world cases across different visual categories.

Next phase:

```text
Phase 231-233: Production Publish Gate And Human Approval Polish
```

Make the final approval path distinguish technical pass, creative pass, and
publish approval clearly. A video can render successfully while still requiring
human creative approval before it is treated as publish-ready.

### 2026-06-20: Phase 231-233 Production Publish Gate And Human Approval Polish Completed

Status:

- Added an explicit publish-gate summary that separates:
  technical pass, final output existence, automated review pass, human creative
  approval, revision request state, and final publish approval.
- Human approval artifacts now include both legacy `publishable` and the more
  precise gate fields:
  `technical_passed`, `creative_approved`, `human_publish_approved`,
  `revision_requested`, `publish_approved`, and `publish_gate`.
- Tightened publish safety: both `approve` and `approve_with_notes` now require
  a passed automated review before an episode can become publish-approved.
  `revision_requested` remains available with a note so operators can document
  creative changes even when a video is not publishable.
- The public `obify approve` command now prints a concise publish-gate line,
  for example:
  `status=publish_approved technical=true creative=true publishable=true`.
- Verified against isolated `provider-acceptance` episode 002. The approval
  artifact records the final output, the passed automated review summary, and
  the human approval decision separately.

Validation:

```text
approval-focused tests: 3 passed
tests/unit/test_v2_structure.py: 120 passed
compileall src: passed
live approve command: publish gate printed and human-approval.json written
```

Next phase:

```text
Phase 234-236: Production Audio Providers And Publish-Ready Acceptance
```

Enable real music/SFX for the isolated provider-acceptance channel, rerun a
short episode with no placeholder audio warnings, and prove the final review
can reach a clean publish-ready state before human approval.

### 2026-06-20: Phase 234-236 Production Audio Providers And Publish-Ready Acceptance Completed

Status:

- Enabled real ElevenLabs music and SFX in the isolated `provider-acceptance`
  channel while keeping Fal image generation, ElevenLabs narration, OpenAI
  visual review, FFmpeg rendering, and audio mixing active.
- Added a clean short publish-ready acceptance fixture:
  `provider-acceptance/videos/episode-004`.
- Ran episode 004 through the full live provider pipeline:
  image generation, voiceover, music, SFX, visual review, template assignment,
  FFmpeg render, assembly, and audio mix.
- The final automated review passed with zero findings:
  `Review passed with 0 warning(s).`
- Audio mix used all expected live audio inputs:
  voiceover, music, and SFX.
- Final media was verified as H.264 video plus AAC audio at 1280x720, with
  duration `9.901016` seconds.
- Recorded human approval for the clean acceptance output. The publish gate
  reports `status=publish_approved`, `technical=true`, `creative=true`, and
  `publishable=true`.
- Hardened provider UX while testing: ElevenLabs voice/music/SFX socket read
  timeouts now become clear Obify provider errors, and `obify run` reports live
  provider failures without dumping a raw traceback.
- Kept the adversarial dry-brook repair fixture separate. It remains useful as
  a stress test because some image models still fail strict dry-streambed
  repair constraints.

Validation:

```text
live episode-004 run: completed
visual quality: approved
review: passed with 0 warning(s)
audio mix: voiceover + music + sfx
final media: h264/aac, 1280x720, 9.901016 seconds
human approval: publish_approved
tests/unit/test_v2_structure.py: 120 passed
compileall src: passed
```

Next phase:

```text
Phase 237-239: Acceptance Fixtures And Provider Reliability Runbook
```

Make the difference between clean acceptance fixtures and adversarial repair
fixtures explicit, document provider retry expectations, and add operator
guidance for rerunning transient provider failures without confusing them with
pipeline regressions.

### 2026-06-20: Phase 237-239 Acceptance Fixtures And Provider Reliability Runbook Completed

Status:

- Added `docs/35-provider-acceptance-runbook.md`.
- Linked the provider acceptance runbook from `docs/index.md` and the main V2
  production runbook.
- Documented the fixture roles clearly:
  `episode-001` baseline connectivity,
  `episode-002` adversarial repair stress,
  `episode-003` longer clean publish-ready,
  and `episode-004` short clean publish-ready.
- Added purpose comments to all provider-acceptance fixture YAML files so the
  clean publish-ready fixture and the adversarial repair fixture are not
  confused.
- Documented the live provider policy for the acceptance channel:
  Fal-routed image generation, ElevenLabs voice/music/SFX, OpenAI visual
  review, enforced quality, FFmpeg render, and audio mix.
- Documented provider-boundary behavior. Transient provider failures should
  show `run failed by provider: ...` and should be retried or inspected from
  persisted pipeline state rather than treated as pipeline regressions.
- Documented clean acceptance pass criteria: final output exists, automated
  review passes with zero warnings, visual quality is approved, audio mix is
  mixed with voice/music/SFX, and human approval records `publish_approved`.

Validation:

```text
provider acceptance docs test: 1 passed
compileall src: passed
```

Next phase:

```text
Phase 240-242: Inspect And Status Polish For Provider Acceptance
```

Make `obify inspect` summarize provider acceptance status more directly:
provider assets, visual-quality result, audio-mix inputs, review warning count,
and human publish-gate status.

### 2026-06-20: Phase 240-242 Inspect And Status Polish For Provider Acceptance Completed

Status:

- `obify inspect` now prints a one-screen provider acceptance summary from
  persisted artifacts:
  provider assets, placeholders, asset kinds, provider counts, visual-quality
  statuses, reviewer, repair count, audio-mix status, audio input kinds, review
  summary, and human publish-gate status.
- Verified against live `provider-acceptance/videos/episode-004`.
- The real inspect output now surfaces the clean acceptance proof directly:
  `provider assets: total=3 placeholders=0`,
  `visual quality: ... approved=1`,
  `audio mix: status=mixed inputs=3 kinds=music=1, sfx=1, voiceover=1`,
  `review: passed - Review passed with 0 warning(s).`,
  and `publish gate: status=publish_approved`.
- Updated the provider acceptance runbook to show the new inspect command and
  the important lines operators should expect.

Validation:

```text
inspect acceptance summary test: 1 passed
live obify inspect episode-004: provider/quality/audio/review/publish gate visible
compileall src: passed
```

Next phase:

```text
Phase 243-245: Clean Acceptance Command Bundle
```

Add a small operator-facing command or documented shortcut that runs the clean
provider acceptance fixture, inspects it, and records approval only after the
zero-warning automated review has passed.

### 2026-06-20: Phase 243-245 Clean Acceptance Command Bundle Completed

Status:

- Added `obify acceptance clean <channel>` for the isolated provider-acceptance
  channel.
- The command runs the configured clean fixture, defaulting to `episode-004`,
  with render execution and rendered assembly required.
- The command requires a passed zero-warning automated review before the bundle
  is considered successful.
- The command prints the same provider acceptance summary as inspect:
  provider assets, visual quality, audio mix, review, and publish gate.
- Added `--approve` and `--note` so operators can record
  `approve_with_notes` only after the clean acceptance gate passes.
- Polished command output so the publish gate is printed after fresh approval
  when `--approve` is used, avoiding stale approval status from a previous run.
- Updated the provider acceptance runbook with the bundled command.
- Verified the command live against `provider-acceptance/videos/episode-004`.

Validation:

```text
acceptance command tests: 2 passed
tests/unit/test_v2_structure.py: 124 passed
compileall src: passed
live obify acceptance clean --approve: passed
```

Next phase:

```text
Phase 246-248: Provider Acceptance Cleanup And Commit Readiness
```

Review the provider acceptance changes for unnecessary churn, make sure docs,
fixtures, CLI behavior, and tests are coherent, then prepare the working tree
for a clean checkpoint.

### 2026-06-20: Phase 246-248 Provider Acceptance Cleanup And Commit Readiness Completed

Status:

- Reviewed the provider acceptance surface across CLI commands, approval gate,
  live-provider timeout handling, docs, scratch fixtures, and focused tests.
- Confirmed the new clean acceptance command, inspect summary, publish gate, and
  approval behavior are represented in docs and test coverage.
- Confirmed the working tree still contains the intentional long-running V2
  migration changes; no legacy rollback or unrelated cleanup was attempted.
- `git diff --check` reported only Windows line-ending warnings and no
  whitespace errors.

Validation:

```text
tests/unit/test_v2_structure.py: 124 passed
compileall src: passed
git diff --check: passed with line-ending warnings only
```

Next phase:

```text
Phase 249-251: Production Channel Pilot Readiness
```

Move from isolated provider acceptance into a real channel pilot path. The goal
is to make one production-style channel episode run with the same clean V2
pipeline contract: configured providers, visual quality, repair, audio mix,
template direction, review, human approval, and publish-ready inspection.

### 2026-06-20: Phase 249-251 Production Channel Pilot Readiness Completed

Status:

- Added `obify pilot run <episode>` as the safe bridge from isolated provider
  acceptance into real production-style channel episodes.
- The pilot command executes render, requires rendered assembly, includes
  automated review, and requires a zero-warning review by default.
- Pilot approval is explicit: `--approve` records `approve_with_notes` only after
  the zero-warning gate passes.
- Added guarded options for real channel use:
  `--require-media-ready`, `--require-template-ready`, `--production-mode`, and
  `--allow-warnings`.
- Generalized the shared CLI runner so acceptance failures still say
  `acceptance failed`, while real pilots say `pilot failed`.
- Added the production channel pilot runbook and linked it from the docs index
  and production runbook.

Validation:

```text
tests/unit/test_v2_structure.py: 126 passed
compileall src: passed
git diff --check: passed with line-ending warnings only
obify pilot run --help: passed
```

Next phase:

```text
Phase 252-254: Real Channel Pilot Fixture And Dry Run
```

Prepare a small real-channel pilot episode under `the-footnoted`, make sure its
episode config follows the latest V2 expectations, then run the pilot command
against it with live providers only after confirming the episode should be used
for a real generation test.

### 2026-06-20: Phase 252-254 Real Channel Pilot Fixture And Dry Run Completed

Status:

- Created a small real-channel pilot fixture outside the repository at
  `content/channels/the-footnoted/videos/episode-v2-pilot`.
- Ran the pilot through live providers and used the result to catch two real
  production-readiness issues:
  - ElevenLabs SFX rejects prompts over 450 characters.
  - The creator-facing config used `generation.voiceover`, while V2 originally
    only read `generation.voice`.
- Fixed SFX prompt shaping centrally in `SoundStage` so generated SFX prompts
  fit provider limits and record truncation metadata.
- Improved ElevenLabs audio-provider HTTP errors so provider validation bodies
  are visible without exposing credentials.
- Updated generation policy parsing so `generation.voiceover` is accepted as
  the creator-facing alias for ElevenLabs voiceover config.
- Added review protection so placeholder voiceover now produces a warning,
  preventing production pilots from passing the zero-warning gate with fake
  narration.
- Resumed the pilot from the persisted checkpoint after the live command hit the
  tool timeout. The completed pilot now has:
  - FAL image asset
  - ElevenLabs voiceover
  - ElevenLabs music
  - ElevenLabs SFX
  - OpenAI visual quality approval
  - FFmpeg rendered scene and final assembly
  - audio mix with voiceover, music, and SFX
  - automated review passed with zero warnings
- The pilot remains `awaiting_human_approval`; no creative/publish approval was
  recorded automatically.

Validation:

```text
tests/unit/test_v2_structure.py: 129 passed
compileall src: passed
git diff --check: passed with line-ending warnings only
real the-footnoted pilot resume: completed
real the-footnoted inspect: review passed with 0 warnings
real audio mix: voiceover + music + sfx
```

Next phase:

```text
Phase 255-257: Pilot Review, Approval, And First Publishable Episode Path
```

Review the generated pilot output, decide whether to record human approval or
request revisions, then convert the pilot learning into the first real
publishable episode workflow for `the-footnoted`.

### 2026-06-20: Provider Cache Reuse Guard Added

Status:

- Added cache reuse protection for `AssetStage` so fresh reruns reuse existing
  non-empty cache files for images, videos, music, and SFX instead of calling
  providers again.
- Added cache reuse protection for `VoiceoverStage` so an existing cached
  voiceover file is reused and duration is measured or estimated before TTS is
  called again.
- Cached outputs are marked with `cached: true` and
  `cache_policy: reuse_existing_output` for inspection and review.
- Cached placeholder outputs remain marked as placeholders; reuse does not hide
  fake media.
- Documented the rerun behavior in the production channel pilot runbook.

Validation:

```text
tests/unit/test_v2_structure.py: 131 passed
compileall src: passed
git diff --check: passed with line-ending warnings only
```

### 2026-06-20: Phase 258-260 Media Library Selection Before Generation Completed

Status:

- Implemented the first simple `inherit_channel_existing_assets: true` behavior.
- `SceneStage` now selects existing visual media before generation when the
  inheritance flag is enabled.
- Selection order is:
  - explicit `visual_sources` / `media_sources`
  - episode `assets/stills` and `assets/video`
  - channel `assets/stills` and `assets/video`
  - generation provider when no eligible media exists
- Existing media must match scene wording through filename tokens. Unrelated
  files are ignored so generation can create a better-fit asset.
- Selected media is recorded in beat metadata with `selected_existing_media`,
  `media_library_scope`, `media_library_match_score`, and
  `media_library_match_reason`.
- V2 CLI project settings now pass the creator-facing `inputs` block into the
  pipeline so real channel config can activate the behavior.
- Documented the behavior in the production channel pilot runbook.

Validation:

```text
tests/unit/test_v2_structure.py: 135 passed
compileall src: passed
git diff --check: passed with line-ending warnings only
```

### 2026-06-26: Batch 27 Research-backed Pilot Run Gate Completed

Status:

- Added `obify pilot run <episode> --research-backed`.
- Research-backed pilot mode now blocks before provider/render spend unless a
  normalized source-grounded dossier exists for the episode.
- The mode forces `research_missing_policy: block`.
- If the episode does not explicitly declare a factual research need, the pilot
  defaults to `research_need: standard`.
- The run readiness policy is upgraded with
  `require_source_grounding: true` for that pilot.
- The preflight writes `cache/reviews/research-backed-pilot.json`.
- Codex/imagegen visuals remain normal Obify media: generate or approve them
  first, place them in episode/channel media folders, then Obify consumes them
  through `visual_sources` or `inputs.inherit_channel_existing_assets: true`.

Validation:

```text
tests/unit/test_v2_structure.py -k "pilot_run_research_backed or pilot_run_requires_zero_warning_review_by_default": 3 passed
```

Next gate:

```text
Batch 28 - Proof Episode Media Review
```

Run a longer proof episode using source-grounded research, voice timing,
reusable imagegen/imported visuals, audio mix, automated review, and creator
approval.

### 2026-06-26: Batch 28 Proof Episode Media Review Completed

Status:

- Strengthened the proof-video gate so it checks more than duration and final
  file existence.
- Added required proof artifacts for `asset-plan.json` and
  `visual-quality-plan.json`.
- Proof now fails if visual image/video assets are missing or placeholders.
- Proof now fails if voiceover timing is missing or placeholder-backed.
- Proof now fails if visual quality review is missing or unapproved.
- Proof now fails if the final audio mix did not reach `mixed`.
- Proof metadata now includes voiceover, media, visual-quality, audio-mix, and
  source-grounding summaries.
- `obify proof video <episode>` now prints those summaries and writes
  `cache/reviews/proof-video.json`.

Validation:

```text
tests/unit/test_v2_structure.py -k "proof_video": 5 passed
py_compile proof.py and commands.py: passed
```

Next gate:

```text
Batch 29 - External Proof Visual Asset For Dry Run
```

Use a manually generated proof visual, place it into the episode media folder,
and prove Obify reuses it through the existing media import/selection path. No
imagegen-specific Obify code should be added; generated images are just normal
creator/proof media.

### 2026-06-26: Batch 29 External Proof Visual Asset For Dry Run Completed

Status:

- AssetDecision now preserves media-library provenance when SceneStage already
  selected an existing media file.
- Generated a sample proof visual with Codex image generation and copied it into:
  `scratch/imagegen-proof-pack/assets/stills/elijah-dry-brook-lower-third-safe.png`.
- Kept the generated image as a normal external/creator media asset; no
  imagegen-specific provider, quality module, or CLI command is part of Obify.
- Proved the existing media path imports external proof visuals before
  generation.

Validation:

```text
tests/unit/test_v2_structure.py -k "external_proof_visual or proof_video": passed
py_compile commands.py and asset_decision_stage.py: passed
```

Next gate:

```text
Batch 30 - Real Proof Episode Assembly Dry Run
```

Create or select one source-grounded proof episode, attach the external proof
visual, run the pipeline through media selection and proof reporting, and
identify the remaining blockers before a full provider-backed render.

### 2026-06-26: Batch 30 Real Proof Episode Assembly Dry Run Completed

Status:

- Added `obify proof assembly-dry-run <episode>`.
- The command runs a no-spend proof path through planning, media selection,
  visual asset decisions, and asset import.
- The command defaults to scanning episode/channel media folders before
  generation.
- The command writes `cache/reviews/proof-assembly-dry-run.json`.
- The report separates dry-run blockers from expected full-proof blockers.
- The report includes visual media counts, visual asset decision counts,
  selected source paths, and next action.
- Proved the scratch proof fixture at `scratch/imagegen-proof-pack`.
- The dry run imported the external visual and did not generate a visual:
  `real=1 placeholder=0 imported=1 cached=0`.
- Expected full-proof blockers are now explicit:
  real 6-10 minute voiceover, visual quality review, templates, render,
  assembly, audio mix, automated review, and human approval.

Validation:

```text
tests/unit/test_v2_structure.py -k "assembly_dry_run or external_proof_visual": 3 passed
py_compile commands.py and asset_decision_stage.py: passed
scratch proof assembly dry-run: ready_for_provider_render
```

Next gate:

```text
Batch 31 - Final Proof Close-Out Decision
```

Decide whether to run the full provider-backed proof now or pause implementation.
If provider credits are available, run one real proof through produce/proof
video. If not, close V2 implementation at the no-spend proof gate and document
the remaining external-provider acceptance step.
