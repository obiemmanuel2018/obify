# Generation Readiness

Generation readiness is the preflight step between manifest compilation and
paid provider calls.

```powershell
obify script validate episode-folder-name
obify plan episode-folder-name
obify manifest compile episode-folder-name --force
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
obify generate all episode-folder-name --max-cost 10
```

## What It Checks

`obify generate readiness` reads the current `manifest.yaml`, builds the same
generation plan used by `generate all`, and reports whether the episode is safe
to send to providers.

It checks:

- generated asset counts by family: voiceover, still, motion, music, and SFX
- pending/skipped status counts
- provider routing for each pending job
- required API key environment variables
- required prompt/text fields
- output folders that do not exist yet
- motion source images, including still images planned earlier in the same run

Generated motion is allowed to reference a still image that does not exist yet
when that still image is also a generated asset in the same manifest. The
pipeline generates stills before motion, so this is a valid dependency.

## Provider Keys

The default production providers require these environment variables:

```powershell
$env:ELEVENLABS_API_KEY = "..."
$env:FAL_KEY = "..."
```

Provider key names can be changed in `config/settings.example.yaml` under:

```yaml
generation:
  providers:
    elevenlabs:
      api_key_env: ELEVENLABS_API_KEY
    elevenlabs_music:
      api_key_env: ELEVENLABS_API_KEY
    elevenlabs_sfx:
      api_key_env: ELEVENLABS_API_KEY
    fal:
      api_key_env: FAL_KEY
```

## Smoke Runs

For local smoke runs, use the fake provider:

```powershell
obify generate readiness episode-folder-name --provider fake
obify generate all episode-folder-name --provider fake
```

`fake` writes local placeholder outputs and does not require API keys or spend
provider credits.

## Production Runs

For production, run readiness before `generate all`. The CLI also runs the same
readiness check before non-dry-run `generate all`, so missing API keys or broken
motion dependencies fail before provider calls begin.

Use `--force` with readiness when you want existing outputs to be treated as
pending because the next generation run will overwrite them:

```powershell
obify generate readiness episode-folder-name --force
obify generate all episode-folder-name --force --max-cost 10
```
