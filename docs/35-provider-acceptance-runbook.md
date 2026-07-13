# Provider Acceptance Runbook

This runbook is for proving that Obify can use live generation providers and
reach a publish-ready output. It is separate from normal creator workflow.

Use the isolated `provider-acceptance` channel only. Do not run these fixtures
inside a production channel.

## Fixtures

```text
episode-001  Baseline connectivity proof.
episode-002  Adversarial visual-repair stress test.
episode-003  Longer clean publish-ready fixture.
episode-004  Short clean publish-ready fixture.
```

`episode-004` is the preferred quick acceptance proof. It should exercise live
image, voiceover, music, SFX, visual review, FFmpeg render, audio mix, automated
review, and human approval.

`episode-002` is intentionally hostile. It imports a known bad flowing-brook
image and asks Obify to repair it into a strict dry-streambed image. It is
useful for repair-policy calibration, but it should not be treated as the clean
publish-ready fixture.

## Channel Policy

The acceptance channel should enable:

```yaml
generation:
  image:
    enabled: true
    provider: fal
    model: fal-ai/flux-2
    reference_model: fal-ai/flux-pro/kontext/multi
    reference_argument: image_urls
    reference_mode: list
    max_reference_images: 4
    arguments:
      image_size:
        width: 1536
        height: 1024
      output_format: png
      num_images: 1
      num_inference_steps: 4
  voice:
    enabled: true
    provider: elevenlabs
    voice_id: your_elevenlabs_voice_id
    model: eleven_v3
  music:
    provider: elevenlabs
    enabled: true
  sfx:
    provider: elevenlabs
    enabled: true
quality:
  visual:
    enabled: true
    provider: openai
    model: gpt-4.1-mini
    enforce: true
    max_repair_attempts: 1
```

Credentials live in `~/.config/obify/settings.yaml`. Obify does not load
provider keys from `.env`.

## Clean Acceptance

Run the short fixture directly:

```powershell
obify run C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004 --execute-render --require-rendered-assembly
```

Or run the bundled acceptance check:

```powershell
obify acceptance clean C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance --approve --note "Clean publish-ready provider acceptance."
```

The bundled command runs `episode-004`, requires a zero-warning automated
review, prints the acceptance summary, and records approval only when the gate
is clean.

Expected result:

```text
review: passed - Review passed with 0 warning(s).
assembly: dist/final.audio.mp4
```

Use inspect for the one-screen acceptance summary:

```powershell
obify inspect C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004
```

Important lines:

```text
provider assets: total=3 placeholders=0 ...
visual quality: decisions=1 statuses=approved=1 ...
audio mix: status=mixed inputs=3 kinds=music=1, sfx=1, voiceover=1 ...
review: passed - Review passed with 0 warning(s).
publish gate: status=publish_approved technical=true creative=true publishable=true
```

Verify the generated reports:

```powershell
Get-Content C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004\cache\plans\review-report.json
Get-Content C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004\cache\reviews\audio-mix.json
Get-Content C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004\cache\plans\visual-quality-plan.json
```

The review report should have no findings. The audio mix report should include
voiceover, music, and SFX. The visual-quality plan should approve the generated
visual.

After watching the final MP4, record human approval:

```powershell
obify approve C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-004 --decision approve_with_notes --note "Clean publish-ready provider acceptance."
```

Expected gate:

```text
publish gate: status=publish_approved technical=true creative=true publishable=true
```

## Provider Failures

Provider calls can fail for reasons outside Obify: timeouts, temporary service
errors, rate limits, or model-specific misses. Treat these as provider
boundaries, not pipeline regressions.

Current expected behavior:

```text
run failed by provider: ...
```

Retry the same episode after the provider recovers. If the same provider
failure repeats, inspect the latest pipeline stage and provider artifact before
changing Obify code.

## Visual Repair Failures

If `episode-002` blocks on visual quality, that does not mean the clean
production path is broken. It means the configured image model could not satisfy
the strict repair fixture within the current attempt budget.

Useful checks:

```powershell
Get-Content C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\provider-acceptance\videos\episode-002\cache\plans\visual-quality-plan.json
```

Use `episode-002` for repair calibration decisions such as prompt hardening,
attempt budget changes, or model escalation rules. Use `episode-004` for the
clean publish-ready acceptance proof.

## Pass Criteria

A clean acceptance pass requires:

```text
final output exists
automated review passed
review warning count is 0
visual quality is approved
audio mix status is mixed
audio mix includes voiceover, music, and SFX
human approval records publish_approved
```

Anything less is either a provider boundary, a fixture-specific stress failure,
or a real pipeline issue that should be investigated from the persisted plans.
