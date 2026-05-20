# Obify Smoke Video

This is the official one-scene smoke project for Obify provider generation.

Free preview:

```powershell
obify smoke run
```

Paid live run:

```powershell
obify smoke run examples/smoke-video --live --force --max-cost 2
```

The live run uses ElevenLabs for voiceover, music, and sound effects, and fal
for still image and Kling motion generation.

Expected outputs:

```text
assets/voiceover/scene-01.mp3
assets/stills/scene-01.png
assets/music/main-bed.mp3
assets/sfx/soft-rise.mp3
assets/motion/scene-01.mp4
output/obify-provider-smoke-test.mp4
cache/generation/summary.json
cache/qa/report.json
```
