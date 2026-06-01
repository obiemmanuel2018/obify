# Remotion Documentary Demo

Offline-friendly example for testing the Obify presentation and Remotion review layer.

This project includes:

- a six-scene `manifest.yaml`
- local 1920x1080 PNG stills under `assets/stills`
- local synthetic WAV voiceover placeholders under `assets/voiceover`
- a cached presentation-director artifact with varied documentary patterns
- no paid provider assets required for presentation review

Useful commands:

```powershell
obify presentation prepare examples/remotion-documentary-demo
obify presentation review examples/remotion-documentary-demo --frames 0,120,240
obify build examples/remotion-documentary-demo --force
```

The PNG stills intentionally use strong editorial colors so the contact sheet
makes layout, framing, and template changes obvious.
