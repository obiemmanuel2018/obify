# Provider Acceptance Runbook

Use provider acceptance to verify that configured image, voice, motion, music, and SFX providers satisfy Obify's current technical contracts without weakening cost or approval gates.

## Safe order

1. Run `obify plan <episode>` and inspect readiness and estimated cost.
2. Confirm the automatic production gate passes and review the advisory cost forecast.
3. Run `obify prepare <episode>` with an approved spending limit.
4. Run `obify render <episode>`.
5. Run `obify review <episode>` and complete creator review.

Do not use live paid providers in unit tests. Acceptance runs require explicit current-task approval and real credentials outside the repository.

## What to inspect

```powershell
obify inspect <episode>
```

Confirm:

- generated files exist, are non-empty, and decode correctly;
- images meet dimensions, format, and usable aspect requirements;
- provider and model provenance are recorded;
- canonical character references are technically valid and bound to every relevant request;
- providers received every required character reference;
- voiceover alignment and timing are complete;
- optional motion and enhanced audio are checked only when enabled;
- render, assembly, and deterministic review artifacts are complete;
- the final creator decision is recorded before publishing.

## Failure handling

Provider failures must remain observable and resumable. Correct credentials, settings, cost forecast, malformed media, or provider delivery problems, then rerun the current milestone. Completed provider work should be reused when its fingerprint and output remain valid.

Deleting a generated character reference creates a fresh revision and invalidates dependent outputs. Deleting a generated visual causes regeneration and downstream render invalidation.

## Pass criteria

Acceptance passes when technical provider delivery, continuity binding, timing, render integrity, cost forecasting, evidence gates, and creator approval all satisfy the current production profile.