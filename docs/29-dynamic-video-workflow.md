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
  -> presentation approve
  -> render readiness --renderer hybrid
  -> build --renderer hybrid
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

obify presentation preview <video> --frame 90
obify presentation review <video>
obify presentation approve <video> --reviewer <name>

obify render readiness <video> --renderer hybrid
obify build <video> --renderer hybrid --force
obify qa <video>
obify production status <video>
```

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

Approval is stored in:

```text
cache/presentation/approved.json
```

The approval is tied to the current `cache/presentation/plan.json` hash. If the
plan changes, hybrid render readiness fails until the new plan is reviewed and
approved.

## Agent Boundary

Agents may choose semantic presentation intent through the Presentation Director:

```text
template_family
style_pack
scene_id -> pattern, intensity, purpose
```

Agents must not emit React components, JSX, CSS, file paths, animation code, or
renderer-specific timing. The deterministic compiler handles pattern selection,
history penalties, QA, and renderer props.

## Variation Memory

When a presentation is approved, Obify records the accepted pattern sequence in:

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
approve_project_presentation
presentation_status
render_readiness(renderer="hybrid")
build_video(renderer="hybrid")
```

Use `render_readiness(renderer="hybrid")` before hybrid rendering. It reports
missing or stale presentation approval before Remotion or FFmpeg work begins.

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
