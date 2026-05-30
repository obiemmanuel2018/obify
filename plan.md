# Obify Cinematic Timeline Implementation Plan

## Implementation Status

- [x] Phase 1: Define the edit timeline model.
- [x] Phase 2: Convert `SceneList` to `EditTimeline`.
- [x] Phase 3: Move transition decisions into the timeline.
- [x] Phase 4: Make edit holds real.
- [x] Phase 5: Implement real J-cuts and L-cuts for music/SFX timeline intent.
- [x] Phase 6: Add ambience as a first-class audio layer.
- [x] Phase 7: Timeline preview and scene chunk review.
- [x] Phase 8: Timeline QA.
- [x] Phase 9: Renderer refactor.
- [x] Phase 10: Smarter agent output.

Obify already has the main production chain in place:

```text
story.md
  -> script develop
  -> role agents
  -> script.md
  -> production plan
  -> manifest.yaml
  -> generated assets
  -> assembled SceneList
  -> ffmpeg render
  -> QA / production status
```

It also already supports directorial metadata such as `shot_type`, `edit`, `camera`, `grade`, visual anchors, music arcs, SFX cues, measured voiceover timing, and render QA.

The next major direction should be an explicit cinematic edit timeline layer between assembly and rendering.

```text
manifest.yaml
  -> assemble SceneList
  -> build EditTimeline
  -> render EditTimeline with ffmpeg
  -> QA EditTimeline against output
```

The goal is to make Obify behave less like a slideshow assembler and more like a timeline editor.

## Phase 1: Define The Edit Timeline Model

Create renderer-independent timeline models that describe the final edit before ffmpeg sees it.

Add models for:

- video clips
- voiceover clips
- music clips
- SFX clips
- ambience clips
- transitions
- holds
- silence windows
- scene boundaries
- clip timing provenance

Example shape:

```python
EditTimeline
  duration_sec
  video_tracks
  audio_tracks
  transitions
  scene_markers
  metadata
```

Each clip should have:

- `id`
- `scene_id`
- `source_path`
- `track`
- `start_sec`
- `end_sec`
- `source_start_sec`
- `duration_sec`
- `role`
- `metadata`

This phase should not change rendering behavior yet. It should only create the timeline object and tests.

## Phase 2: Convert SceneList To EditTimeline

Build a timeline compiler that converts the existing `SceneList` into the new timeline model.

It should preserve current behavior first:

- scene order remains the same
- visual durations remain the same
- voiceover stays scene-aligned
- music and SFX keep current measured timing
- transitions match current `transition_in`
- total duration matches `SceneList.total_duration_sec`

This phase is successful when the timeline can represent the same edit Obify already renders today.

No cinematic changes yet. The purpose is to create a stable bridge.

## Phase 3: Move Transition Decisions Into The Timeline

Right now, ffmpeg filtergraph code decides some transition behavior directly.

Move these decisions into the timeline compiler:

- cut vs dissolve vs fade
- transition duration
- clamped transition duration
- within-scene transition style
- scene-to-scene transition style
- transition timing

The ffmpeg renderer should receive a clear instruction like:

```python
Transition(
    type="dissolve",
    from_clip_id="scene_03_clip_02",
    to_clip_id="scene_04_clip_01",
    start_sec=123.4,
    duration_sec=0.4,
)
```

This keeps creative edit logic out of low-level ffmpeg string-building.

## Phase 4: Make Edit Holds Real

Obify already accepts:

```yaml
edit:
  hold_after_sec: 0.6
  silence_after_sec: 0.4
```

But these are not yet first-class timeline behavior.

Implement:

- hold frame after a clip
- hold frame at the end of a scene
- optional silence after a narration beat
- final-shot settle behavior
- scene-ending breathing room

Important rule:

Holds must not accidentally desync the full video. The timeline compiler must decide whether a hold extends the scene, borrows time from nearby clips, or replaces part of existing visual time.

Recommended first version:

- `hold_after_sec` extends the visual hold only inside the existing scene duration.
- If there is no spare time, it reduces the previous motion duration.
- It should not change total video duration in phase 4.

## Phase 5: Implement Real J-Cuts And L-Cuts

Obify already has edit labels:

```yaml
cut_style: audio_first
cut_style: picture_first
```

These should become real timeline behavior.

Implement:

- J-cut: next scene ambience/music/SFX starts before the picture changes.
- L-cut: previous scene ambience/music/SFX continues after the picture changes.
- Optional voiceover overlap only if explicitly allowed.
- Transition metadata should record whether the audio or picture leads.

Start with ambience/music/SFX only. Do not overlap narration until the model has explicit support for it.

## Phase 6: Add Ambience As A First-Class Audio Layer

Right now, ambience is effectively represented as SFX or music.

Add a clearer concept of ambience:

```yaml
audio:
  ambience:
    - path: assets/sfx/dry-wind.mp3
      start_scene_id: scene_02
      end_scene_id: scene_04
      starts_before_scene_sec: 1.0
      ends_after_scene_sec: 1.5
      mix:
        role: ambient
        base_gain_db: -18
```

The timeline compiler should place ambience beds with lead-in and tail behavior.

This is where J-cuts and L-cuts will start to feel cinematic.

## Phase 7: Timeline Preview And Scene Chunk Review

Long renders are expensive to wait on.

Add preview commands:

```powershell
obify timeline inspect episode-04-widow-of-zarephath
obify timeline export episode-04-widow-of-zarephath
obify preview scene episode-04-widow-of-zarephath scene_04
obify preview range episode-04-widow-of-zarephath --start 120 --duration 20
```

Outputs:

- `cache/timeline/timeline.json`
- `cache/timeline/timeline.md`
- preview MP4 clips
- scene contact sheet or frame strip later

This gives fast feedback before rendering the full episode.

## Phase 8: Timeline QA

Add QA checks before and after render.

Pre-render timeline QA:

- total timeline duration is valid
- no negative durations
- no audio clips outside timeline bounds
- no missing source files
- no overlapping voiceovers unless explicitly allowed
- transition durations are valid
- visual coverage has no unintended gaps

Post-render QA:

- rendered duration matches timeline duration
- audio loudness is within target range
- expected scene markers roughly match output timing
- black frame detection around transitions
- silence detection for intended and unintended silence

This makes failures easier to diagnose than waiting for final MP4 quality checks.

## Phase 9: Renderer Refactor

Once the timeline is trusted, refactor ffmpeg rendering to consume `EditTimeline` directly.

The old flow:

```text
SceneList -> ffmpeg filtergraph
```

New flow:

```text
SceneList -> EditTimeline -> ffmpeg filtergraph
```

This should happen gradually:

1. Build timeline but render from `SceneList`.
2. Render video transitions from timeline.
3. Render audio clips from timeline.
4. Remove duplicated transition/timing logic from ffmpeg helper functions.

Do not do this all at once.

## Phase 10: Smarter Agent Output

Only after the timeline layer exists, improve the agents.

The agents should learn to produce better edit intent:

- where to hold
- where silence matters
- where ambience should lead the picture
- which shots need hard cuts
- which shots need delayed cuts
- which scene transitions need audio-first treatment
- which final shots should settle

This should be a later phase because the renderer must be able to honor the metadata before agents generate more of it.

## Recommended Build Order

1. Add `EditTimeline` models.
2. Compile current `SceneList` into an equivalent timeline.
3. Export timeline JSON/Markdown for inspection.
4. Move transition decisions into timeline.
5. Implement real holds.
6. Implement J-cuts/L-cuts for ambience/music/SFX.
7. Add timeline preview commands.
8. Add timeline QA.
9. Refactor ffmpeg to render directly from timeline.
10. Upgrade agents to write richer edit intent.

## What Not To Rebuild

Do not rebuild these from scratch:

- story development agents
- manifest compiler
- camera metadata
- grade metadata
- shot type metadata
- music/SFX generation
- voiceover timing cache
- render readiness
- QA gates

Those already exist. The missing part is the edit timeline that makes them work together like a real cinematic editor.

## YouTube Release Editing Plan

Before Obify is used for regular YouTube releases, the editing system should move from "technically cinematic" to "release-grade cinematic." The goal is that every episode feels intentionally edited, not like the same transition pattern repeated across images.

### Release Goal

For YouTube, Obify should make each episode feel like a real documentary edit:

- the first 30 seconds should hook the viewer visually and emotionally
- scene changes should feel motivated by story, not automatic
- clip changes should vary between hard cuts, soft dissolves, picture-first cuts, audio-first cuts, and final holds
- music, ambience, and SFX should support the edit rhythm
- important lines should get visual breathing room
- repeated movement patterns should be detected before release
- previews should let us judge pacing before a full render

### Phase 11: Edit Variety Scoring

Add a timeline QA report that measures whether the edit feels too repetitive.

Check for:

- too many `soft` cuts in a row
- too many dissolves in one episode
- repeated Ken Burns movement in nearby clips
- scenes with no camera movement variety
- no hard cuts during factual/reveal moments
- no final holds on emotional scene endings
- transitions that all use the same duration

The output should be simple:

```text
Edit variety: warning
- 23 of 26 clip transitions are soft
- 8 clips use slow_zoom_in
- scene_01, scene_03, scene_04 have similar rhythm
```

### Phase 12: Agent Edit Rhythm Rules

Upgrade the visual/director agents so they write stronger edit intent into the plan.

The agents should choose:

- `hard` cuts for facts, reversals, and sharp reveals
- `soft` or `dissolve` for memory, grief, distance, or time passing
- `audio_first` when the next idea should begin before the image changes
- `picture_first` when the image should land before narration explains it
- `delayed` when the previous image needs to linger
- `hold_after_sec` for final emotional images
- different camera moves based on shot role, not random variety

Important rule: the agents should be the source of truth. Deterministic code can validate and warn, but it should not quietly rewrite the creative edit unless explicitly requested.

### Phase 13: YouTube Hook Pass

Add a special first-30-seconds pass.

For each episode, Obify should check:

- does the opening image create curiosity?
- is there an early visual contrast or reveal?
- does the first scene avoid slow generic pacing?
- does the voiceover get enough silence around the hook line?
- does the music/ambience enter at the right moment?
- is the first scene previewable as its own release-quality clip?

This should produce a short report before final render.

### Phase 14: Scene Pacing Preview

Make preview review more useful for editing judgment.

Add:

- preview with full grade, music, ambience, and SFX
- scene-level timeline markdown
- visual contact sheet with clip durations
- waveform or loudness summary for voice/music/SFX
- transition list with cut style and duration

This lets us review the edit like an editor before spending time on a full build.

### Phase 15: Release Approval Gate

Add a YouTube release gate separate from basic render readiness.

Basic render readiness answers:

```text
Can this render?
```

Release readiness should answer:

```text
Is this good enough to publish?
```

Check:

- timeline QA passes
- edit variety score is acceptable
- no silent generated audio assets
- no missing ambience/music/SFX where the plan expects them
- no repeated generic transitions beyond threshold
- preview scenes have been generated
- final output duration and loudness are acceptable
- thumbnail/title/hook assets are present later when that system exists

### Phase 16: Release Style Profiles

Add style profiles so different channels or series do not all edit the same way.

Example:

```yaml
release_style:
  pacing: restrained_documentary
  transition_bias:
    hard: medium
    dissolve: low
    fade: low
    audio_first: high
    picture_first: medium
  camera_bias:
    locked: medium
    slow_push: high
    drift: medium
    dramatic_zoom: rare
  silence_bias: high
```

This prevents Obify from having one generic house style for every video.

### Priority

The next best focus after the current timeline/audio work is:

1. edit variety scoring
2. stronger agent edit rhythm rules
3. full-audio scene preview
4. YouTube release readiness gate
5. release style profiles

This keeps the work practical: first we measure generic editing, then agents improve the edit, then preview and release gates make sure bad edits do not reach YouTube.
