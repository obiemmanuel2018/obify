# Presentation Operating System Plan

This document records the Phase 0 architecture baseline for making Obify's
presentation layer robust across news, finance, technology reviews,
documentary, education, and future content formats.

## Current Pipeline

Obify already has a working story-to-video backbone:

```text
story.md / channel defaults
  -> research provider
  -> cache/research/dossier.json and sources.json
  -> role-agent development
  -> cache/development/*.json
  -> script.md with scene provenance
  -> cache/planning/plan.json
  -> manifest.yaml
  -> generated voiceover, stills, motion, music, and SFX
  -> cache/presentation/intent.json
  -> cache/presentation/plan.json
  -> cache/render/remotion/props.json
  -> Remotion scene visual masters
  -> FFmpeg final assembly
  -> QA
```

This pipeline is mechanically strong: it can research, script, generate media,
compile a manifest, export Remotion props, and render scene masters.

## Existing Presentation Boundary

The current presentation layer uses these concepts:

- `PresentationIntent`: agent-authored semantic scene pattern and event intent.
- `PresentationPlan`: deterministic pattern selections and timed events.
- `PresentationCatalog`: supported template families, patterns, variants, and
  style packs.
- Remotion visual registry: TypeScript mapping from semantic pattern ids to
  React components.
- Remotion registry contract: generated JSON alignment check between Python
  catalogs and Remotion components.

This is a good foundation, but it is still pattern-driven too early. The
Presentation Director currently moves from editorial meaning directly to
patterns and overlay events.

## Friday Ledger Findings

The Friday Ledger episode showed that the story and asset layers can be
acceptable while the final presentation remains unpublishable.

Observed strengths:

- Research selected a clear news angle.
- Script scenes preserve source and claim provenance.
- Editorial verification passes for the locked scenes.
- Generated stills and DepthFlow motion clips exist and are usable.
- Remotion props export and scene-level rendering work.

Observed presentation failures:

- Presentation QA reports `OK` while rendered frames have obvious layout
  failures.
- Scene plans contain five to nine overlay events per scene, which is too dense
  for a serious news format.
- Base headline scenes and timed headline/source/fact overlays compete for the
  same screen area.
- News event components ignore several requested placement values and force
  multiple overlay types into the lower band.
- Heavy darkening makes usable stills look muddy.
- Long source and fact text is sent into components that do not have enough
  sizing, wrapping, or suppression logic.
- Current QA validates schema and catalog compatibility, not rendered-frame
  readability.

The main issue is architectural: agents are allowed to make layout-like
decisions, while deterministic layout safety and pixel QA are missing.

## Target Architecture

The target direction is:

```text
Research and editorial intelligence
  -> story and script development
  -> communication intent plan
  -> format profile and channel grammar
  -> presentation planner
  -> layout compiler
  -> renderer contract export
  -> Remotion execution
  -> frame QA
  -> repair loop
```

Agents should decide meaning. Obify should decide presentation safety. Remotion
should execute an approved layout contract. QA should judge actual pixels.

## New Architectural Concepts

### Communication Jobs

Communication jobs describe what a moment must communicate before any visual
component is chosen.

Examples:

- `headline`
- `source_citation`
- `verified_claim`
- `timeline_step`
- `cause_effect`
- `comparison`
- `market_metric`
- `chart`
- `map_location`
- `quote`
- `definition`
- `product_feature`
- `risk_warning`
- `watch_next`
- `scene_reset`
- `emotional_pause`

This layer should be universal across content formats.

### Format Profiles

Format profiles define how a class of video behaves. They control density,
allowed job types, source policy, chart policy, motion restraint, text limits,
and overlay rules.

Initial profiles:

- `reported_update`
- `breaking_update`
- `macro_explainer`
- `market_brief`
- `earnings_breakdown`
- `policy_analysis`
- `geopolitical_brief`
- `tech_review`
- `product_comparison`
- `documentary_episode`
- `educational_explainer`

### Channel Presentation Grammar

Channels specialize the profile without forking the pipeline.

For The Friday Ledger, the grammar should prefer:

- low-to-medium density
- compact source labels
- one active overlay at a time
- restrained motion
- renderer-controlled charts
- moderate background darkening
- calm financial-news clarity over theatrical drama

### Presentation Planner

The planner receives communication jobs, the format profile, channel grammar,
asset inventory, and scene timing. It decides which jobs become visible, which
are deferred, and which remain narration-only.

### Layout Compiler

The layout compiler is deterministic. It owns safe areas, zones, collision
prevention, text limits, overlay sequencing, and background-treatment limits.

### Component Contracts

Component contracts describe what each renderer component can safely display:

- supported communication jobs
- allowed zones
- text limits
- required props
- incompatible coexisting components
- contrast and safe-area expectations

Contracts must be usable by Python validation and Remotion rendering.

### Frame QA

Frame QA checks rendered output, not just JSON:

- text overlap
- text outside safe area
- low contrast
- frame too dark
- text too small
- text too long
- too many overlays
- chart readability
- source citation visibility

### Repair Loop

Repairs should prefer cheap presentation changes before expensive media
regeneration:

```text
layout shift
  -> text shortening
  -> overlay suppression
  -> component swap
  -> timing shift
  -> style adjustment
  -> media regeneration only if needed
```

## Implementation Phases

1. Communication jobs.
2. Format profiles.
3. Channel presentation grammar.
4. Presentation planner.
5. Layout compiler.
6. Component contracts.
7. Remotion layout contract.
8. News stabilization with The Friday Ledger as the proof case.
9. Frame QA.
10. Repair loop.
11. Expansion into finance, tech review, documentary, education, and other
    formats.

## Success Criteria

Obify is ready to scale when:

- agents output semantic communication intent instead of layout guesses
- profiles and channel grammar constrain presentation behavior
- layout compilation prevents collisions before render
- Remotion obeys explicit zones and layout data
- rendered-frame QA catches visual failures
- the repair loop fixes most presentation issues without regenerating media
- new formats can be added through profiles, contracts, and components instead
  of custom pipeline rewrites
