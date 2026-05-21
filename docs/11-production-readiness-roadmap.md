# Production Readiness Roadmap

This roadmap defines the phased work needed to take the new Obify workflow from
script-first planning to a production-ready video generation pipeline.

## Target Workflow

```text
script.md / obify.yaml / channel.yaml
        |
        v
Planning Layer
        |
        v
cache/planning/plan.json
        |
        v
Manifest Compiler
        |
        v
manifest.yaml
        |
        v
Generation Pipeline
        |
        v
assets/
        |
        v
Renderer
        |
        v
output/final.mp4
        |
        v
QA Report
```

The production system should let a user start with a simple `script.md`, apply
channel and video defaults, generate a manifest, create all required assets,
build the final MP4, and verify the output with automated QA.

## Phase 1: Project Structure

Define the official project layout and resolution rules.

```text
channel/
  channel.yaml
  inputs/
    brand/
    references/
    existing-assets/
  videos/
    episode-01/
      script.md
      obify.yaml
      manifest.yaml
      inputs/
      assets/
      cache/
      output/
```

Deliverables:

- Channel-level config support.
- Video-level config support.
- Merge order:
  `global settings -> channel.yaml -> channel inputs -> video obify.yaml -> video inputs -> manifest.yaml`.
- CLI helpers to create channel and video folders.
- Documentation showing minimal and advanced layouts.

## Phase 2: Script Format

Make `script.md` the main user-facing input.

Deliverables:

- Provider-neutral `script.md` format.
- Scene parser.
- Support for:
  - title/frontmatter
  - scene headings
  - voiceover text
  - optional visual notes
  - optional music and SFX notes
  - optional duration hints
- Validation errors that tell users exactly what is missing.

Example:

```md
---
title: Shiphrah and Puah
style: cinematic documentary
duration: 8m
---

## Scene 01: Cold Open
duration: 25s

Voiceover:
The king thought fear would be enough.

Visual:
A dark royal court, torchlight, tense atmosphere.

SFX:
Low room tone, distant footsteps.

Music:
Sparse, tense strings.
```

## Phase 3: Planning Layer

Convert `script.md` plus config into a structured production plan.

Deliverables:

- `PlanningRequest`.
- `ScenePlan`.
- `AssetPlan`.
- `AudioPlan`.
- Deterministic planner first.
- Later AI-assisted planner.
- Cached planning output in `cache/planning/plan.json`.
- Human-readable review output.

This phase answers: what should Obify create?

## Phase 4: Manifest Compiler

Compile the production plan into the existing `manifest.yaml`.

Deliverables:

- `script.md -> plan.json -> manifest.yaml`.
- Generated paths for:
  - voiceover
  - stills
  - motion
  - music
  - SFX
  - captions
  - final output
- Provider defaults applied from config.
- Existing assets respected when supplied.
- Deterministic re-runs.

This phase keeps `manifest.yaml` as the execution contract.

## Phase 5: Generation Readiness

Harden `generate all`.

Deliverables:

- Better preflight validation.
- Missing API key checks.
- Provider capability checks.
- Cost estimate before generation.
- `--max-cost` enforcement.
- Retry policy per provider.
- Resumable generation.
- Skip already-generated assets unless `--force`.
- Clearer generation summary.

This phase makes paid provider calls safer.

## Phase 6: Render Readiness

Harden final video building.

Deliverables:

- Robust FFmpeg validation.
- Predictable audio mixing.
- Voiceover, music, and SFX balancing.
- Motion/still fallback behavior.
- Duration alignment checks.
- Output metadata.
- Render summary file.
- Final MP4 validation.

This phase answers: can Obify reliably build the final video?

## Phase 7: QA Layer

Add automated checks before calling a video production-ready.

Status: implemented.

Deliverables:

- Output existence and minimum-size checks.
- Duration checks against the assembled timeline.
- Audio loudness checks for clipping and near-silence.
- Video/audio stream checks.
- Resolution, framerate, codec, pixel format, and container checks.
- Black-frame warnings.
- Manifest vs rendered-output consistency checks.
- `obify qa` command.
- QA report in `cache/qa/report.json`.

## Phase 8: Smoke Test

Create one official low-cost end-to-end smoke test.

Status: implemented.

Deliverables:

- One tiny smoke project.
- One command sequence:
  - `generate plan`
  - `generate cost`
  - `generate all`
  - `build`
  - `qa`
- Expected output documented.
- Clear warning that live smoke uses paid providers.
- Guarded `obify smoke run` command with free dry-run by default.

This confirms the full pipeline actually works.

## Phase 9: Docs And Examples

Make the workflow easy to understand.

Status: implemented.

Deliverables:

- "How Obify Works" doc.
- `script.md` examples.
- `obify.yaml` examples.
- `channel.yaml` examples.
- Provider setup guide.
- Cost guide.
- Production workflow guide.
- Updated `config/settings.example.yaml`.

## Phase 10: Production Operations

Prepare for real usage at scale.

Status: implemented.

Deliverables:

- Structured operation events in `cache/ops/events.jsonl`.
- Run IDs across generation and rendering.
- Resumable generation and rendering through existing cache/state checks.
- `obify cache clean` command.
- `obify generate report` provider usage reporting.
- Cost reporting from generation summaries.
- Tests for cache cleanup, generation reports, and run metadata.
- Error taxonomy and schema migrations remain future hardening work.

## Phase 11: QA And Render Provenance

Add release gating around the render and QA artifacts.

Status: implemented.

Deliverables:

- Render summary file with manifest hash and plan provenance.
- QA metadata derived from the current render summary.
- QA guard that blocks stale or missing render summaries by default.
- Tests for stale render and QA provenance behavior.

## Phase 12: Batch Render Provenance

Protect channel-wide rendering from stale or manual manifests.

Status: implemented.

Deliverables:

- Approved-plan provenance check before channel batch rendering.
- `--allow-unapproved-plan` escape hatch for local recovery.
- Tests for batch guard behavior.

## Phase 13: Production Status And Release Report

Make release readiness explicit.

Status: implemented.

Deliverables:

- `obify production status <video>`.
- `obify production report <video>`.
- Consolidated report in `cache/production/report.json`.
- Checks for script, plan, manifest provenance, generation, render, QA, and output.

## Phase 14: Individual Asset Generation Guards

Protect each paid asset command directly.

Status: implemented.

Deliverables:

- Approved-plan provenance check for `generate voiceover/stills/music/sfx/motion`.
- `--allow-unapproved-plan` escape hatch for manual recovery.
- Tests for blocking and explicit override behavior.

## Phase 15: Release Polish And Docs Sync

Keep the handoff current and easy to follow.

Status: in progress.

Deliverables:

- Update settings examples to match current defaults.
- Keep README and docs synchronized with the final workflow.
- Add a concise release checklist.
- Sweep stale references from examples and docs.

## Future Phase: Character Lock QA

Add output-side review for generated stills that used locked character
references. The current system gates the input side by requiring approved
reference images before paid still generation; this future phase should verify
that the generated stills actually respect those references.

Deliverables:

- Add character lock metadata into QA reports:
  - characters used per scene
  - approved references used
  - generated still/motion outputs that need review
- Add a manual review workflow such as `obify characters review <video>`.
- Store review decisions in `cache/characters/review.json`.
- Block `obify production status` when character-locked stills are unreviewed
  or rejected.
- Add a regeneration path for rejected locked stills.
- Later optional enhancement: AI-assisted visual consistency review using a
  vision model, with human approval remaining the final authority.

## Recommended Implementation Order

1. Phase 1: project and channel config structure.
2. Phase 2: `script.md` parser.
3. Phase 3: deterministic planning layer.
4. Phase 4: manifest compiler.
5. Phase 5: generation hardening.
6. Phase 6: render hardening.
7. Phase 7: QA.
8. Phase 8: smoke test.
9. Phase 9: docs and examples.
10. Phase 10: production operations.
11. Phase 11: QA and render provenance.
12. Phase 12: batch render provenance.
13. Phase 13: production status and release report.
14. Phase 14: individual asset generation guards.
15. Phase 15: release polish and docs sync.

The next implementation step is Phase 15: finish release polish, then keep the
roadmap updated as the workflow changes.
