# YouTube Shorts

Obify can create YouTube Shorts as first-class derivative videos from a finished
episode manifest. Shorts are not simple MP4 crops. Obify plans candidate
moments, writes vertical manifests, renders each short through the normal
renderer pipeline, runs Shorts-specific QA, and writes upload metadata.

## Full Workflow

```powershell
obify shorts create episode-04 --strategy ai --count 3 --max-duration 58 --force
```

This runs:

```powershell
obify shorts plan episode-04 --strategy ai --count 3 --max-duration 58
obify shorts compile episode-04
obify shorts build episode-04
obify shorts qa episode-04
obify shorts package episode-04
```

Use `--skip-build` when you only want the candidate plan and compiled manifests.

## Output Layout

```text
episode-04/
  cache/
    shorts/
      plan.json
      plan.md
      qa.json
  shorts/
    short-01/
      manifest.yaml
      assets/
      output/
        episode-04-short-01.mp4
      publish/
        package.json
        package.md
```

Each short folder is a renderable Obify video directory. During compile, Obify
copies referenced source assets into the short folder and rewrites manifest
paths so the short remains portable and can pass the normal asset resolver.

## Candidate Planning

The default implementation is deterministic and cheap. It uses the episode
manifest and, when available, the assembled timeline to find adjacent scene
groups that fit under the requested duration. Add `--strategy ai` to run a
provider-backed Shorts editor pass after deterministic candidate generation.

Candidates score:

- hook strength
- completeness
- pacing
- visual quality

The AI strategy improves:

- candidate ranking
- first-second hook copy
- title options
- cut notes
- advisory start/end timing recommendations

The planner prefers 20-58 second micro-stories with an early hook, usable
visuals, and complete adjacent scenes.

## Commands

```powershell
obify shorts plan <video> --strategy ai --count 5 --max-duration 58 --force
```

Writes `cache/shorts/plan.json` and `cache/shorts/plan.md`.

```powershell
obify shorts compile <video> --selected short-01 --force
```

Writes vertical `1080x1920` manifests under `shorts/<short-id>/`.

```powershell
obify shorts build <video> --renderer ffmpeg --force
```

Renders compiled shorts through the same renderer queue as `obify build`.

```powershell
obify shorts qa <video>
```

Checks that each short is vertical, under 60 seconds, has an early hook or
caption, has renderable scenes, and passes normal MP4 QA when the output exists.

```powershell
obify shorts package <video> --force
```

Writes a lightweight YouTube Shorts upload package with title options,
description, hashtags, and upload checklist.

## Design Notes

The deterministic planner does not call AI providers. The AI strategy uses the
configured planning provider for editorial scoring and packaging guidance:

```powershell
obify shorts plan episode-04 --strategy ai
```

The deterministic strategy remains useful because it is fast, testable, and
safe to run before paid generation:

```powershell
obify shorts plan episode-04 --strategy deterministic
```
