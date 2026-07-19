# Operational Market Intelligence

Phase 28 turns the public-market intelligence layer into an observable,
operator-controlled service without making content creation automatic.

## What It Adds

- a separate channel policy at `strategy/market-operations.yaml`;
- opt-in due refreshes with a configurable interval;
- topic, query, and public-channel watchlists;
- UTC daily search and data-request budgets calculated from persisted manifests;
- catalog expiry, approval, API-project, and policy-version audits;
- alerts for missing, expired, stale, or compliance-mismatched artifacts;
- dry-run-first deletion of expired or revoked market artifacts;
- immutable operational events and credential-free status exports.

The market-operations defaults are unchanged. When no operations policy exists,
scheduling and automatic cleanup are disabled.

## New Channel Setup

A new channel starts with two credential-free, user-editable intelligence files:

- `channel-strategy.yaml` for stable channel direction;
- `market-profile.yaml` for public niche discovery.

The strategy README explains both files. Market operations are created by the
configure command, reviewed memory files are created when memory is written,
and generated evidence and analytics remain outside the setup files.

The channel scaffold also exposes the `market_researcher` role in `channel.yaml`.
Global API credentials remain outside the channel workspace.

```powershell
obify init channel <channel-id>
```

Fill the profile through the guided command. It writes a validated
`strategy/market-profile.yaml` for the channel:

```powershell
obify strategy market-profile init <channel-id> `
  --niche "practical personal finance" `
  --audience "working adults" `
  --topic "hidden fees" `
  --topic "lifestyle inflation" `
  --query "why fees keep people poor" `
  --region US
```

Use `--force` when replacing the scaffold template or an existing profile.
The YouTube public API key remains global in `settings.yaml` or
`OBIFY_YOUTUBE_PUBLIC_API_KEY`; it is never written into a channel workspace.
Run `market-ops configure` only when this channel should have scheduled public
market refreshes.

## Safety Boundary

`market-ops run` can only execute a due public YouTube evidence scan. It does not
build an evidence map, calculate market signals, choose a recommendation, select
a topic, start production, upload, or publish. Those remain separate creator-led
commands.

Obify does not install a Windows Task Scheduler, cron, or cloud-scheduler job.
An external scheduler may invoke `market-ops run` only after scheduling has been
explicitly enabled for that channel.

## Configure

Create the disabled policy with existing defaults:

```powershell
obify strategy market-ops configure <channel-id>
```

Explicitly allow due scans and set bounded budgets:

```powershell
obify strategy market-ops configure <channel-id> --schedule --refresh-hours 168 --daily-search-budget 100 --daily-data-budget 1000
```

Automatic cleanup is independently opt-in with `--auto-cleanup`. Use
`--no-schedule` or `--no-auto-cleanup` to disable either permission.

## Watchlists

Watchlist entries augment the channel's market profile only for an operational
scan. They do not rewrite `market-profile.yaml`.

```powershell
obify strategy market-ops watch <channel-id> --kind topic --value "hidden bank fees"
obify strategy market-ops watch <channel-id> --kind query --value "why banks charge fees"
obify strategy market-ops watch <channel-id> --kind channel --value "UC..."
```

Pass `--disable` with the same kind and value to retain but disable an entry.

## Audit And Run

Audit local state without network access:

```powershell
obify strategy market-ops status <channel-id> --json
```

Run one refresh only when the policy is enabled, the catalog is due, compliance
state permits it, an API key is configured, and the estimated requests fit the
remaining UTC daily budget:

```powershell
obify strategy market-ops run <channel-id> --json
```

Existing scan manifests are the quota ledger. Compliance drift blocks a due run;
an expired catalog does not, because refreshing is its remedy.

## Retention And Export

Preview deletion first:

```powershell
obify strategy market-ops prune <channel-id> --json
```

Apply exactly the bounded expired/revoked actions:

```powershell
obify strategy market-ops prune <channel-id> --apply --yes --json
```

Deletion is restricted to known public-market, signal, decision, and validation
stores. Episode and production files are outside the allowed roots.

Write a sanitized operational export:

```powershell
obify strategy market-ops export <channel-id>
```

The export contains policy, status, quota, alerts, and a cleanup preview. It does
not contain API credentials or public video records.

## Storage

```text
channels/<channel-id>/
  strategy/
    market-operations.yaml
  analytics/
    market-operations/
      current-status.json
      events/
      exports/
  cache/intelligence/public-youtube/
    current.json
    expiry-index.json
    scans/
```

## Next Step
## Intelligence Package Layout

The implementation is organized by responsibility:

```text
src/obify/intelligence/
  channel/                 # channel memory, performance, learning, experiments
  strategy/                # scoring, recommendations, projection, quality
  youtube/
    public/                # public YouTube API client
  market/
    collection/            # profiles, query plans, scans, raw evidence storage
    analysis/              # maps, signals, opportunity decisions, creative strategy
    operations/            # compliance, refresh, quota, cleanup, validation
  shared/                  # bounded IO, hardening, common safety rules
```

The stable package-level APIs remain available through
`obify.intelligence` and `obify.intelligence.market`; the reorganized paths are
implementation boundaries, not changes to the creator workflow.


The numbered architecture plan ends at Phase 28. Real-channel rollout now
continues as acceptance milestones. Channel setup, controlled public-market
collection, own-channel coverage grounding, and recommendation quality gates
are complete; see `63-real-channel-recommendation-quality-gates.md`.

**Creator-Ready Opportunity Preview** is complete. See
`64-creator-ready-opportunity-preview.md`. The next milestone is
**Preview-to-Selection Handoff**, which preserves the creator's chosen creative
and evidence contract without automating selection, production, upload, or
publishing.
