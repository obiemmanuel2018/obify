# Production Operations

Phase 10 adds the basic operational controls needed for repeated real runs:
run IDs, JSONL operation events, cache cleanup, and provider usage reporting.

## Run IDs

Generation runs now write a `run_id` into:

```text
cache/generation/summary.json
cache/generation/<asset-type>/*.request.json
cache/generation/<asset-type>/*.result.json
```

Render runs write a `run_id` into:

```text
.state.json
```

Run IDs are timestamped and scoped by operation type, for example:

```text
generation-20260518T104500Z-a1b2c3d4
render-20260518T104800Z-e5f6a7b8
```

## Structured Operation Events

Obify writes JSON Lines events to:

```text
cache/ops/events.jsonl
```

Current events include:

- `generation.completed`
- `render.started`
- `render.completed`
- `render.failed`

Each event includes:

- `created_at`
- `event`
- `run_id`
- `status`
- `details`

This gives us a simple audit trail without introducing a database.

## Generation Usage Report

After `obify generate all`, inspect provider usage and estimated successful
cost with:

```powershell
obify generate report episode-folder-name
```

The report reads:

```text
cache/generation/summary.json
```

It groups usage by provider, model, and asset type.

## Cache Cleanup

Preview cleanup first:

```powershell
obify cache clean episode-folder-name --generation --dry-run
```

Clean selected areas:

```powershell
obify cache clean episode-folder-name --planning
obify cache clean episode-folder-name --generation
obify cache clean episode-folder-name --qa
obify cache clean episode-folder-name --ops
```

Clean all known cache areas:

```powershell
obify cache clean episode-folder-name --all
```

Known cache areas:

- `planning` -> `cache/planning`
- `generation` -> `cache/generation`
- `render` -> `cache/render`
- `qa` -> `cache/qa`
- `ops` -> `cache/ops`

The cleanup code refuses to delete targets outside the video's `cache/`
folder.

## Production Run Pattern

Use this pattern for paid provider runs:

```powershell
obify script validate episode-folder-name
obify plan episode-folder-name
obify plan inspect episode-folder-name
obify plan approve episode-folder-name
obify manifest compile episode-folder-name --force
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
obify generate all episode-folder-name --max-cost 2
obify generate report episode-folder-name
obify render readiness episode-folder-name
obify build episode-folder-name --force
obify qa episode-folder-name
obify production status episode-folder-name
obify production report episode-folder-name
```

For retries, avoid deleting generated assets first. Re-run generation without
`--force` so Obify can skip existing outputs and reuse cache metadata where it
matches the current inputs.
