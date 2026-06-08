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

Voiceover TTS:
[serious] The king thought fear would be enough. [short pause]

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
- `Voiceover TTS:` optional provider-ready performance text for voiceover
  generation. Keep the same words and meaning as `Voiceover:`.
- `Voiceover Direction:` deprecated legacy delivery notes. Obify may preserve
  the field when reading older scripts, but generation no longer compiles it.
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

Keep provider tags out of `Voiceover:`. Use `Voiceover TTS:` for the performed
voice prompt:

```md
Voiceover:
She stood at the gate. Then she waited.

Voiceover TTS:
[quiet] She stood at the gate. [short pause] Then she waited.
```

Obify keeps `Voiceover:` as the canonical text for review, subtitles, alignment,
and visual anchors. During generation, `Voiceover TTS:` is sent to the voice
provider when it passes validation. If it is missing or invalid, Obify falls
back to clean `Voiceover:` text.

`Voiceover TTS:` may use sparse vocal tags such as `[serious]`, `[quiet]`,
`[whisper]`, `[short pause]`, or `[long pause]`. Do not use visual, action,
music, or sound-effect tags such as `[standing]`, `[music]`, or `[gunshot]`.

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
