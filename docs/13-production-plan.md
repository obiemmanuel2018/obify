# Production Plan

`cache/planning/plan.json` is the local bridge between `script.md` and
`manifest.yaml`.

It answers one question: what should Obify create for this video?

## Generate A Plan

```powershell
obify plan episode-folder-name
```

Planning is local. It reads:

- `script.md`
- `obify.yaml`
- channel-level `channel.yaml` when the video lives under
  `content/channels/<channel>/videos/<video>`

It writes:

```text
cache/planning/plan.json
```

Useful checks:

```powershell
obify plan readiness episode-folder-name
obify plan smoke
obify plan episode-folder-name --dry-run
```

## Plan Shape

The plan is JSON so other tooling can inspect it before provider generation:

```json
{
  "version": 1,
  "title": "Shiphrah and Puah",
  "slug": "episode-01-shiphrah-puah",
  "source_script": "script.md",
  "scenes": [
    {
      "id": "scene-01",
      "title": "Cold Open",
      "duration": "25s",
      "voiceover": {
        "kind": "voiceover",
        "output": "assets/voiceover/scene-01.mp3",
        "text": "The king thought fear would be enough."
      },
      "still": {
        "kind": "still",
        "output": "assets/stills/scene-01.png",
        "prompt": "A dark royal court, torchlight, tense atmosphere."
      },
      "motion": {
        "kind": "motion",
        "output": "assets/motion/scene-01.mp4",
        "source": "assets/stills/scene-01.png",
        "prompt": "Slow push toward the empty throne."
      }
    }
  ]
}
```

## Script Mapping

Each scene maps to stable asset paths:

- Voiceover: `assets/voiceover/<scene-id>.mp3`
- Still image: `assets/stills/<scene-id>.png`
- Motion: `assets/motion/<scene-id>.mp4`
- Music: `assets/music/<scene-id>.mp3`
- SFX: `assets/sfx/<scene-id>.mp3`

Provider and model defaults are copied from the merged project config when
available. The merge order is channel config first, then video config overrides.

Repeated generated music or SFX with the same generation signature can collapse
to one reusable audio path during manifest compilation. The plan remains
scene-oriented for review, but the compiled manifest avoids duplicate paid
generation when prompt, provider, model, and duration match.

## Review

```powershell
obify plan inspect episode-folder-name
obify plan status episode-folder-name
```

`plan inspect` reports title, slug, scene count, asset counts, providers, models,
duration summary, missing prompts/text, and visual coverage.

`plan status` checks the handoff: `script.md`, `plan.json`, and `manifest.yaml`.
It verifies that the manifest has current plan provenance and is ready for
generation.

## Compile The Plan

After reviewing `cache/planning/plan.json`, compile it into the manifest used by
generation and rendering:

```powershell
obify manifest compile episode-folder-name --force
```

The compiler writes generated voiceover, still, motion, music, and sound effect
declarations into `manifest.yaml`. It also writes provenance with the source
plan path, plan hash, and compile timestamp. `generate all` and `build` use that
provenance to block stale or manual manifests before paid provider calls or
rendering.
