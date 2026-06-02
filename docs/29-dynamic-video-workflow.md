# Dynamic Video Workflow

This is the operator sequence for making Obify videos feel designed instead of
template-repetitive.

## Flow

```text
story.md
  -> develop_script
  -> script.md
  -> plan
  -> manifest compile
  -> presentation prepare
  -> generate assets
  -> presentation preview
  -> render readiness
  -> build
  -> qa
```

## Commands

```powershell
obify script develop <story.md>
obify script validate <video>
obify plan <video>
obify manifest compile <video> --force

obify presentation prepare <video>

obify generate readiness <video>
obify generate cost <video>
obify generate all <video> --max-cost <approved-budget>
obify generate all <video> --scene scene_01 --max-cost <approved-budget>

obify presentation preview <video> --frame 90
obify presentation review <video>

obify render readiness <video>
obify build <video> --force
obify build <video> --scene scene_01
obify qa <video>
obify production status <video>
```

Use `--scene` while iterating on one scene. Scoped generation produces only
assets needed by that scene and writes its audit under
`cache/generation/scenes/<scene_id>/summary.json`. Scoped builds use the normal
hybrid render stack, including Remotion patterns and overlapping voiceover,
music, ambience, and SFX, and write
`cache/build/scenes/<scene_id>.mp4`. Earlier scenes need measured timing or
manifest duration hints so overlapping audio can be positioned accurately.

## What To Review

`obify presentation prepare` writes the design contract:

```text
cache/presentation/intent.json
cache/presentation/plan.json
cache/presentation/qa.json
cache/presentation/variation.json
cache/presentation/review.html
```

Open `cache/presentation/review.html` to inspect the scene pattern contact
sheet and variation warnings. Use `cache/presentation/previews/*.png` to inspect
actual Remotion layout after generated assets exist. Use
`obify presentation review <video>` when you want one operator bundle that
prepares the plan, exports props, renders several preview frames, and writes
`cache/presentation/contact-sheet.html`.

Hybrid rendering requires `cache/presentation/plan.json`, which is created by
`obify presentation prepare` or refreshed by `obify presentation review`.

## Agent Boundary

Agents may choose semantic presentation intent through the Presentation Director:

```text
template_family
style_pack
scene_id -> pattern, intensity, purpose, props
events[] -> scene_id, component, semantic trigger, duration_sec, props
```

Agents must not emit React components, JSX, CSS, file paths, animation code, or
renderer-specific timing. Events may anchor any registered presentation
component to voiceover semantics, for example a phrase trigger such as
`{"kind": "phrase", "phrase": "without surrendering"}`. Obify resolves that
trigger from `cache/timing/voiceover_alignment.json`, clamps it to the scene,
and exports Remotion `from`/`durationInFrames` values. The deterministic
compiler handles pattern selection, history penalties, QA, and renderer props.
Pattern and event props are bounded by the selected YAML catalog. Text, dates,
locations, and statistics must be copied from locked upstream story material.

To generate one missing development artifact without rerunning later stages:

```powershell
obify script develop-stage <video> presentation_director
```

When intentionally reusing predecessor artifacts from an older development
cache version, pass `--allow-stale-prefix`. The targeted command writes only the
requested stage artifact and leaves downstream artifacts untouched.

## Variation Memory

When a presentation is reviewed, Obify records the pattern sequence in:

```text
<channel>/cache/presentation/history.json
```

Future `presentation prepare` runs use this history to avoid repeating recent
patterns when a compatible alternative exists.

## MCP Tools

The MCP server exposes the same workflow:

```text
prepare_project_presentation
preview_project_presentation
presentation_status
render_readiness()
build_video()
```

Use `render_readiness()` before rendering. It reports
missing presentation plans before Remotion or FFmpeg work begins.

## FFmpeg-Only vs Hybrid

Use FFmpeg-only when the episode needs basic assembly, Ken Burns-style still
motion, generated DepthFlow clips, music, SFX, and stable batch rendering.

Use hybrid when the episode needs designed typography, quote cards, chapter
cards, evidence comparison layouts, maps, timelines, or channel-specific visual
identity. Hybrid still finishes through FFmpeg, so audio mixing, muxing,
encoding, probing, and QA stay on the mature path.

Use DepthFlow in both modes when a still image should become a parallax motion
clip. Remotion consumes that output as ordinary video; it does not replace
DepthFlow.
