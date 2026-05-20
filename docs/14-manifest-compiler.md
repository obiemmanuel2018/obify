# Manifest Compiler

The manifest compiler turns the reviewable production plan into the execution
contract Obify already uses.

```text
script.md -> cache/planning/plan.json -> manifest.yaml
```

## Compile A Manifest

Run planning first:

```powershell
obify plan episode-folder-name
```

Then compile:

```powershell
obify manifest compile episode-folder-name --force
```

The default input is:

```text
cache/planning/plan.json
```

The default output is:

```text
manifest.yaml
```

`--force` is required when `manifest.yaml` already exists. This protects
manual manifests and starter manifests created by `obify create video`.

Preview without writing:

```powershell
obify manifest compile episode-folder-name --dry-run
```

Use custom paths:

```powershell
obify manifest compile episode-folder-name `
  --plan cache/planning/draft-plan.json `
  --output manifest.generated.yaml
```

## What The Compiler Writes

For each planned scene, the compiler writes:

- generated voiceover from `assets/voiceover/<scene-id>.mp3`
- generated still image when the scene has a visual prompt
- generated motion when the scene has a motion prompt and a still/source asset
- still visual fallback when the scene has a still but no motion
- generated music and sound effect cues under `audio`

Scene duration hints such as `25s`, `1m 30s`, and `2 minutes` become
`duration_sec` values in the manifest.

The compiler is intentionally strict. A scene with no visual asset, or generated
motion without a still/source image, fails before asset generation starts.

## Next Commands

After compiling:

```powershell
obify generate plan episode-folder-name
obify generate cost episode-folder-name
obify generate all episode-folder-name --max-cost 10
obify build episode-folder-name --force
```
