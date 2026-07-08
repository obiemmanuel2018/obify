# Obify DepthFlow Motion Integration Plan

## Final Goal

Obify should produce polished FFmpeg videos where still images are not flat
slides. Every image-based visual beat should become a voiceover-timed motion
clip before final assembly.

DepthFlow is the default motion provider because it is local, cost-controlled,
repeatable, and fits Obify's documentary/explainer production style. Fal remains
an optional premium provider for image-to-video shots that need richer generated
movement.

```text
input.md
  -> plan
  -> voiceover
  -> timing
  -> clip planning
  -> visual assets
  -> motion direction
  -> DepthFlow motion render
  -> motion quality
  -> FFmpeg assembly
  -> audio mix
  -> review
```

## Product Decision

Default channel config:

```yaml
motion:
  enabled: true
  provider: depthflow # depthflow | fal
  keep_provider_raw: false

  depthflow:
    exe: null # auto-detects depthflow on PATH or ~/.local/bin/depthflow.exe
    preset: cinematic_push
    estimator: depth_anything_v2 # depth_anything_v2 | depth_anything_v3
    fps: 30
    width: 1920
    height: 1080
    ssaa: 1.5
    depth_anything_v3:
      python: null # Python env with depth-anything-3 installed
      model: depth-anything/DA3MONO-LARGE
      device: auto # auto | cuda | cpu
      timeout_sec: 1800

  fal:
    model: fal-ai/kling-video/v2.1/master/image-to-video
    negative_prompt: distorted hands, extra fingers, text, watermark
```

Keep user config simple. Do not expose provider internals unless creators truly
need them. Voiceover timing decides clip duration; provider code fits the output
to that duration.

## Why DepthFlow First

DepthFlow gives Obify:

- local motion rendering without per-clip API cost
- no cloud credit blocker for long videos
- repeatable camera movement for consistent channel style
- good documentary motion from single generated images
- easier cache/retry behavior than remote video generation
- a clean bridge to future depth estimators

DepthFlow does not replace Fal. It becomes the everyday production engine. Fal
is still useful for premium movement, living scenes, and shots where 2.5D
parallax is not enough.

## Provider Roles

```text
depthflow
  Default. Local 2.5D camera motion from still images.
  Best for: documentary, psychology, history, finance, explainer, source-card
  scenes, cinematic push-ins, pull-backs, parallax reveals.

fal
  Optional cloud image-to-video.
  Best for: emotional character movement, environmental animation, action,
  atmospheric loops, shots where actual object motion is needed.
```

The Motion Director does not choose the provider. It receives the selected
provider and writes creative motion intent for that provider.

## Core Rules

1. Voiceover timing remains the source of truth.
2. Clip planning decides the visual beat boundaries.
3. Image clips become motion clips before assembly.
4. DepthFlow is the default provider for new channels and episodes.
5. Fal is optional and must use the same motion contract.
6. Provider-specific execution details live behind provider adapters.
7. Motion output is cached by source asset, timing, provider, and params.
8. Failed motion blocks render readiness when motion is required.
9. Final assembly consumes motion clips, not raw still images.
10. The pipeline must remain inspectable, resumable, and testable.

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
      depthflow.py
      fal.py

  pipeline/
    stages/
      prepare/
        motion_stage.py
      render/
        motion_render_stage.py
        motion_quality_stage.py
```

No pipeline rewrite should be needed. DepthFlow is a provider implementation
inside the existing motion system.

## Motion Contract

Provider-agnostic request:

```json
{
  "clip_id": "clip-004",
  "asset_id": "visual-004",
  "provider": "depthflow",
  "start_sec": 18.2,
  "end_sec": 24.7,
  "duration_sec": 6.5,
  "motion_intent": "slow investigative push-in toward the phone",
  "params": {
    "preset": "cinematic_push",
    "camera": {
      "zoom_start": 1.0,
      "zoom_end": 1.12,
      "offset_x": 0.03,
      "offset_y": -0.02,
      "steady": 0.75,
      "focus": "subject"
    },
    "render": {
      "fps": 30,
      "width": 1920,
      "height": 1080,
      "ssaa": 1.5
    }
  }
}
```

Fal request remains prompt-based:

```json
{
  "clip_id": "clip-004",
  "asset_id": "visual-004",
  "provider": "fal",
  "duration_sec": 6.5,
  "motion_intent": "anxious phone-checking moment",
  "params": {
    "model": "fal-ai/kling-video/v2.1/master/image-to-video",
    "prompt": "Subtle handheld push-in...",
    "negative_prompt": "distorted hands, extra fingers, text, watermark"
  }
}
```

## Cache Layout

```text
cache/motion/
  clips/
    clip-001.motion.mp4
    clip-002.motion.mp4
  provider/
    clip-001.depthflow.json
    clip-002.fal.json
  quality/
    motion-quality.json
```

Cache fingerprint must include:

- source image file hash
- clip id
- clip duration
- provider
- provider config
- motion params
- visual style
- renderer version

## Phase 1: Update The Motion Plan

Rewrite the motion roadmap so DepthFlow is the default provider and Fal is the
optional premium provider.

Files:

```text
plan.md
```

Adds to Obify:

- a clear final direction
- no confusion about Fal being the only motion path
- a phased DepthFlow implementation target

Done when:

- `plan.md` names DepthFlow as default
- future phases describe exact files and outcomes

Status: done.

## Phase 2: DepthFlow Provider Capability

Add DepthFlow to the internal provider registry.

Files:

```text
src/obify/motion/contracts.py
src/obify/motion/registry.py
tests/unit/test_v2_structure.py
```

Capabilities:

- provider id: `depthflow`
- source kind: image
- supports prompts: false
- supports negative prompts: false
- supports local rendering: true
- supports exact duration through FFmpeg duration adapter
- output format: mp4
- suitable for long clips through local render + trim/fill

Adds to Obify:

- `motion.provider: depthflow` becomes valid
- config validation understands local motion
- provider capabilities can be supplied to Motion Director

Done when:

- `available_motion_provider_ids()` returns `depthflow` and `fal`
- invalid providers still fail clearly
- tests prove depthflow capabilities resolve

Status: done.

## Phase 3: Default Scaffold Config

Make DepthFlow the default in channel and episode scaffolds.

Files:

```text
src/obify/app/cli/commands.py
config/settings.example.yaml
tests/unit/test_v2_structure.py
```

New scaffold:

```yaml
motion:
  enabled: true
  provider: depthflow # depthflow | fal

  depthflow:
    preset: cinematic_push
    estimator: depth_anything_v2
    fps: 30
    width: 1920
    height: 1080
    ssaa: 1.5

  fal:
    model: fal-ai/kling-video/v2.1/master/image-to-video
    negative_prompt: distorted hands, extra fingers, text, watermark
```

Adds to Obify:

- new users get local motion by default
- Fal remains available without being the default cost path

Done when:

- `obify init channel ...` writes DepthFlow default config
- README text explains DepthFlow simply
- existing channels can still set `provider: fal`

Status: done.

## Phase 4: DepthFlow Motion Director Output

Teach Motion Director to produce provider-neutral creative intent plus
DepthFlow camera params when the selected provider is DepthFlow.

Files:

```text
src/obify/agents/prompts/motion_director.md
src/obify/agents/structured_outputs.py
src/obify/agents/roles/motion_director.py
src/obify/motion/validation.py
```

DepthFlow output should include:

- `motion_intent`
- `camera_behavior`
- `provider_params.preset`
- `provider_params.camera.zoom_start`
- `provider_params.camera.zoom_end`
- `provider_params.camera.offset_x`
- `provider_params.camera.offset_y`
- `provider_params.camera.steady`
- `provider_params.camera.focus`

Do not put DepthFlow CLI flags inside the prompt. Provider adapters translate
structured params into execution details.

Adds to Obify:

- creative camera movement without fragile prompt hacks
- clean support for different provider param shapes

Done when:

- fake Motion Director can return valid DepthFlow params
- validation rejects unsafe or unknown camera values
- Fal output still works

Status: done.

## Phase 5: DepthFlow Command Builder

Create a local provider wrapper that can build a DepthFlow render job without
executing it in tests.

Files:

```text
src/obify/motion/providers/depthflow.py
tests/unit/test_v2_structure.py
```

Responsibilities:

- accept `MotionProviderRequest`
- resolve source image path
- resolve output path
- create provider report path
- build a deterministic DepthFlow command or Python invocation
- support injectable command runner for tests
- fail clearly when DepthFlow is missing

Adds to Obify:

- first local motion provider boundary
- no hard dependency on live DepthFlow in unit tests

Done when:

- tests verify command construction
- missing executable error is clear
- provider report is written

Status: done.

## Phase 6: DepthFlow Render Execution

Make DepthFlow actually render local motion clips.

Files:

```text
src/obify/motion/providers/depthflow.py
src/obify/motion/duration.py
```

Responsibilities:

- render temporary raw DepthFlow output
- fit final output to exact voiceover-derived duration
- write final clip to `cache/motion/clips/*.motion.mp4`
- write `cache/motion/provider/*.depthflow.json`
- capture command, params, elapsed time, and output metadata

Adds to Obify:

- local image-to-motion generation
- no Fal credits needed for everyday production

Done when:

- live DepthFlow smoke can create one MP4
- output duration matches expected duration within tolerance
- provider report is inspectable

Status: done for provider execution boundary and duration-fit behavior. Full
episode/live smoke remains Phase 10 after render-stage wiring.

## Phase 7: Motion Render Stage Integration

Register DepthFlow as a real provider in render execution.

Files:

```text
src/obify/pipeline/stages/render/motion_render_stage.py
src/obify/motion/providers/__init__.py
src/obify/motion/registry.py
```

Adds to Obify:

- `obify render` can execute DepthFlow clips
- render cache works for DepthFlow and Fal

Done when:

- render stage picks DepthFlow when configured
- rerender reuses valid DepthFlow clips
- failed DepthFlow jobs resume only missing clips

Status: done. `MotionRenderStage` now registers DepthFlow beside Fal through
the same provider map, reads `motion.depthflow.exe`,
`motion.keep_provider_raw`, and `motion.depthflow.timeout_sec`, and keeps the
existing motion cache/reuse path shared across providers.

## Phase 8: DepthFlow Quality Policy

Use existing motion quality checks and add DepthFlow-specific diagnostics.

Files:

```text
src/obify/motion/quality.py
src/obify/pipeline/stages/render/motion_quality_stage.py
```

Checks:

- file exists
- video has frames
- not black
- duration matches target
- resolution matches config
- provider report exists
- DepthFlow command exited successfully

Adds to Obify:

- bad local renders cannot silently enter final videos
- creator gets useful failure messages

Done when:

- inspect reports DepthFlow readiness
- quality failure explains what broke

Status: done. Motion quality now reads provider reports, records a compact
provider-report summary, detects failed provider commands, checks report
duration against expected clip timing, and adds DepthFlow diagnostics for
missing command data, raw output, and duration-fit metadata.

## Phase 9: CLI And Inspect UX

Make command output clear for local motion.

Files:

```text
src/obify/app/cli/commands.py
src/obify/pipeline/progress.py
```

Expected UX:

```text
motion: provider=depthflow clips=24 planned
motion render: 24 clip(s), 22 reused, 2 rendered
motion quality: passed 24/24
```

Adds to Obify:

- users understand that local motion is being used
- no confusion with Fal credits or cloud video

Done when:

- `prepare`, `render`, `inspect`, and `review` summarize DepthFlow cleanly

Status: done. Prepare and render command summaries now show motion provider,
engine type, clip counts, cache reuse, render failures, and quality status.
Inspect/review summaries now report motion outputs, local/cloud engine, and
motion quality issue counts.

## Phase 10: Local Episode Smoke

Run one real episode with DepthFlow.

Commands:

```text
obify plan <episode>
obify prepare <episode>
obify render <episode>
obify inspect <episode>
obify review <episode>
```

Success criteria:

- plan completes
- prepare writes DepthFlow motion requests
- render creates local motion clips
- final video uses those motion clips
- rerender reuses cached clips
- inspect reports ready motion

Adds to Obify:

- proof that DepthFlow is now the default motion engine

## Phase 11: DepthFlow Presets

Add Obify-owned camera presets so channels get consistent style without tuning
numbers.

Preset examples:

```text
cinematic_push
slow_reveal
investigative_dolly
documentary_pullback
tense_micro_drift
portrait_parallax
source_card_hold
```

Files:

```text
src/obify/motion/providers/depthflow.py
src/obify/motion/presets.py
tests/unit/test_v2_structure.py
```

Adds to Obify:

- professional style consistency
- safer camera params
- easier channel branding

Done when:

- preset names map to validated camera params
- Motion Director can select from allowed preset names

## Phase 12: Depth Estimator Upgrade Path

Keep Depth Anything v2 as the default estimator first. Add Depth Anything 3 as
an opt-in depth-map provider after the DepthFlow provider is stable.

Reason:

- DepthFlow currently has clearer support around Depth Anything v2.
- Depth Anything 3 is promising, but should be treated as a backend upgrade,
  not the first integration risk.

Config:

```yaml
motion:
  depthflow:
    estimator: depth_anything_v3
    depth_anything_v3:
      python: C:/path/to/python-with-depth-anything-3.exe
      model: depth-anything/DA3MONO-LARGE
      device: auto
      timeout_sec: 1800
```

Adds to Obify:

- better depth maps when the integration is stable
- improved parallax for complex scenes
- cached per-clip depth maps under `cache/motion/depth`
- a clean handoff into DepthFlow through `--depth`

Status: first bridge implemented. `DepthMapStage` generates/reuses DA3 depth
maps when `motion.depthflow.estimator: depth_anything_v3`, stores the depth map
path in each motion request, and DepthFlow consumes that depth map with
`--depth`. Channel and episode scaffolds expose the DA3 runtime settings while
keeping Depth Anything v2 as the default.

Remaining DA3 work:

- install or select a Python runtime that has `depth-anything-3` and GPU deps
- run a real DA3 render smoke on an episode
- compare DA2 vs DA3 motion output visually before switching defaults

## Stop Condition

Stop the DepthFlow implementation when:

- DepthFlow is the default scaffold provider
- DepthFlow capabilities resolve in registry
- Motion Director can produce DepthFlow camera plans
- DepthFlow provider can render local MP4 clips
- output duration matches voiceover timing
- motion cache works
- optional DA3 depth maps feed DepthFlow through cached `--depth` inputs
- motion quality blocks bad clips
- final FFmpeg assembly uses motion clips
- inspect reports DepthFlow readiness
- tests cover config, planning, rendering, cache, and quality

At that point, Obify has a robust local motion engine for publishable YouTube
production, with Fal still available for premium generated video shots.
