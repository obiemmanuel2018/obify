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

Use `visuals` with `pace: sentences` or `pace: agent` for longer narrated
sections.

Recommended pacing rule:

- Single visual: no pace needed.
- Multiple visuals with no manual timing: let obify use sentence pacing.
- Important story alignment: use `pace: agent` with strong descriptions.
- Exact creative timing: use `duration_sec`.

Strong `pace: agent` descriptions include the visual meaning and a quoted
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
