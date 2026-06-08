# Episode Manifest

Each episode has one `manifest.yaml`. In the current script-first workflow,
the manifest is compiled from:

```text
script.md -> cache/planning/plan.json -> manifest.yaml
```

Create or refresh it with:

```powershell
obify plan episode-folder-name
obify manifest compile episode-folder-name --force
```

The manifest is the execution contract for generation and rendering. Advanced
users can still edit it directly, but normal production should treat it as
compiled output from the production plan.

## What It Contains

A manifest declares output settings, scenes, voiceovers, visuals, generated
asset specs, music cues, sound effects, and generation defaults.

## Visual Types

Use `type: still` for image files, `type: motion` for still-to-motion clips,
`type: video` for imported source footage, and `type: generated_video` for
generated video. Compiled script-generated video usually uses a generated
keyframe source first, then image-to-video for more controlled results.

```yaml
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visuals:
      - type: video
        path: assets/video/interview-clip.mp4
        fit: trim
        duration: 8
```

For this phase, video clips support the same `fit` values as motion clips:
`trim`, `loop`, and `stretch`. The FFmpeg renderer currently supports `trim`
and `loop`; `stretch` is reserved for a later source-footage pass.

Generated video example:

```yaml
generation:
  defaults:
    stills:
      provider: fal
      model: openai/gpt-image-2
    video:
      provider: fal
      model: bytedance/seedance-2.0/text-to-video

scenes:
  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visuals:
      - type: generated_video
        source: assets/stills/scene-02-keyframe.png
        output: assets/video/scene-02.mp4
        source_generation:
          prompt: "A cinematic wide shot of a market street at dawn."
        generation:
          prompt: "Slow handheld move through the street, fabric and dust drifting naturally."
          duration: 8
          resolution: 720p
```

If `source` and `source_generation` are omitted, providers that support it may
fall back to direct text-to-video.

## Validation

Use these checks after compiling:

```powershell
obify generate readiness episode-folder-name
obify render readiness episode-folder-name
obify validate episode-folder-name
```

Use `obify qa` after rendering the final MP4.
