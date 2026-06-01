# Presentation Architecture

This document defines how Obify adds designed, varied visual presentation
without making rendering logic or agent output the source of truth.

## Goals

The presentation layer should:

- give episodes a channel-specific visual identity
- vary scene layouts and treatments without random, unreviewable output
- support multiple genres such as documentary, faith documentary, explainer,
  sermon, and shorts
- keep the existing FFmpeg renderer working
- keep DepthFlow as an optional still-to-motion generation provider
- make visual decisions inspectable before a full render

## Existing Production Flow

Obify already develops a raw story through role agents, persists the result as
`script.md`, compiles local production artifacts, generates assets, assembles a
renderer-independent timeline, and renders the final MP4.

```text
story.md
  -> Producer
  -> Story Editor
  -> Scene Writer
  -> Presentation Director
  -> Visual Director
  -> Sound & Music Designer
  -> script.md
  -> cache/planning/plan.json
  -> manifest.yaml
  -> generated assets
  -> SceneList
  -> EditTimeline
  -> FFmpeg renderer
  -> output/<slug>.mp4
  -> QA
```

The presentation layer extends this flow. It does not replace it.

## Ownership Boundaries

Obify Python remains the production orchestrator and the source of truth.

```text
script.md
  Durable, human-reviewable creative contract.

ProductionPlan and manifest.yaml
  Executable asset-generation and assembly contract.

EditTimeline
  Renderer-independent timing, transitions, and audio-placement contract.

PresentationIntent
  Semantic episode and scene design direction.

PresentationPlan
  Validated, renderer-independent selection of supported scene patterns.

Remotion
  Visual composition renderer.

FFmpeg
  Existing renderer, final audio mixing, muxing, encoding, probing, and QA.

DepthFlow
  Optional motion-generation provider for still-image parallax clips.
```

Neither an agent nor Remotion may become a parallel production source of truth.

## Presentation Concepts

The presentation layer uses four explicit concepts.

### Style Pack

A style pack defines stable channel identity:

```text
fonts
colors
logo and brand assets
default framing
caption treatment
motion restraint
allowed template families
```

Example:

```text
the-footnoted
```

### Template Family

A template family defines the visual grammar of a genre:

```text
documentary
faith-documentary
historical
educational-explainer
sermon
shorts
```

### Scene Pattern

A scene pattern is a reusable semantic presentation unit:

```text
cold_open_montage
archival_photo
detail_inspection
scripture_quote
chapter_divider
map_reveal
timeline_marker
split_comparison
witness_quote
closing_reflection
```

A pattern declares required inputs, supported asset types, variants, and a
fallback pattern. It is implemented by registered Remotion components later.

### Variation Policy

A variation policy prevents repetitive episodes:

```text
no immediate pattern repeats
maximum pattern uses per episode
avoid patterns overused in recent channel episodes
reserve expressive patterns for hooks, reveals, and climaxes
use a stable episode seed for reproducibility
```

## Agent Boundary

A `presentation_director` role runs after `scene_writer` and before
`visual_director`.

```text
Producer
  -> Story Editor
  -> Scene Writer
  -> Presentation Director
  -> Visual Director
  -> Sound & Music Designer
```

The role may choose semantic intent:

```yaml
episode_treatment:
  template_family: documentary
  style_pack: the-footnoted
  mood: archival-reverent
  visual_rhythm: restrained-build

scenes:
  - scene_id: scene_01
    pattern: cold_open_montage
    intensity: high
    reason: Establish the central question immediately.
```

The role may not return:

```text
JSX
CSS
React component names
arbitrary animation code
unregistered patterns
absolute asset paths
```

The Visual Director receives the validated presentation intent so generated
assets suit the selected layouts.

## Deterministic Compiler

Agents suggest creative intent. A Python compiler resolves the final plan.

```text
PresentationIntent
  + template catalog
  + channel style pack
  + asset inventory
  + EditTimeline
  + recent channel history
  + stable episode seed
  -> PresentationPlan
```

The compiler:

- validates scene references
- accepts only registered patterns and variants
- checks required assets and metadata
- applies known fallbacks
- enforces the variation policy
- produces reproducible output for the same inputs and seed
- writes QA warnings for repetition or weak pattern coverage

Remotion consumes `PresentationPlan`. It does not resolve creative policy.

## Planned Artifacts

Per-video artifacts:

```text
cache/
  development/
    04-presentation-director.json
  timeline/
    timeline.json
    qa.json
  presentation/
    intent.json
    plan.json
    qa.json
    previews/
```

Channel-level presentation files:

```text
content/channels/<channel>/
  presentation/
    style-pack.yaml
    history.json
```

`history.json` influences future compilation but does not change a previously
compiled episode plan.

## Rendering Strategy

The initial Remotion integration should be optional. The target production
pipeline is hybrid:

```text
EditTimeline + PresentationPlan
  -> Remotion visual master
  -> FFmpeg audio mix and final encode
  -> output/<slug>.mp4
  -> existing QA
```

Renderer choices remain explicit:

```text
ffmpeg
  Existing stable production path.

remotion
  Direct Remotion render for visual development and testing.

hybrid
  Remotion visuals with FFmpeg finalization.
```

## Delivery Phases

1. Define presentation models and validation.
2. Add documentary catalogs and channel style packs.
3. Add deterministic compilation, variation rules, and presentation QA.
4. Add the bounded Presentation Director role.
5. Add the separate Remotion TypeScript workspace and Python bridge.
6. Add hybrid FFmpeg finalization.
7. Add scene previews, range previews, and contact sheets.
8. Add cross-episode creative QA and channel history.
9. Expand template families based on production needs.
