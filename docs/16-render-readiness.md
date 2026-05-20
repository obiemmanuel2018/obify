# Render Readiness

Render readiness is the preflight step between generated assets and final MP4
build.

```powershell
obify generate all episode-folder-name --max-cost 10
obify render readiness episode-folder-name
obify build episode-folder-name --force
```

`obify build` also runs the same readiness check before starting FFmpeg, so a
broken episode fails before render work begins.

## What It Checks

`obify render readiness` loads `manifest.yaml`, assembles the final scene list,
and verifies the render inputs.

It checks:

- manifest can be assembled
- every scene has a positive voiceover-derived duration
- every scene has at least one visual
- visual clip durations are positive
- visual durations align with the scene duration
- voiceover, visual, music, SFX, intro, and outro files exist
- referenced files are non-empty
- output resolution, framerate, and codec are render-safe
- audio cues do not start before `0s`
- music and SFX cues that extend past the final frame are reported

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
```

Generation readiness answers: "Can we safely call paid generation providers?"

Render readiness answers: "Do we have complete files and timing for FFmpeg?"

## Notes

Render readiness may probe voiceover durations because scene duration is driven
by voiceover length. For multi-visual scenes without explicit durations, it may
also use the same timing inference path as `build`.
