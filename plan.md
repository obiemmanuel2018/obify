# Obify Motion-First Production Plan

## Final Goal

Obify should no longer render still images directly as flat slides.

Every still-image visual clip must become a finished motion clip before final
assembly. Voiceover timing remains the source of truth, so motion clips must fit
the exact clip durations produced from narration alignment.

The first production motion provider is Fal image-to-video. DepthFlow and other
providers can be added later through the same motion contract.

```text
input.md
  -> plan
  -> voiceover timing
  -> clip plan
  -> visual assets
  -> motion direction
  -> Fal motion render
  -> motion quality
  -> FFmpeg assembly
  -> audio mix
  -> review
```

## Product Decision

The user chooses the motion provider in `channel.yaml`.

The Motion Director does not choose providers. It creates provider-specific
creative instructions for the provider selected by the channel or episode
config.

User-facing config should stay this simple:

```yaml
motion:
  enabled: true
  provider: fal

  fal:
    model: fal-ai/kling-video/v2.1/master/image-to-video
    negative_prompt: distorted hands, extra fingers, text, watermark
```

Do not expose these as user config:

- `duration_sec`
- `min_duration_sec`
- `max_duration_sec`
- `require_motion_for_images`
- global `motion_strength`

Actual duration comes from voiceover timing and clip planning. Provider limits
belong inside provider capability code, not `channel.yaml`.

## Core Rules

1. Voiceover timing decides final visual timing.
2. Clip planning decides visual beat boundaries.
3. Still-image clips must become motion clips before assembly.
4. The configured motion provider must fit those clip boundaries.
5. Motion output is cached and reused.
6. Render assembly consumes finished clip videos, not raw still images.
7. Failed motion is a render-readiness problem, not something to silently hide.
8. Provider execution is deterministic; agent output is creative intent only.
9. Provider-specific details live behind a common motion contract.
10. The system must remain inspectable and resumable.

## Architecture

```text
src/obify/
  domain/
    motion.py

  agents/
    prompts/
      motion_director.md
    roles/
      motion_director.py

  motion/
    contracts.py
    registry.py
    validation.py
    duration.py
    quality.py
    cache.py
    providers/
      base.py
      fal.py

  pipeline/
    stages/
      prepare/
        motion_stage.py
      render/
        motion_render_stage.py
        motion_quality_stage.py
```

DepthFlow later:

```text
src/obify/motion/providers/depthflow.py
```

No pipeline redesign should be required to add it.

## Motion Contract

Provider-agnostic plan:

```json
{
  "clip_id": "clip-004",
  "asset_id": "visual-004",
  "provider": "fal",
  "start_sec": 18.2,
  "end_sec": 24.7,
  "duration_sec": 6.5,
  "motion_intent": "subtle anxious phone-checking moment",
  "params": {
    "prompt": "...",
    "negative_prompt": "...",
    "model": "fal-ai/kling-video/v2.1/master/image-to-video"
  }
}
```

Fal needs text prompts.

DepthFlow later will need camera/depth parameters, not text as the main output:

```json
{
  "clip_id": "clip-004",
  "provider": "depthflow",
  "motion_intent": "slow investigative push-in",
  "params": {
    "camera_motion": "depth_push_in",
    "subject_region": "center_right",
    "depth_strength": 0.35,
    "start_scale": 1.02,
    "end_scale": 1.14
  }
}
```

## Cache Layout

```text
cache/motion/
  plans/
    motion-plan.json
  clips/
    clip-001.motion.mp4
    clip-002.motion.mp4
  provider/
    clip-001.fal.json
  quality/
    motion-quality.json
```

Cache fingerprint must include:

- source asset id and file hash
- clip id
- clip start/end/duration
- provider
- provider model
- prompt
- negative prompt
- channel visual style
- relevant provider config

## Phase 1: Motion Domain Contracts

Add typed motion models.

Files:

```text
src/obify/domain/motion.py
src/obify/domain/__init__.py
src/obify/pipeline/state.py
src/obify/pipeline/persistence.py
```

Add:

- `MotionPlan`
- `MotionClip`
- `MotionSegment`
- `MotionProviderRequest`
- `MotionProviderResult`
- `MotionQualityReport`

Persist:

```text
cache/plans/motion-plan.json
```

Adds to Obify:

- a real motion contract
- inspectable motion state
- a stable path for providers

Done when:

- tests construct and persist/reload `MotionPlan`
- `load_state_from_plans()` rehydrates motion state
- no render behavior changes yet

## Phase 2: Motion Config Scaffold

Add user-facing motion config to channel and episode scaffolds.

Files:

```text
src/obify/app/cli/commands.py
config/settings.example.yaml
```

Scaffold config:

```yaml
motion:
  enabled: true
  provider: fal

  fal:
    model: fal-ai/kling-video/v2.1/master/image-to-video
    negative_prompt: distorted hands, extra fingers, text, watermark
```

Adds to Obify:

- simple provider selection
- no noisy duration or strength config

Done when:

- new channel scaffold contains the motion block
- existing config loading preserves the block
- README mentions motion in plain language

## Phase 3: Motion Provider Capabilities

Add internal provider capability registry.

Files:

```text
src/obify/motion/contracts.py
src/obify/motion/registry.py
src/obify/motion/providers/base.py
```

Capabilities include:

- provider id
- supports prompts
- supports negative prompts
- source asset requirements
- supported/typical durations
- whether longer clips need split/trim
- output format

User should not edit provider capabilities.

Adds to Obify:

- clean validation
- future provider extensibility

Done when:

- `provider: fal` resolves to the Fal motion provider
- unsupported provider names fail clearly

## Phase 4: Motion Director Agent Contract

Add a Motion Director role.

Files:

```text
src/obify/agents/prompts/motion_director.md
src/obify/agents/roles/motion_director.py
src/obify/agents/structured_outputs.py
src/obify/agents/providers/base.py
```

Input:

- selected provider
- provider capabilities
- clip timing
- scene narration
- visual prompt
- source asset metadata
- channel visual style

Output for Fal:

- motion intent
- prompt
- negative prompt
- camera behavior
- action constraints
- continuity notes

Adds to Obify:

- provider-aware creative motion
- prompts aligned to narration

Done when:

- fake agent can return valid Fal motion directions
- invalid directions produce repairable diagnostics
- provider is not chosen by the agent

## Phase 5: Motion Planning Stage

Add prepare-stage motion planning after assets/continuity.

Files:

```text
src/obify/pipeline/stages/prepare/motion_stage.py
src/obify/pipeline/presets.py
src/obify/pipeline/stages/__init__.py
```

Responsibilities:

- find image-based clips
- use exact clip duration from `ClipPlan`
- call Motion Director when agents are enabled
- create deterministic direction when agents are disabled
- validate request shape against provider capabilities
- persist `motion-plan.json`
- cache motion directions per clip

Adds to Obify:

- motion is planned before render
- reruns reuse motion planning
- motion intent follows voiceover-timed clips

Done when:

- `obify prepare` writes `motion-plan.json`
- every image clip has a motion request
- video clips do not require image-to-video motion

## Phase 6: Fal Motion Provider

Implement Fal image-to-video provider.

Files:

```text
src/obify/motion/providers/fal.py
src/obify/motion/registry.py
src/obify/generation/providers/fal.py
```

Responsibilities:

- receive image path
- send image, prompt, negative prompt, and model to Fal
- wait for result
- download video
- write provider report
- return motion clip path

Output:

```text
cache/motion/clips/clip-004.motion.mp4
cache/motion/provider/clip-004.fal.json
```

Adds to Obify:

- first real motion provider
- generated image-to-video clips

Done when:

- provider can run in fake/test mode
- provider has clear error messages
- provider writes auditable metadata

## Phase 7: Duration Adapter

Fit provider output to voiceover timing.

Files:

```text
src/obify/motion/duration.py
src/obify/motion/providers/fal.py
```

Rules:

- target duration comes from `ClipPlan`
- provider capabilities decide split/trim behavior
- if provider output is longer, trim to exact duration
- if target is longer than provider can produce in one request, split into segments
- final motion clip duration must match the clip duration

Adds to Obify:

- no arbitrary 5-second motion mismatch
- long narration beats remain aligned

Done when:

- tests cover trim-to-fit
- tests cover split-to-fit
- output duration is exact within tolerance

## Phase 8: Motion Render Stage

Render motion clips before assembly.

Files:

```text
src/obify/pipeline/stages/render/motion_render_stage.py
src/obify/pipeline/stages/render/render_stage.py
src/obify/renderers/ffmpeg/v2.py
```

Rule:

```text
Render assembly consumes motion clips for image-based clips.
```

Adds to Obify:

- still images are transformed before assembly
- render path becomes more production-grade

Done when:

- render uses `cache/motion/clips/*.motion.mp4`
- raw still images are not assembled directly for image clips
- video assets can still pass through as source video clips

## Phase 9: Motion Quality Gate

Validate motion outputs.

Files:

```text
src/obify/motion/quality.py
src/obify/pipeline/stages/render/motion_quality_stage.py
```

Checks:

- output exists
- video has frames
- video is not black
- duration matches expected clip duration
- resolution is acceptable
- provider report is present

Adds to Obify:

- bad motion does not enter final assembly
- failure is visible and actionable

Done when:

- motion quality report is persisted
- render blocks on failed motion quality
- inspect shows motion readiness

## Phase 10: Cache And Resume Hardening

Make motion generation safe to rerun.

Files:

```text
src/obify/motion/cache.py
src/obify/pipeline/resume.py
src/obify/pipeline/stage_cache.py
```

Adds:

- per-clip motion cache
- provider request fingerprint
- resume from failed motion render
- no duplicated Fal calls when output already exists and fingerprint matches

Done when:

- rerender does not regenerate existing valid motion clips
- failed motion resumes only missing/failed clips
- inspect reports reused/rendered/failed counts

## Phase 11: CLI And Inspect UX

Update command output.

`obify prepare`:

```text
motion: planned 31 clip(s), provider=fal
```

`obify render`:

```text
motion render: 31 clip(s), 28 reused, 3 rendered
```

`obify inspect`:

```text
motion: provider=fal clips=31 ready=31 failed=0
```

Adds to Obify:

- clear user feedback
- no mystery long-running motion calls

Done when:

- inspect summarizes motion state
- progress UI shows motion stages cleanly
- next-step guidance is clear on failure

## Phase 12: Real Episode Smoke Test

Use a real episode and the Fal provider.

Success criteria:

- `obify plan <episode>` completes
- `obify prepare <episode>` writes motion plan
- `obify render <episode>` creates motion clips
- final MP4 uses motion clips
- visual timing follows voiceover timing
- rerender reuses motion clips
- inspect reports motion readiness

This phase proves Obify has moved from slideshow-style image rendering to a
motion-first production engine.

## Later: DepthFlow Provider

DepthFlow should be added only after the Fal provider path is stable.

DepthFlow should use the same motion contract, but provider params will be
camera/depth controls rather than text prompts.

No pipeline redesign should be needed.

## Stop Condition

Stop this motion implementation when:

- every image-based clip has a motion plan
- Fal can render motion clips from generated/reused images
- motion clips fit voiceover-derived durations
- final assembly uses motion clips
- motion cache works
- inspect clearly reports motion status
- tests prove plan, prepare, render, cache, and quality behavior

At that point, Obify has the core motion architecture needed for premium
YouTube production.
