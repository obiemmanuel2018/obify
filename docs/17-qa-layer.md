# QA Layer

The QA layer checks the rendered MP4 after `obify build`.

```powershell
obify build episode-folder-name --force
obify qa episode-folder-name
```

`obify build` also runs the same output QA automatically after a real FFmpeg
render. The standalone `obify qa` command is useful after manual review, after
copying outputs, or when you want to regenerate the QA report without rendering.

## What It Checks

`obify qa` assembles `manifest.yaml`, finds the expected output at
`output/<slug>.mp4`, probes it with FFmpeg tools, and compares the result to the
manifest output contract.

It checks:

- output file exists
- output file is not suspiciously tiny
- video stream exists
- audio stream exists
- video codec matches the configured output codec
- resolution matches the manifest
- framerate matches the manifest
- pixel format is `yuv420p`
- duration is close to the manifest timeline
- audio codec is `aac`
- container is MP4-compatible
- black-frame segments are reported as warnings
- audio clipping fails the run
- near-silent audio fails the run

## Report

Each run writes:

```text
cache/qa/report.json
```

The report includes the output path, pass/fail state, expected and actual
duration, check severities, and check details.

Warnings do not block production by themselves. Errors do block production and
cause `obify qa` or the post-render QA step to exit with failure.

## Workflow Position

The production flow is:

```text
script.md
  -> obify plan
  -> obify manifest compile
  -> obify generate readiness
  -> obify generate all
  -> obify render readiness
  -> obify build
  -> obify qa
  -> human review
```

Render readiness answers: "Can FFmpeg build this video from complete inputs?"

QA answers: "Does the built MP4 match the production contract?"
