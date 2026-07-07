# Obify Agent Intelligence Architecture

Obify is now a pure FFmpeg production engine. Agents shape the creative plan,
while deterministic stages keep timing, assets, layouts, rendering, assembly,
and review predictable.

## Goal

Turn an idea, story, research brief, news item, or documentary premise into a
publishable creator-review video using one reliable path:

```text
input -> research -> plan -> prepare -> render -> review -> approval
```

## Agent Roles

- Plan Director: bundles producer, retention, and story strategy into one fast
  planning pass.
- Scene Writer: writes the narrated script and scene structure.
- Voice Director: turns narration into ElevenLabs-ready performed text.
- Creative Director: sets visual grammar, pacing language, and layout intent.
- Visual Director: writes clip-level image/video prompts and reuse decisions.
- Sound Director: plans music, ambience, SFX, and emotional audio pacing.
- Copy Director: writes short on-screen titles, lower thirds, quote text, dates,
  and chapter labels.
- Quality Reviewer: optional stricter publish review.

## Deterministic Stages

Deterministic stages own contracts that should not be improvised by agents:

- Voiceover timing from provider alignment.
- Clip planning from scene duration and narration anchors.
- Asset decisions for reuse, cache, import, generation, or blocking.
- Character reference and continuity handling.
- Layout assignment using built-in FFmpeg-native layouts.
- FFmpeg render, assembly, audio mix, proof, and review artifacts.

## Layout Direction

Layouts are native scene structures such as:

- cinematic opener
- photo card
- document card
- quote card
- lower-third photo
- timeline card
- chapter card

The layout stage runs after visuals, copy, sound, asset decisions, and quality
repair so it can choose the safest structure for the available material.

## Completion Target

Implementation is ready when Obify can repeatedly produce a creator-review
draft through:

```powershell
obify plan <episode>
obify prepare <episode>
obify render <episode>
obify review <episode>
```

The output should have source-aware script structure, voice-aligned timing,
varied visual rhythm, reusable media decisions, native layouts, stable FFmpeg
rendering, clean audio mix, and clear review/approval actions.
