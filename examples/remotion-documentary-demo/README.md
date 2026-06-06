# Remotion Documentary Demo

Offline-friendly example for testing the Obify manifest-to-Remotion render path.

This project includes:

- a six-scene `manifest.yaml`
- local 1920x1080 PNG stills under `assets/stills`
- local synthetic WAV voiceover placeholders under `assets/voiceover`
- no paid provider assets required for a local render check

Useful commands:

```powershell
obify render readiness examples/remotion-documentary-demo
obify build examples/remotion-documentary-demo --force
```

The PNG stills intentionally use strong editorial colors so the contact sheet
makes layout, framing, and profile changes obvious.
