# Prepare Good Assets

The final video can only be as good as the ingredients. obify can render cleanly,
but weak voiceovers, unclear images, or poor music choices will still produce a
weak video.

## Voiceover

Use one voiceover file per scene or section.

Recommended format:

- `.mp3` or `.wav`
- Clear speech
- No long silence at the start
- No long silence at the end
- Consistent volume across all files

Recommended naming:

```text
assets/voiceover/01-hook.mp3
assets/voiceover/02-setting.mp3
assets/voiceover/03-conflict.mp3
```

The voiceover controls the scene duration. If the voiceover is 23 seconds, that
scene is 23 seconds unless you use multiple visuals inside it.

## Stills

Use high-quality images.

Recommended:

- 1920x1080 or larger for normal YouTube videos
- 1080x1920 or larger for vertical shorts
- Clear subject
- No important text near the edge
- No watermarks

Recommended naming:

```text
assets/stills/01-hook.png
assets/stills/02-palace.png
assets/stills/03-midwives.png
```

Use `fit: cover` when you want the image to fill the frame. Use `fit: contain`
when you must show the full image, even if bars appear.

## Motion Clips

Use motion clips for generated or prepared movement, usually still-to-video
material produced by Obify or an image-to-video provider.

Recommended:

- `.mp4`, `.mov`, `.mkv`, or `.webm`
- Same aspect ratio as the final video when possible
- No visible editing watermarks
- Enough duration for the planned scene

Put clips here:

```text
assets/motion/
```

## Video Clips

Use video clips for imported source footage, b-roll, interviews, screen
recordings, or other existing video material.

Recommended:

- `.mp4`, `.mov`, `.mkv`, or `.webm`
- Same aspect ratio as the final video when possible
- No visible editing watermarks
- Enough duration for the planned scene

Put clips here:

```text
assets/video/
```

Example manifest visual:

```yaml
visuals:
  - type: video
    path: assets/video/interview-clip.mp4
    fit: trim
    duration: 8
```

## Music

Music should support the voiceover, not compete with it.

Recommended:

- Use licensed or royalty-free music.
- Start around `-18` to `-12` dB.
- Use fades so music does not enter or leave harshly.
- Use different cues only when the story needs them.

Example:

```yaml
audio:
  music:
    - path: assets/music/intro.mp3
      start_sec: 0
      duration_sec: 20
      volume_db: -14
      loop: false
```

## Asset Quality Checklist

Before rendering, check:

- Every voiceover file plays correctly.
- Every image opens correctly.
- Every motion clip plays correctly.
- Music is licensed for your use.
- File names match the manifest exactly.
- Images and clips match the story beat.
- Nothing important is too close to the frame edge.
