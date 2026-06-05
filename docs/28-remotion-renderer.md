# Remotion Renderer

This document defines the planned Remotion integration boundary. Remotion is an
optional visual-composition renderer, not a replacement for Obify planning,
asset generation, DepthFlow, FFmpeg, or QA.

## Why Add Remotion

FFmpeg remains reliable for assembly, encoding, audio processing, and batch
rendering. Remotion adds a React-based design layer for:

- animated typography
- branded scene layouts
- captions and lower thirds
- quote and scripture cards
- chapter dividers
- maps, timelines, and charts
- split comparisons
- reusable channel-specific treatments
- browser-based composition preview during template development

## Runtime Boundary

Python exports validated renderer inputs. The Node workspace reads them and
renders a visual master.

```text
Python
  cache/timeline/timeline.json
  cache/presentation/plan.json
  cache/render/remotion/props.json

Node and Remotion
  validated props
  registered composition
  registered pattern components
  -> cache/render/remotion/visual-master.mp4

FFmpeg
  visual master
  timeline audio tracks
  output settings
  -> output/<slug>.mp4
```

The Remotion workspace must not read Python internals, infer asset timing, or
make creative-selection decisions.

## Planned Repository Layout

Keep TypeScript separate from the Python package:

```text
obify/
  src/obify/
    presentation/
      models.py
      catalog.py
      constraints.py
      validation.py
      catalogs/
        documentary.yaml
        news.yaml
      compiler.py
      variation.py
      history.py
      export.py
      qa.py

    renderers/
      ffmpeg/
      remotion/
        __init__.py
        renderer.py
        exporter.py
        subprocess.py
      hybrid/
        __init__.py
        renderer.py

  remotion/
    package.json
    tsconfig.json
    remotion.config.ts
    src/
      Root.tsx
      schema.ts
      compositions/
        EpisodeComposition.tsx
        VisualReviewBoard.tsx
      components/
        AssetImage.tsx
        AssetVideo.tsx
        SceneSequence.tsx
        PresentationEventLayer.tsx
      kits/
        documentary/
          visuals/
          events/
          manifest.ts
        news/
          visuals/
          events/
          manifest.ts
        storytelling/
          visuals/
          events/
          manifest.ts
      registry/
        visualRegistry.ts
        eventRegistry.ts
        contractExport.ts
      previewData/
```

## Renderer Contract

The Python bridge should export:

```text
timeline
  dimensions, framerate, duration, scene markers, video clips, transitions

presentation
  style pack, template family, resolved scene patterns, variants, props

assets
  normalized paths for stills, DepthFlow clips, generated motion clips,
  and brand media
```

Every path must be resolved by Python before invoking Remotion. The Node side
receives a complete props file and fails clearly if it is invalid.

## Pattern Catalog Contract

Catalog YAML is the source of truth for semantic pattern props. The
Presentation Director receives an agent-friendly projection of the loaded
catalog; it does not define a second pattern map.

```yaml
- id: kinetic_quote
  variants:
    - word_blur_reveal
  props:
    additional_properties: false
    fields:
      quote:
        type: string
        required: true
        description: Exact quotation copied from locked material.
      attribution:
        type: string
        description: Source attribution copied from locked material.
```

`additional_properties: false` rejects undocumented props. Shared Python
validation applies the catalog contract to agent output and cached Presentation
Director artifacts before compilation. Remotion pattern registries remain
renderer-only mappings from semantic pattern ids to React components.

## DepthFlow Compatibility

DepthFlow stays unchanged as an optional generation provider:

```text
still image
  -> DepthFlow parallax clip
  -> assets/motion/<scene>.mp4
  -> EditTimeline
  -> Remotion AssetVideo component
```

Remotion may also animate ordinary stills, but it should not duplicate
DepthFlow depth estimation or parallax generation.

## FFmpeg Compatibility

The existing FFmpeg renderer remains available as a stable fallback.

The hybrid renderer should reuse existing FFmpeg behavior for:

- voiceover placement
- ambience
- music and SFX
- J-cuts and L-cuts
- ducking and fades
- muxing
- codec and pixel-format control
- output probing and QA

Do not rebuild mature audio logic in React unless a later requirement proves it
necessary.

## Configuration Shape

The planned configuration shape is:

```yaml
renderer:
  default: hybrid

remotion:
  workspace: ./remotion
  composition: Episode
  concurrency: 2
```

Planned renderer choices:

```powershell
obify build <video> --renderer ffmpeg
obify build <video> --renderer remotion
obify build <video> --renderer hybrid
```

## Registered Documentary Patterns

The documentary template family currently supports:

```text
full_frame_visual
archive_focus
kinetic_quote
map_focus
timeline_beat
evidence_split
chapter_card
montage_grid
source_lower_third
data_moment
transition_bridge
ambient_particles
typewritten_record
cinematic_3d_board
```

The first workspace milestone is successful when:

- the Remotion workspace renders a visual master from exported props
- DepthFlow and ordinary generated motion clips render through the same video
  asset component
- the current FFmpeg renderer remains unchanged and usable
- the hybrid path can finalize audio and output through FFmpeg
- existing technical QA runs against the final MP4

## Hybrid Renderer

The Python hybrid renderer now:

```text
cache/presentation/plan.json
  + SceneList
  -> cache/render/remotion/props.json
  -> cache/render/remotion/visual-master.mp4
  -> FFmpeg final audio mix, mux, encode, probe, and QA
```

The initial bridge fails clearly when a presentation plan is absent. Intro and
outro segments remain on the existing FFmpeg path until the Remotion contract
adds registered treatments for those segments.

## Presentation Review Workflow

Presentation compilation and rendering are separate operations:

```powershell
obify presentation prepare <video>
obify presentation preview <video> --frame 90
obify presentation review <video>
obify presentation status <video>
obify build <video>
```

`prepare` compiles a deterministic presentation plan from the manifest and the
optional `cache/development/04-presentation-director.json` artifact. It can run
before paid asset generation. `preview` exports timed Remotion props and renders
an inspectable still after generated assets resolve.

The hybrid renderer checks that `cache/presentation/plan.json` exists before
starting Remotion or FFmpeg work. A separate presentation approval file is not
required.

Phase 8 also writes:

```text
cache/presentation/variation.json
cache/presentation/review.html
<channel>/cache/presentation/history.json
```

`variation.json` scores repetition against recently reviewed episodes.
`review.html` is the reviewer contact sheet for the current scene pattern plan.
`presentation review` renders a multi-frame Remotion preview contact sheet at
`cache/presentation/contact-sheet.html`.
When a presentation is reviewed, Obify records the pattern sequence in
channel history so future episodes can avoid repeating the same treatment.
