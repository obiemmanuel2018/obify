# Obify Development Pipeline Implementation Plan

This document captures the agreed plan for replacing the current broad story-development flow with a full studio-style development chain. The default development process should run all stages. There is no separate fast mode for now.

## Goal

Build a production-grade development pipeline that can turn any `story.md` source into a validated Obify `script.md`, whether the input is a narrative story, advert brief, education topic, documentary concept, music video idea, product demo, testimonial, social short, or other production brief.

The pipeline should improve weak briefs into production-ready concepts while preserving source truth, respecting locked constraints, and avoiding unsupported factual invention.

## Core Principle

Agents make creative and editorial decisions.

Deterministic code enforces correctness:

- schema validity
- scene IDs
- duration math
- locked constraints
- budget limits
- timing reconciliation
- manifest compatibility
- render readiness
- final validation

## Official Development Stages

1. Development Intake
2. Concept Development
3. Creative Treatment
4. Standards & Truth Review
5. Story / Content Outline
6. Scriptwriting
7. Character & Continuity Design
8. Art Direction
9. Cinematography & Editorial Grammar
10. Voice Casting & Timing
11. Sound Design
12. Production Planning
13. Script Assembly
14. Script Doctor / Final Review

## Stage Responsibilities

### 1. Development Intake

Reads `story.md`, frontmatter, project config, channel defaults, and user constraints.

Outputs source classification and normalized constraints:

- source type
- audience
- tone
- platform
- requested duration
- duration policy
- user constraints
- source facts
- non-negotiables
- missing information
- source risks

### 2. Concept Development

Turns weak briefs into usable production concepts.

Allowed:

- strengthen premise
- propose creative angles
- choose a compelling angle
- define assumptions
- identify missing details
- add structure where source is thin

Not allowed:

- invent factual claims
- invent prices
- invent statistics
- invent testimonials
- invent historical facts
- invent product capabilities

### 3. Creative Treatment

Chooses the best production format and creative direction.

Examples:

- cinematic narrative
- documentary segment
- education lesson
- product advert
- social short
- music video
- tutorial
- explainer
- brand film
- testimonial

Also defines:

- visual language
- narration strategy
- pacing strategy
- audience promise
- motifs
- recommended duration
- duration risks

### 4. Standards & Truth Review

Protects factual, theological, historical, educational, product, brand, legal, medical, and financial integrity.

Outputs:

- approved claims
- risky claims
- unsupported claims
- required disclaimers or review notes
- source-preservation rules
- invention boundaries

### 5. Story / Content Outline

Builds the structure appropriate to the source type.

For stories:

- hook
- setup
- escalation
- turning point
- payoff

For adverts:

- hook
- problem
- product
- proof
- CTA

For education:

- concept intro
- explanation
- example
- reinforcement
- recap

For music:

- sections
- mood shifts
- motifs
- visual progression

### 6. Scriptwriting

Writes the scene-level script.

Outputs:

- scene IDs
- scene titles
- scene purpose
- voiceover
- audio intent
- rough duration hints
- notes

### 7. Character & Continuity Design

Defines recurring production identities.

This includes:

- people
- brand mascots
- recurring objects
- recurring locations
- wardrobe
- props
- era/culture rules
- visual continuity rules
- character reference prompts
- scene-to-character mapping

### 8. Art Direction

Defines what appears on screen.

Outputs:

- visual prompts
- visual clips
- subject/action/environment
- composition
- lighting
- color mood
- visual motifs
- continuity-aware image direction
- motion candidates when needed

### 9. Cinematography & Editorial Grammar

Defines how the visuals move and cut.

Outputs:

- per-still Ken Burns choice
- `hold`, zoom, pan, settle, or dramatic movement choices
- `fit: cover` or `fit: contain`
- scene transition style
- transition duration recommendations
- editorial rhythm
- movement reasons

This stage should map to existing render concepts in `src/obify/core/models.py`, including:

- `KenBurns`
- `TransitionIn`
- `StillVisual.ken_burns`
- `StillVisual.fit`
- `Scene.transition_in`
- `OutputSettings.default_ken_burns`
- `OutputSettings.transition_dur_sec`
- `OutputSettings.ken_burns_quality`

### 10. Voice Casting & Timing

Uses selected voice settings to estimate speech timing and align visual cuts to voiceover.

First implementation:

- estimate scene duration from narration
- assign visual anchors
- assign beat indexes
- estimate visual clip duration
- flag likely drift

Later implementation:

- use ElevenLabs text-to-speech timestamps where available
- use forced alignment or Whisper after voiceover generation
- reconcile exact generated voiceover timestamps into final timing

Important rule:

The agent chooses beat placement. Deterministic timing code calculates exact seconds.

### 11. Sound Design

Designs the sound world.

Outputs:

- music arcs
- ambience
- silence
- SFX candidates
- ducking intent
- cue purpose
- emotional audio rhythm

### 12. Production Planning

Applies production feasibility and budget decisions.

Outputs:

- final motion selections
- final music selections
- final SFX selections
- visual priority ranking
- generation budget compliance
- production warnings

### 13. Script Assembly

Merges all prior artifacts into the current Obify development contract.

Outputs:

- `DevelopedScript`
- renderable `script.md`
- character registry input where relevant

This must preserve compatibility with:

- `StoryDevelopmentService.develop()`
- `DevelopedScript`
- `render_developed_script()`
- `validate_developed_script()`
- `validate_rendered_script()`
- `obify script develop story.md`

### 14. Script Doctor / Final Review

Final critique, validation, and repair stage.

Checks:

- source preservation
- unsupported invention
- weak pacing
- missing visuals
- generic prompts
- character inconsistency
- overused Ken Burns patterns
- missing timing anchors
- budget violations
- locked duration violations
- rendered script validity
- production readiness

## Duration Policy

Target duration should be a production constraint, not a prison.

Use three concepts:

- `requested_duration`: what the user supplied
- `recommended_duration`: what Obify believes best serves production quality
- `locked_duration`: exact runtime only when explicitly locked

Default behavior:

```yaml
target_duration: 60s
```

This is a soft target. Obify should try to honor it but can recommend and use a better runtime when quality requires it.

Locked behavior:

```yaml
target_duration: 60s
duration_policy: locked
```

This means the pipeline must fit the production to 60 seconds.

If no duration is supplied, Obify infers one from:

- source type
- platform
- audience
- concept density
- production goal
- narration style

Duration ownership:

- Development Intake extracts requested duration and policy.
- Concept Development checks feasibility.
- Creative Treatment recommends duration and explains tradeoffs.
- Story / Content Outline shapes structure around selected duration.
- Scriptwriting writes duration-aware scenes.
- Voice Casting & Timing estimates actual speech duration.
- Script Doctor / Final Review verifies the final result is not rushed, padded, or violating locked constraints.

## Code Structure

Create:

```text
src/obify/planning/development/chain/
  __init__.py
  models.py
  artifacts.py
  runner.py
  prompts.py
  stages/
    __init__.py
    development_intake.py
    concept_development.py
    creative_treatment.py
    standards_truth_review.py
    content_outline.py
    scriptwriting.py
    character_continuity_design.py
    art_direction.py
    cinematography_editorial_grammar.py
    voice_casting_timing.py
    sound_design.py
    production_planning.py
    script_assembly.py
    script_doctor_review.py
```

## Runtime Artifacts

Write every stage output to `cache/development/`:

```text
01-development-intake.json
02-concept-development.json
03-creative-treatment.json
04-standards-truth-review.json
05-content-outline.json
06-scriptwriting.json
07-character-continuity-design.json
08-art-direction.json
09-cinematography-editorial-grammar.json
10-voice-casting-timing.json
11-sound-design.json
12-production-planning.json
13-script-assembly.json
14-script-doctor-review.json
development.input.json
development.raw.json
development.error.json
```

## Model Work

Add strict intermediate models for:

- DevelopmentIntake
- ConceptDevelopment
- CreativeTreatment
- StandardsTruthReview
- ContentOutline
- ScriptwritingDraft
- CharacterContinuityDesign
- ArtDirection
- CinematographyEditorialGrammar
- VoiceCastingTiming
- SoundDesign
- ProductionPlanning
- ScriptAssembly
- ScriptDoctorReview

Models must be JSON-serializable and reject malformed output early.

## Visual Grammar Data Flow

Extend development/script/planning models so visual grammar decisions can reach the manifest and renderer.

Likely additions:

- `VisualClip.ken_burns`
- `VisualClip.fit`
- `VisualClip.movement_reason`
- `DevelopedScene.transition_in`
- `ScriptVisualClip.ken_burns`
- `ScriptVisualClip.fit`
- `ScriptScene.transition_in`
- `PlannedVisualClip.ken_burns`
- `PlannedVisualClip.fit`
- `ScenePlan.transition_in`

Then update:

- development renderer
- development parser/schema/validator
- script parser
- script validation
- planner
- compiler
- manifest model if needed
- assembler
- tests

Goal:

The Cinematography & Editorial Grammar stage must be able to control `StillVisual.ken_burns`, `StillVisual.fit`, and `Scene.transition_in` in the final render path.

## Voice Timing Data Flow

First version should not require live ElevenLabs calibration.

Implement:

- anchors
- beat indexes
- estimated durations
- selected voice profile metadata
- timing risk notes

Later, after voiceover generation:

- use ElevenLabs timestamps where available
- use forced alignment or Whisper fallback
- update timing cache
- reconcile visual durations exactly to measured voiceover

Existing useful code:

- `src/obify/core/sentence_timing.py`
- `src/obify/core/transcription.py`
- `src/obify/core/assembler.py`
- `src/obify/generation/voiceover/builder.py`
- `src/obify/generation/timing.py`

## Chain Runner

`runner.py` should orchestrate the typed flow:

```text
StoryDevelopmentRequest
-> Development Intake
-> Concept Development
-> Creative Treatment
-> Standards & Truth Review
-> Story / Content Outline
-> Scriptwriting
-> Character & Continuity Design
-> Art Direction
-> Cinematography & Editorial Grammar
-> Voice Casting & Timing
-> Sound Design
-> Production Planning
-> Script Assembly
-> Script Doctor / Final Review
-> DevelopedScript
```

Each stage receives a typed context and returns a typed artifact.

Every stage output should be persisted before the next stage runs.

## Provider Strategy

Keep the existing provider adapter concept, but make each stage prompt isolated.

Each stage should have:

- system prompt
- input payload builder
- output schema
- parser
- validator
- repair instruction

Do not ask one prompt to solve the whole production.

## Public API Compatibility

Do not break existing user-facing commands.

Keep:

```text
obify script develop story.md
```

Keep:

```python
StoryDevelopmentService.develop(request) -> DevelopedScript
```

Internally, `StoryDevelopmentService.develop()` should call the new chain runner and return the final `DevelopedScript`.

## QA and Repair

QA should first use deterministic checks:

- `validate_developed_script()`
- `validate_rendered_script()`
- budget validation
- schema validation
- visual grammar validation
- duration policy validation
- timing anchor validation

Then use Script Doctor / Final Review for creative critique and repair guidance.

Repairs should prefer rerunning the failed stage and downstream dependent stages, not restarting the whole pipeline when avoidable.

## Implementation Phases

## Implementation Progress

### Phase 1 Status

Completed.

Implemented:

- chain package skeleton
- stage artifact writer
- deterministic first-pass outputs for all 14 studio stages
- default `StoryDevelopmentService` path through the chain when no provider is injected
- final `DevelopedScript` assembly using the existing conservative script builder
- validation of the assembled script before return
- regression test confirming all 14 artifacts are written

Decision:

- `develop_story()` stays as the low-level deterministic fallback for tests, smoke checks, and simple local drafting.
- `StoryDevelopmentService.develop()` is the default studio-chain entry point.

### Phase 2 Status

Completed.

Implemented:

- chain output renders through `render_developed_script()`
- chain output validates as rendered `script.md`
- service-level source-to-script compatibility test
- CLI-level `obify script develop story.md` compatibility test
- stage progress events passed into the existing CLI loader
- artifact read helper for downstream inspection

Next phase:

- Phase 3: Visual Grammar Support

### Phase 3 Status

Completed.

Implemented:

- development models carry scene-level visual grammar and clip-level visual grammar
- `render_developed_script()` writes Ken Burns, fit, transition, and clip movement metadata
- script parser and validation preserve and validate visual grammar
- planner models and plan JSON preserve visual grammar
- compiler writes Ken Burns, fit, and scene transitions into manifest data
- manifest and assembler support generated still clip Ken Burns and fit
- default chain applies cinematography/editorial grammar during script assembly
- tests cover development render/parse, planning propagation, and manifest propagation

Next phase:

- Phase 4: Voice Timing Support

### Phase 4 Status

Completed.

Implemented:

- explicit estimated voiceover duration fields
- voice profile metadata fields
- timing risk metadata fields
- development renderer output for timing metadata
- script parser and validation for timing metadata
- planner model and plan JSON propagation for timing metadata
- default chain Voice Casting & Timing stage writes scene estimates
- Script Assembly applies timing estimates to `DevelopedScene`
- tests for rendered script timing metadata, planning propagation, and beat-index duration inference

Next phase:

- Phase 5: Real Stage Prompts

### Phase 5 Status

Completed.

Implemented:

- stage-agent prompt package for the development chain
- dedicated high-level prompt contract for all 14 studio stages
- stage-specific role, objective, rules, and expected JSON data contracts
- generic stage-agent input builder with story, settings, and prior artifacts
- generic stage-agent response parser and validation for `stage`, `summary`, and `data`
- selective agent-backed stage execution through `stage_provider` and `agentic_stages`
- deterministic fallback remains the default for offline tests and no-provider runs
- first agent-backed execution path tested with Development Intake and Concept Development

Important design decision:

- Script Assembly remains the deterministic compatibility merger that produces `DevelopedScript`; upstream stages can be agentic, but assembly must preserve the Obify contract.

Next phase:

- Phase 6: QA and Repair

### Phase 6 Status

Completed.

Implemented:

- deterministic chain QA report
- persisted `development.qa.json`
- QA data included in `development.raw.json`
- failure path persists `development.error.json` with QA details
- Script Doctor / Final Review consumes deterministic QA
- final chain gate blocks invalid or doctor-failed scripts before return
- deterministic repair attempt hook using budget normalization
- returned `DevelopedScript.quality_check` includes `chain_qa`
- tests for QA artifact persistence and Script Doctor blocking behavior

Next phase:

- Phase 7: Post-Voiceover Timing Reconciliation

### Phase 1: Skeleton Chain

- Add chain package.
- Add artifact writer/reader.
- Add intermediate models.
- Add deterministic fake stage outputs.
- Make full chain write all 14 artifacts.
- Return a valid `DevelopedScript`.
- Keep old public service contract.

### Phase 2: Script Compatibility

- Wire chain output into `render_developed_script()`.
- Validate rendered `script.md`.
- Add tests for source-to-script chain.
- Preserve current command behavior.

### Phase 3: Visual Grammar Support

- Extend development models.
- Extend script models/parser.
- Extend planner models.
- Extend compiler.
- Ensure Ken Burns, fit, and scene transitions reach manifest/render path.
- Add tests for visual grammar propagation.

### Phase 4: Voice Timing Support

- Add timing model fields.
- Generate anchors and beat indexes.
- Estimate visual durations.
- Validate timing anchors.
- Integrate existing sentence timing behavior.
- Add tests for timing plan and visual duration inference.

### Phase 5: Real Stage Prompts

- Replace fake stages one at a time.
- Start with Development Intake and Concept Development.
- Then add Creative Treatment and Content Outline.
- Then add Scriptwriting.
- Then add Art Direction, Visual Grammar, Timing, Sound, and Production Planning.
- Keep each stage independently testable.

### Phase 6: QA and Repair

- Add Script Doctor / Final Review output.
- Add deterministic QA report.
- Add repair loop.
- Persist raw attempts and errors.
- Add integration test from `story.md` to valid `script.md`.

### Phase 7: Post-Voiceover Timing Reconciliation

Status: Completed.

Implemented:

- voiceover timing cache reconciliation helper
- render readiness warning when voiceover timing cache is missing
- render readiness error when cached voiceover duration drifts from measured scene duration
- render readiness acceptance when cache matches measured voiceover duration
- direct tests for stale cache detection
- existing generation planner continues to use measured voiceover timing for motion/music/SFX planning

Current phase plan status:

- All implementation phases in this plan are completed.
- Provider-specific ElevenLabs timestamp ingestion remains a future enhancement; current reconciliation uses measured generated voiceover durations plus the existing Whisper-based visual timing fallback.

- Use generated voiceover duration cache.
- Add optional ElevenLabs timestamp alignment.
- Add forced alignment or Whisper fallback.
- Reconcile visual durations to measured voiceover.
- Ensure render readiness catches drift.

## First Milestone

The first milestone is complete when:

- `obify script develop story.md` runs through the new chain.
- all 14 artifacts are written.
- the final `DevelopedScript` renders to valid `script.md`.
- existing validation passes.
- no live provider call is required for tests.
- existing public interfaces remain compatible.
