# Obify Production Runbook

Obify supports one V2 production pipeline. The creator flow remains:

```text
idea → plan → prepare → render → review
```

The default graph exposes 11 durable milestones:

```text
plan_foundation → story → plan_validation
→ voiceover → timing → visual
→ character_continuity → assets → render → finalize → review
```

Internal work such as script repair, source-grounding repair, character-reference generation, asset decisions, motion, assembly, audio mixing, and subtitle writing is checkpointed inside those milestones. A failed milestone resumes from its first incomplete internal contract and reuses completed provider work.

## Command boundaries

```text
obify plan
  plan_foundation → story → plan_validation

obify prepare
  voiceover → timing → visual
  → character_continuity → assets

obify render
  render → finalize

obify review
  review

obify produce
  complete graph through review
```

FFmpeg is the supported renderer. `produce` writes a creator-review draft and stops after deterministic review; it does not grant final publishing approval.

Each creator command automatically loads the episode's typed cache. It skips the
completed milestone prefix inside its command boundary and resumes at the first
incomplete milestone. A missing or unreadable optional cache is regenerated; required
upstream contracts still fail with the command that must rebuild them. This applies to
`plan`, `prepare`, `render`, `review`, and the full `produce` workflow.

Cache reuse is readiness-aware. A milestone whose persisted quality status is blocked,
or whose planning text contains BOM/mojibake markers, is treated as incomplete. Obify
clears that milestone's own outputs and all downstream contracts before rerunning it;
valid upstream research can still be retained. UTF-8 BOM markers are stripped when
episode source text is loaded.

Milestone regeneration is atomic. When an incomplete milestone runs, all of its internal
steps run together without reusing their individual stage-cache outputs. Obify therefore
cannot combine a newly generated script with an older quality report. Fingerprints remain
diagnostic metadata for internal stages; creator-command reuse is decided by milestone
presence and readiness.

Voiceover is the deliberate exception for paid partial work. A failed Voiceover milestone
reuses its completed Voice Director substep and every existing chunk that has a valid Obify
cache sidecar plus required alignment data, then generates only missing or invalid chunks.
Chunk fingerprints remain diagnostic and do not force paid narration to be generated again.

Configure deterministic narration pacing at channel level:

~~~yaml
voiceover:
  speed_multiplier: 1.08
~~~

Obify preserves paid provider audio under the raw voiceover cache, applies FFmpeg tempo
processing to each spoken chunk, retimes provider word alignment, and then adds the configured
inter-chunk pauses unchanged. A speed change rebuilds timing and downstream production from the
raw narration without another provider request. Existing channels without the field use 1.0;
episode obify.yaml can override it, and accepted values are 0.90 through 1.15.

Character Continuity follows the same paid-output rule. On retry it reuses the completed
character-planning substep and validates existing character references by stable character and
reference index. It generates only missing or technically invalid reference slots. Existing
location, prop, and look anchors are likewise reused by their stable anchor slot.
Anonymous ensembles and generic extras remain prompt-controlled and never receive canonical
identity anchors. Production Anchors also removes such invalid anchors from older cached visual
plans instead of requiring identity references for a deliberately non-canonical group.
More generally, Production Anchors materializes a character identity anchor only for a ready
canonical profile selected by Character Planning. It removes every unprofiled, generic,
anonymous, or non-ready character anchor in one pass, including dependent look anchors, so
dynamic one-off cast labels cannot cause sequential prepare failures.

Location anchors use semantic locations rather than scene numbers. Scenes that return to the
same riverside, treatment shelter, recovery shelter, burial site, or other recognized setting
share one canonical environment. A one-off generic setting receives no location anchor unless
the scene explicitly marks it story-critical. Every generated location prompt includes the
story's visual context plus the channel medium, palette, lighting, composition, text policy, and
prohibited styles; location prompts explicitly reject reference boards, overlays, photorealism,
and modern infrastructure not required by the story.

## Visual-first defaults

New channels generate still-image videos by default:

```yaml
motion:
  enabled: false

generation:
  music:
    enabled: false
  sfx:
    enabled: false

captions:
  burn_in: false
```

Voiceover muxing remains part of `finalize`. Subtitle sidecars can be written without burning captions into the video. Explicit settings on existing channels still enable motion, music, SFX, or caption burn-in.

When DepthFlow is enabled, Motion Director emits one auditable decision per eligible image:
`still` or `depthflow`. A moving decision uses a validated version 2 preset plus bounded
`micro`, `subtle`, or guarded `expressive` intensity and a compatible direction. A still
decision creates no depth map or motion request. Failed deterministic motion quality does not
block the optional-motion path; the rejected motion is marked failed and scene rendering uses
the original still. Plans without `preset_library_version: 2` are invalidated on resume so old
aggressive presets cannot be reused.

## Visual production

The `visual` milestone persists `visual-plan.json` and a creator-readable `visual-plan.md`. Its recoverable internal flow is:

```text
episode visual bible → scene visual plans → one shot card per timed clip → visual asset requests
```

Planning blocks before paid asset generation when clip coverage or timing differs, a required field or anchor is unknown, three consecutive shots repeat the same subject/framing pattern, scene progression or transitions are missing, evidence IDs are lost, the provider cannot carry the required references, or the configured visual director fails its contract.

`character_continuity` then materializes a balanced production-anchor pack. Recurring or high-lock primary characters receive portrait, three-quarter, and full-body identity views; one-off managed characters receive portrait and three-quarter views. Active looks derive from the base identity. Recurring/story-critical locations and hero/evidence props receive canonical anchors. Anonymous extras remain prompt-controlled.
## Quality and continuity

Obify still performs deterministic media validation: files must exist, be non-empty, decode correctly, meet image dimensions and format requirements, match usable aspect constraints, and carry provider provenance.

Semantic image scoring is not part of production. Quality comes from strong planning, canonical character references, strict request binding, deterministic technical validation, and final creator review.

Generated character references become canonical immediately after technical validation. The `binding_only` continuity proof requires every managed identity to have a valid canonical reference, every relevant visual request to be bound, every required reference to be delivered to the provider, and every resulting asset to exist.

Deleting a canonical generated reference marks it stale, increments its revision, generates a fresh fingerprinted reference, rebinds requests, and invalidates dependent assets, renders, assemblies, reviews, and approvals. Deleting a regular generated asset similarly causes regeneration and downstream invalidation.

## Safety gates

The simplified graph preserves:

- factual evidence and provenance checks;
- planning and paid-generation cost controls;
- automatic readiness checks and advisory cost forecasting before production;
- technical media and render integrity checks;
- deterministic publishability review;
- final creator approval before publishing.

For factual channels, publish approval still blocks when required claims do not have source-grounded evidence.

## CTR packaging handoff

Long-form YouTube packaging is created inside the supported pipeline; it is not a
parallel publishing workflow. Planning produces 12 distinct title-thumbnail pairs
with a click question, viewer promise, stakes, evidence support, and complete art
direction. Preparation renders and composites the three strongest eligible
finalists.

The title target is 60 characters for mobile scanning. Titles above 100 characters
are ineligible. Ranking considers cold-impression clarity and curiosity,
title-thumbnail complement, specificity and stakes, visual strength, mobile
readability, novelty, and channel fit. Truth, safety, evidence support, and
originality remain eligibility gates.

The upload handoff includes:

- the selected title, copy, and dist/upload/thumbnail.png;
- three finalist directories under dist/upload/variants/;
- a full-size thumbnail and 320x180 preview for each finalist;
- thumbnail-contact-sheet.png and packaging-report.json;
- experiment-manifest.json with a baseline, title-only variant, and
  thumbnail-only variant.

Visual review is advisory for CTR quality. If a multimodal reviewer is missing or
all finalists are weak, Obify exports the best available package, marks the risk,
and recommends concrete repairs. It does not regenerate paid artwork, swap a live
thumbnail, pull analytics, upload, or publish without creator control.

For packaging iteration, run:

```powershell
.\obify.ps1 package "D:\content\channels\discomentary\videos\football\01-messi-napkin"
```

The command fingerprints the persisted plan and packaging configuration. An
unchanged package reuses its title/copy candidates; unchanged thumbnail inputs
reuse rendered finalists. Use `--force` to bypass both caches, `--copy-only` to
refresh copy without image generation, `--thumbnails-only` to reuse existing
copy, and `--skip-visual-review` when manual thumbnail review will follow.
Thumbnail generation is bounded by `publish.thumbnail.max_concurrent_requests`
and defaults to three concurrent finalist requests while keeping output ordering
stable.


## Recovery

```powershell
obify inspect <episode>
obify resume <episode>
obify resume <episode> --execute-next-stage
```

Running the normal phase command is sufficient for routine retry recovery. Use the
explicit `resume` commands to inspect or deliberately advance one milestone at a time.
Snapshots include `stage_graph_version: 2`. Resume uses typed milestone completion
predicates and required artifacts. Snapshots from unsupported graph versions fail
clearly and must be replanned with the current graph.

## Creator review

After render:

```powershell
obify review <episode>
obify review actions <episode>
obify review approve <episode> --note "Watched final picture and audio."
obify review request-revision <episode> --note "Opening needs more energy."
```

A deterministic review can prepare the handoff, but only the creator approval command authorizes publishing.
