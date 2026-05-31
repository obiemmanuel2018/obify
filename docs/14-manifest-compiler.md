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
manual manifests and keeps generated manifests from being overwritten
accidentally.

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
- scene and still `characters` IDs when the plan names recurring characters

Scene duration hints such as `25s`, `1m 30s`, and `2 minutes` become
`duration_sec` values in the manifest.

Character IDs do not duplicate the full character description in the manifest.
They point to the approved character registry in `characters.yaml` or
`inputs/references/characters.yaml`. During still generation, Obify resolves
those IDs to approved reference images and blocks non-dry-run generation when a
high-lock character reference is missing.

For per-scene generated music and SFX, the compiler also writes the originating
`scene_id`. The initial `start_sec` and `duration_sec` remain useful planning
data, but once voiceover is generated Obify can realign those cues to the
measured scene timeline during build.

Repeated generated music or SFX prompts are reused when the generation
signature matches. The signature includes asset type, provider, model, prompt,
and generation duration. In that case, later cues keep their own `scene_id` and
timing metadata but point to the first matching audio file, so Obify pays for
one generation and reuses it in multiple scene positions.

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
