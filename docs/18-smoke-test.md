# Smoke Test

Obify includes two smoke paths:

- `obify plan smoke` checks the intelligent planning path.
- `obify smoke run` checks provider generation, render, and QA.

## Planning Smoke

The planning smoke fixture is:

```text
examples/intelligent-plan-video
```

Free dry run:

```powershell
obify plan smoke
```

This validates the fixture, reports intelligent planner readiness, and prints a
deterministic preview. It does not call LangChain.

Live intelligent planning smoke:

```powershell
obify plan smoke --live
```

The live run calls the configured LangChain agent and may cost money. It writes:

```text
examples/intelligent-plan-video/cache/planning/plan.json
examples/intelligent-plan-video/cache/planning/intelligence.input.json
examples/intelligent-plan-video/cache/planning/intelligence.raw.json
```

## Provider Smoke

Obify also includes one official provider smoke project:

```text
examples/smoke-video
```

It is a tiny one-scene manifest that exercises the full provider generation
pipeline:

```text
voiceover -> stills -> music -> sfx -> motion -> render -> qa
```

### Free Dry Run

This command does not call providers, write generated assets, or render:

```powershell
obify smoke run
```

It prints:

- generation jobs
- provider/model routing
- estimated cost
- the exact live command
- the equivalent manual command sequence

### Live Smoke

The live smoke uses paid provider APIs.

Set provider keys first:

```powershell
$env:ELEVENLABS_API_KEY = "..."
$env:FAL_KEY = "..."
```

Then run:

```powershell
obify smoke run --live --force --max-cost 2
```

The command aborts if the estimated pending generation cost is above
`--max-cost`.

### Equivalent Manual Sequence

```powershell
obify generate readiness examples/smoke-video
obify generate cost examples/smoke-video
obify generate all examples/smoke-video --force --max-cost 2
obify render readiness examples/smoke-video
obify build examples/smoke-video --force
obify qa examples/smoke-video
```

### Expected Outputs

Generated assets:

```text
examples/smoke-video/assets/voiceover/scene-01.mp3
examples/smoke-video/assets/stills/scene-01.png
examples/smoke-video/assets/music/main-bed.mp3
examples/smoke-video/assets/sfx/soft-rise.mp3
examples/smoke-video/assets/motion/scene-01.mp4
```

Generation audit:

```text
examples/smoke-video/cache/generation/summary.json
```

Rendered MP4:

```text
examples/smoke-video/output/obify-provider-smoke-test.mp4
```

QA report:

```text
examples/smoke-video/cache/qa/report.json
```

### Notes

The smoke project is intentionally small, but it still calls real providers
when `--live` is used. Run `obify smoke run` first to check the plan and cost
without spending money.
