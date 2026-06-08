# Script Format

`script.md` is the provider-neutral writing format for Obify videos. It should
describe what the video says and give optional creative direction for planning.
It should not contain provider-specific instructions like "paste this into
ElevenLabs" or "save as scene-01.mp3".

If you start with a rough story instead of a finished production script, put it
in `story.md` and run:

```powershell
obify script develop story.md
```

That command writes a validated `script.md` using the configured
story-development agent. If the agent cannot produce a valid script, the command
fails rather than writing a deterministic fallback draft.

The rendered frontmatter includes `generated_by` in `provider:model` format so
the model that produced the script is traceable.

## Minimal Script

```md
---
title: Shiphrah and Puah
---

## Scene 01: Cold Open

Voiceover:
The king thought fear would be enough.

Voiceover Direction:
tone: serious, intimate
pause after: The king thought fear would be enough. 0.8s

Visual:
A dark royal court, torchlight, tense atmosphere.
```

## Supported Fields

Each scene starts with a level-two heading:

```md
## Scene 01: Cold Open
```

or:

```md
## 01 - Cold Open
```

Inside a scene, Obify recognizes these labels:

- `Voiceover:` required narration text for the scene.
- `Voiceover Direction:` optional provider-neutral delivery direction.
- `Visual:` still image direction.
- `Motion:` still-to-motion or clip direction.
- `Visual Clips:` optional multi-clip visual plan; clips can be `still`,
  `motion`, or `video`.
- `Music:` music bed direction.
- `SFX:` sound effect direction.
- `Duration:` optional duration hint, such as `25s` or `1m30s`.
- `Notes:` extra production notes.

You can also write `duration: 25s` as a standalone scene metadata line before
the labeled blocks.

Keep delivery cues out of `Voiceover:`. Use `Voiceover Direction:` instead:

```md
Voiceover:
She stood at the gate. Then she waited.

Voiceover Direction:
tone: serious, intimate
pause after: She stood at the gate. 0.8s
emphasize: waited
```

Obify keeps this provider-neutral in the script and plan. During voiceover
generation it compiles the direction for the selected provider/model. For
example, an ElevenLabs v3-style model can receive bracket tags such as
`[serious]` and `[pause]`; older models fall back to safer plain-text pacing.

## Validation

Run:

```powershell
obify script validate episode-folder-name
```

Validation checks that:

- `script.md` exists.
- Frontmatter is valid YAML.
- At least one scene exists.
- Every scene has a `Voiceover:` block.
- Scenes without `Visual:` or `Motion:` are reported as warnings.

Warnings do not block planning. Errors must be fixed before planning.

## Video Clips

For `Visual Clips`, `prompt` describes the shot/keyframe and `motion` describes
camera movement, subject action, timing, and environmental motion. Obify uses
that split internally to generate a strong keyframe before animating generated
video clips.

```yaml
Visual Clips:
  - type: video
    prompt: >
      Documentary b-roll, 16:9. Ancient silver coins scattered across a rough
      wooden table, candlelight flickering across the metal, shallow depth of
      field, realistic texture.
    motion: >
      Locked macro shot. A hand enters frame, gathers the coins into a cloth
      pouch, candle flickers in the blurred background, end as the pouch leaves
      frame.
    anchor: "thirty pieces of silver"
    fit: trim
```
