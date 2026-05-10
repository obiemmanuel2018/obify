# Write an Episode Manifest

Each episode has one `manifest.yaml`.

The manifest tells obify what to render.

## Minimal Example

```yaml
version: 1
title: She saved Moses. The Bible never told you her name.
slug: episode-01-shiphrah-puah

scenes:
  - id: scene-01
    voiceover: assets/voiceover/01-hook.mp3
    visual:
      type: still
      path: assets/stills/01-hook.png
      fit: cover
      ken_burns: slow_zoom_in
    title_card: The unnamed woman who changed history

  - id: scene-02
    voiceover: assets/voiceover/02-setting.mp3
    visual:
      type: still
      path: assets/stills/02-setting.png
      fit: cover
    transition_in: dissolve

audio:
  music:
    - path: assets/music/main-bed.mp3
      start_sec: 0
      volume_db: -16
      fade_in_sec: 1
      fade_out_sec: 3
```

If your channel has `channel.yaml`, you do not need to repeat normal output
settings in every manifest.

## Required Fields

`version`

Use `1`.

`title`

Human-readable episode title.

`slug`

The output file name. Example: `episode-01-shiphrah-puah` becomes
`episode-01-shiphrah-puah.mp4`.

`scenes`

The ordered list of scenes.

## Scene Fields

`id`

A unique scene name, such as `scene-01`.

`voiceover`

Path to the scene voiceover file.

`visual`

Use this when the scene has one image or clip.

`visuals`

Use this when one voiceover should have multiple visual cuts.

`transition_in`

How the scene enters. Useful options:

- `cut`
- `fade`
- `dissolve`
- `wipe_left`
- `wipe_right`
- `slide_left`
- `slide_right`

## Still Image Example

```yaml
visual:
  type: still
  path: assets/stills/03-palace.png
  fit: cover
  ken_burns: pan_right
```

## Motion Clip Example

```yaml
visual:
  type: motion
  path: assets/motion/03-palace.mp4
```

## Multiple Visuals Under One Voiceover

Use `visuals` when the narrator speaks for a long time and you want several
cuts during that same voiceover.

```yaml
scenes:
  - id: scene-04
    voiceover: assets/voiceover/04-order.mp3
    pace: sentences
    visuals:
      - type: still
        path: assets/stills/04a-pharaoh.png
        fit: cover
      - type: still
        path: assets/stills/04b-midwives.png
        fit: cover
      - type: still
        path: assets/stills/04c-babies.png
        fit: cover
```

If a scene has multiple visuals, no `pace`, and no manual `duration_sec` values,
obify uses sentence pacing automatically. You may still write
`pace: sentences` when you want the manifest to be explicit.

`pace: sentences` lets obify place visual cuts around sentence boundaries.

## Agent Pacing

Use `pace: agent` when the meaning of each visual matters.

Each visual without a fixed `duration_sec` should have a `description`.

```yaml
scenes:
  - id: scene-05
    voiceover: assets/voiceover/05-choice.mp3
    pace: agent
    visuals:
      - type: still
        path: assets/stills/05a-command.png
        description: Pharaoh gives a deadly command.
      - type: still
        path: assets/stills/05b-refusal.png
        description: The midwives quietly refuse the order.
```

Agent pacing requires an API key in settings, unless the result is already
cached.

If agent pacing fails, obify falls back to sentence pacing so one API or agent
problem does not block the whole render.

For best results, write descriptions like edit instructions, not just image
labels. Include a quoted phrase from the voiceover so the agent has a timing
anchor:

```yaml
description: "Pharaoh's hand makes the command threatening; covers 'if it is a son, you shall kill him'."
```

The phrase inside single quotes should appear in the voiceover transcript or be
very close to it. This helps the agent land cuts on the right narration beat.

## Text Overlays

Use overlays sparingly. They should help the viewer, not cover the video.

```yaml
title_card: The order was clear. Their answer was not.
text_overlays:
  - text: Exodus 1:17
    start_sec: 8
    duration_sec: 3
    kind: label
    position: lower
```

Overlay timing is relative to the start of that scene.

## YAML Rules

YAML is sensitive to formatting.

- Use spaces, not tabs.
- Keep indentation consistent.
- Put a colon after field names.
- Put list items on lines that start with `-`.
- Match file names exactly.

When in doubt, copy a working scene and edit only the file paths and text.
