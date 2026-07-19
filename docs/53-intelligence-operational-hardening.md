# Intelligence Operational Hardening

Phase 20 makes the YouTube intelligence layer dependable across upgrades,
interrupted writes, malformed evidence, and repeated runs. These controls do not
enable analytics collection or publishing. YouTube Studio CSV import remains an
explicit operator command, and lesson promotion remains a human decision.

## Safety Contract

- `obify strategy audit` is read-only.
- `obify strategy migrate` and `obify strategy recover` are dry-run by default.
- `--apply` is required before either maintenance command changes files.
- Migrations retain the original bytes under `analytics/migrations/`.
- Recovery validates backups before use and quarantines corrupt or interrupted
  files under `analytics/recovery/`.
- `obify strategy pilot` measures readiness and writes a report only. It does
  not call YouTube, run production, upload, approve, or publish.
- Public YouTube API keys remain in global settings or environment variables and
  must never be stored in channel strategy or analytics folders.

## Operator Runbook

Run the audit first:

```powershell
obify strategy audit the-currency-gap
obify strategy audit the-currency-gap --json
```

Review schema changes before applying them:

```powershell
obify strategy migrate the-currency-gap
obify strategy migrate the-currency-gap --apply
```

Review interrupted-write and corruption recovery before applying it:

```powershell
obify strategy recover the-currency-gap
obify strategy recover the-currency-gap --apply
obify strategy audit the-currency-gap
```

Measure pilot readiness without production or publishing:

```powershell
obify strategy pilot the-currency-gap
obify strategy pilot the-currency-gap --json
```

The pilot gate checks that channel strategy exists, the hardening audit has no
errors, at least two comparable performance snapshots exist, human-only lesson
promotion is preserved, and production remains independent of intelligence.

## Recovery And Rollback

1. Stop intelligence maintenance commands if an audit reports malformed files.
2. Run `recover` without `--apply` and inspect every source and target path.
3. Apply only when the proposed backup belongs to the same managed document.
4. Re-run `audit` and the command that originally failed.
5. To undo a migration, restore its byte-for-byte backup from
   `analytics/migrations/` after moving the migrated document aside.
6. Never delete `analytics/recovery/` until the restored primary has loaded and
   passed an audit.

Recovery does not guess across document types. A lesson backup cannot restore an
experiment registry, and malformed backups are skipped.

## Resource Limits

Managed YAML and JSON documents are bounded before parsing. Default operational
limits include 5 MB per managed document, 10,000 performance snapshots, 2,000
experiments, 10,000 learning events, 1,000 raw API sync artifacts, 20,000 files
per audit, and 2 GB total strategy/analytics evidence. Exceeding a loader limit
fails closed; exceeding an audit threshold produces an actionable finding.

These are safety ceilings, not retention recommendations. Archive old raw API
responses and immutable events before a channel approaches them.

## Threat Model

| Risk | Control | Residual action |
|---|---|---|
| Malformed or hostile CSV/YAML/JSON | Structured parsers, bounded reads, schema validation | Quarantine and re-import from a trusted export |
| Credential leakage into project files | OS keyring, secret-marker audit, sanitized provider errors | Revoke leaked credentials and remove the file |
| Path escape or linked evidence | `ChannelRef` containment checks and symlink audit | Replace links with regular files inside the channel |
| Resource exhaustion | File, byte, snapshot, experiment, event, and raw-sync limits | Archive evidence and rerun audit |
| Interrupted atomic write | Dry-run recovery of `.tmp` artifacts | Apply only after inspecting the proposed action |
| Corrupt or incompatible backup | Document-specific validation before restore | Restore manually from a separately verified backup |
| Stale or contradictory evidence | Comparable windows, experiment lifecycle, decay and contradiction states | Human review before accepting a lesson |
| Provider/API drift | Adapter contract tests, retry bounds, quota ledger, exception sanitization | Disable optional sync and use CSV import |
| Accidental autonomous publishing | Pilot has no production/upload path; promotion is human-only | Keep upload and approval commands separate |

## Provider Contract

Optional YouTube synchronization is isolated behind Data and Analytics API
adapters. Contract tests cover pagination, retries, date validation, quotas,
credential storage, error sanitization, traffic-source opt-out, and normalized
snapshot persistence. A provider failure cannot prevent ordinary Obify planning
or production; operators can disable sync and continue with manual memory or CSV
evidence.

## Real-Channel Pilot Checklist

1. Run `audit` and resolve every error.
2. Confirm no credential-bearing file appears below `strategy/` or `analytics/`.
3. Import two or more snapshots with the same observation window.
4. Run `pilot` and retain its JSON report under `analytics/pilots/`.
5. Create one controlled experiment and conclude it against a comparable
   baseline.
6. Review candidate lessons manually; accept only a reusable, evidence-backed
   rule.
7. Produce one episode with intelligence enabled and one with it disabled.
8. Confirm both production paths complete and neither pilot action publishes.

## Measured Pilot: The Currency Gap

A read-only pilot measurement ran on 2026-07-15 against
`D:\content\channels\the-currency-gap` with report persistence disabled. The
hardening audit passed with no findings and production independence and
human-promotion gates passed. Readiness correctly remained false because the
channel has no `strategy/channel-strategy.yaml` and no comparable performance
snapshots. No channel files were changed and no API, production, upload, or
publishing action ran.

The Phase 20 controls remain the safety foundation for the public niche
intelligence expansion in `54-public-youtube-niche-intelligence-plan.md`. Phase
21 adds the decision contract and compliance boundary before any live public
market request is implemented.

