# YouTube-Ready Quality Checklist

Use this before calling an obify video production-ready.

## Technical Readiness

Run:

```powershell
obify inspect episode-folder-name
obify validate episode-folder-name
obify build episode-folder-name --force
obify qa episode-folder-name
```

The video should have:

- MP4 output
- H.264 video
- Normal duration
- Clear audio
- No accidental black gaps
- No missing assets
- No obvious render errors

## Story Readiness

The video should have:

- A strong opening hook
- A clear subject
- A reason to keep watching
- Visuals that support the narration
- No confusing scene order
- A satisfying ending or transition to the next episode

## Visual Readiness

Check:

- Images are sharp enough.
- Important faces, text, or objects are not cut off.
- Still-image motion feels smooth.
- Transitions are consistent.
- The video does not feel like a random slideshow.
- Title cards and captions are readable.

For most narrative videos, simple and consistent is better than too many
effects.

## Ken Burns Quality

`output.ken_burns_quality` controls the internal canvas for still-image motion:

- `standard`: `1.5x` internal canvas, good quality and safer render times.
- `premium`: `2x` internal canvas, smoother motion and sharper downscale, but
  slower and more memory-intensive.

Use `premium` for channels or episodes where slow cinematic still motion is a
brand priority. obify automatically switches large premium renders to chunked
rendering to avoid one oversized FFmpeg job.

## Audio Readiness

Check:

- Voiceover is easy to understand.
- Music is not louder than the voice.
- Music fades in and out cleanly.
- There are no harsh clicks or sudden volume jumps.
- Voiceover files have consistent loudness.

If music competes with the voice, lower `volume_db`.

Try:

```yaml
volume_db: -18
```

## Pacing Readiness

Check:

- Scenes do not stay on one visual for too long.
- Cuts happen near natural narration beats.
- Emotional moments have enough time to land.
- Fast sections do not feel chaotic.
- Slow sections do not feel empty.

Use `visuals` with explicit `duration_sec` for longer narrated sections.

Recommended pacing rule:

- Single visual: one visual can fill the full voiceover.
- Exact creative timing: set `duration_sec` on every visual.
- Missing timing: Obify infers it internally from sentence boundaries.
- Important story alignment: write strong visual descriptions and exact durations.

Strong descriptions include the visual meaning and, when useful, a quoted
voiceover anchor:

```yaml
description: "Baby boy lifted into morning light is the visual heart of the refusal; covers 'let the boys live'."
```

## Upload Readiness

Before upload:

- Watch the MP4 locally.
- Check the title, description, and thumbnail separately.
- Confirm music licensing.
- Confirm factual claims.
- Confirm names and captions are spelled correctly.

## What obify Can Check Automatically

obify can help with:

- Missing files
- Manifest errors
- Basic render health
- Duration checks
- Audio peak checks
- Black-frame warnings

## What a Human Must Still Check

A human must still judge:

- Taste
- Story strength
- Voice performance
- Historical or factual accuracy
- Whether the visuals feel premium
- Whether the video is good enough for the channel brand
