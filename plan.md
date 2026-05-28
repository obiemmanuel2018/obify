# Advanced Cinematic Rendering Plan

The current renderer is solid for assembling narrated scenes, but it is still mostly a "slideshow film" renderer: stills get Ken Burns movement, clips dissolve or cut, voiceover/music/SFX are mixed, then a global cinematic filter is applied.

To make the rendering flow feel more truly cinematic, improve it in these areas.

## 1. Timeline-Aware Editing

Right now scenes are mostly joined in order, and visual durations are spread across the voiceover.

A more advanced flow should build a real timeline:

- align visual cuts to exact voiceover phrases or transcript timestamps
- cut on pauses, sentence endings, emotional turns, or emphasized words
- allow "hold for silence" after important lines
- allow scene-level pacing rules like slow, tense, urgent, or reflective
- support intentional black frames or silent beats

Example: after "She stops," the renderer should be able to hold the image for 3 seconds with no motion and near-silence, because that is cinematic timing.

## 2. Better Shot Language

The manifest already has multiple visual clips per scene, but the renderer treats them similarly.

Add shot roles:

```yaml
visuals:
  - id: scene_04_clip_01
    shot_type: establishing
  - id: scene_04_clip_02
    shot_type: insert
  - id: scene_04_clip_03
    shot_type: closeup
  - id: scene_04_clip_04
    shot_type: reaction
```

Then the renderer can pace them differently:

- establishing shots last longer
- inserts can be short and precise
- closeups get slower movement
- reaction shots can hold after narration
- final shots can settle instead of constantly moving

This would make the edit feel directed, not just assembled.

## 3. Per-Shot Camera Motion

Ken Burns is useful, but real cinematic motion is more varied.

Add camera grammar:

- slow push-in
- pull-back reveal
- rack-focus simulation
- parallax drift
- handheld micro-movement
- locked-off stillness
- slow pan into empty space
- settle after motion

Instead of only this:

```yaml
ken_burns: slow_zoom_in
```

Use something more semantic:

```yaml
camera:
  move: slow_push
  intensity: restrained
  anchor: face_left_third
  settle_last_sec: 1.5
```

That gives more control than a simple zoom or pan label.

## 4. Color Pipeline

Currently the renderer applies a global style filter like contrast, saturation, vignette, and sharpen.

For a stronger cinematic feel, add a real color pipeline:

- per-scene color temperature
- shadows/midtones/highlights control
- film grain
- light halation or bloom, used carefully
- letterbox option
- scene-specific LUTs
- gradual color changes across story arcs

Example:

```yaml
grade:
  temperature: warm
  contrast: low
  saturation: restrained
  grain: fine
  vignette: subtle
```

The widow scenes could be dusty, warm, and low-saturation. The synagogue scenes could become denser, darker, and more enclosed.

## 5. Smarter Transitions

The renderer currently uses `cut`, `dissolve`, `fade`, and similar transitions. That works, but cinematic editing is less about fancy transitions and more about motivated transitions.

Add transition intent:

```yaml
transition_in:
  type: dissolve
  reason: time_passage
```

Possible intents:

- hard cut for shock
- dissolve for memory or time passage
- fade to black for death or silence
- match cut between similar shapes
- audio-first transition where sound enters before picture
- picture-first transition where image changes before voiceover continues

The biggest upgrade here is J-cuts and L-cuts: audio starts before the next scene, or continues after the scene changes. That makes edits feel much more film-like.

## 6. Audio-First Rendering

The audio design in the manifest is already rich. The renderer should treat audio as the spine of the film.

Add:

- exact SFX timing to transcript words
- ambient beds per location
- room tone continuity
- silence as a first-class cue
- scene reverb profiles
- sidechain ducking per cue type
- J-cuts and L-cuts for ambience and music
- loudness normalization to YouTube standards

Right now audio is mixed, but a cinematic renderer should stage audio spatially.

Example:

```yaml
ambience:
  space: stone_gate
  reverb: narrow
  bed: dry_wind
  starts_before_scene_sec: 1.2
```

## 7. Motion Clip Preference

For true cinematic feel, stills alone will always have a ceiling.

A stronger flow should support:

- generated still as fallback
- image-to-video motion clip as preferred
- slow motion for emotional beats
- looping ambient motion for establishing shots
- still frame hold from motion clip for endings

The renderer could choose:

```yaml
visual_strategy:
  prefer: motion
  fallback: ken_burns_still
```

Then important scenes get real movement, while less important scenes use stills.

## 8. Scene Chunk Quality Control

The chunked renderer is good technically. It can become artistically smarter.

Add:

- render each scene as its own cinematic unit
- inspect duration, black frames, loudness, and motion
- generate a scene preview or contact sheet
- reject scenes with too much visual repetition
- detect if all shots are too similar
- detect if faces or text are broken
- only then stitch the final MP4

That would make rendering more like a post-production pipeline.

## 9. Better Manifest Structure

Split the manifest into clearer layers:

- `story`: scene meaning and emotional purpose
- `edit`: timing, cuts, holds, transitions
- `camera`: motion and framing
- `grade`: color treatment
- `sound`: voice, music, ambience, SFX
- `delivery`: codec, resolution, and output

Right now many of those ideas are mixed together. A more advanced renderer benefits from explicit intent.

## Best Next Upgrade

The highest-impact first change is timeline-aware editing from voiceover timestamps.

That means:

1. Transcribe each voiceover.
2. Get word or sentence timings.
3. Let visual clips anchor to exact narration phrases.
4. Use existing manifest anchors to decide exactly when each visual appears.

The manifest already has anchors like:

```yaml
anchor: She stops.
```

The renderer should use those anchors to place visuals precisely on the timeline.

After that, add:

1. J-cuts and L-cuts for audio.
2. Per-shot camera motion settings.
3. Scene-level color grading.
4. Silence and hold cues.
5. Render QA previews per scene.

This would move Obify from "rendering a narrated visual sequence" toward "assembling a directed short film."
