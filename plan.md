# Obify Motion Production Plan

## Final Goal

Obify should turn still images into publishable YouTube motion that feels alive,
cinematic, and timed to the narration, without asking creators to understand
DepthFlow internals.

The user-facing config stays simple:

```yaml
motion:
  enabled: true
  provider: depthflow # depthflow | fal
```

Everything else should be handled inside Obify:

- the Motion Director agent describes the creative camera intent
- the selected provider translates that intent into supported provider params
- depth maps are generated or reused safely
- motion clips are rendered to match voiceover-derived clip timing
- quality checks reject broken, static, warped, or unreadable motion
- FFmpeg assembly uses motion clips when they pass quality

## Product Standard

Motion is production-ready only when:

- the final video does not feel like a static slideshow
- close-ups have visible but controlled movement
- wide shots have tasteful depth and parallax
- evidence/source shots remain readable
- phone, hand, and face shots do not create duplicated edge strips
- depth maps are reused and never casually deleted
- failed motion does not silently become bad final video
- motion duration always follows voiceover/clip timing

## What We Are Keeping

- `motion.provider`
- provider adapters
- DepthFlow as the default local motion provider
- Fal as an optional image-to-video provider
- depth cache
- motion cache
- motion quality checks
- Motion Director agent intent
- provider-specific command building hidden behind provider adapters

## What We Removed Or Avoid

- visual classifiers that guess shot types outside the agent
- DepthFlow lab command/API inside production code
- recipe engines that create another hidden decision layer
- edge-safety crop experiments as a separate provider pass
- user-facing recipe names or low-level DepthFlow controls
- agent output fields that are only useful to one provider experiment
- raw provider command strings from the agent

## Target Internal Flow

```text
voice-timed clip
  -> Motion Director agent camera intent
  -> provider capability validation
  -> depth map lookup or generation
  -> provider command build
  -> motion render
  -> motion quality inspection
  -> repair or safe fallback if needed
  -> FFmpeg scene assembly
```

## Phase 1: Clean Motion Core

Status: In progress.

Purpose:
Remove the experimental DepthFlow lab/recipe/guard/edge branch and leave a
small, understandable motion core.

Implement:

- keep `src/obify/motion/providers/depthflow/provider.py`
- keep `src/obify/motion/providers/depthflow/depth.py`
- keep `src/obify/motion/providers/depthflow/depth_anything_3_worker.py`
- remove experimental lab/recipe/guard/edge modules
- remove stale tests and prompt references
- verify the core provider and motion stage still pass tests

Done when:

- source and tests contain no references to the removed experimental APIs
- DepthFlow still supports image input, optional depth map, presets/camera params,
  duration fitting, and provider reports

## Phase 2: Agent-First Motion Direction

Purpose:
Make the Motion Director responsible for creative intent while keeping provider
execution deterministic and testable.

Implement:

- Motion Director outputs camera intent, action constraints, continuity notes,
  and provider params only when those params are supplied by provider guidance
- provider capabilities tell the agent what is allowed
- validation rejects raw commands and unsupported provider fields

Done when:

- the agent behaves like a director
- the provider behaves like an engineer
- no provider-specific experiment leaks into the general prompt

## Phase 3: DepthFlow Quality Tuning

Purpose:
Improve real output quality without adding hidden abstractions.

Implement:

- tune existing DepthFlow presets in one place
- use depth maps consistently
- compare short smoke clips before changing defaults
- improve motion-quality checks for static clips, warping, duration mismatch,
  black frames, and bad dimensions

Done when:

- close-up, wide, evidence, and portrait clips all produce visible but controlled
  motion in smoke tests

## Phase 4: Render Integration

Purpose:
Make the final FFmpeg render reliably use approved motion clips.

Implement:

- confirm render stage prefers passed motion clips over raw images
- ensure failed motion clips are explicit in the render report
- keep final output under the episode `dist/` directory

Done when:

- a full episode render uses motion clips for every eligible image beat
- the report clearly says which clips used motion and which did not

## Stop Condition

Stop this motion implementation when Obify can run:

```powershell
.\.venv\Scripts\obify.exe plan "<episode>"
.\.venv\Scripts\obify.exe prepare "<episode>"
.\.venv\Scripts\obify.exe render "<episode>"
```

and produce a final FFmpeg video where:

- narration timing controls clip timing
- generated images become motion clips
- motion is visible but not messy
- bad motion is caught before final assembly
- no deleted After Effects/template/layer/depthflow-lab dead code remains in the
  active pipeline
