# Episode Manifest

Each episode has one `manifest.yaml`. In the current script-first workflow,
the manifest is compiled from:

```text
script.md -> cache/planning/plan.json -> manifest.yaml
```

Create or refresh it with:

```powershell
obify plan episode-folder-name
obify manifest compile episode-folder-name --force
```

The manifest is the execution contract for generation and rendering. Advanced
users can still edit it directly, but normal production should treat it as
compiled output from the production plan.

## What It Contains

A manifest declares output settings, scenes, voiceovers, visuals, generated
asset specs, music cues, sound effects, and generation defaults.

## Validation

Use these checks after compiling:

```powershell
obify generate readiness episode-folder-name
obify render readiness episode-folder-name
obify validate episode-folder-name
```

Use `obify qa` after rendering the final MP4.
