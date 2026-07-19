# Market Intelligence Foundation

Phase 21 establishes the contracts and safety boundaries for public YouTube
market intelligence. It does not make network requests, calculate public-data
derived market scores, or change production behavior.

## What It Adds

- immutable market-profile, public-record, approval, evidence-bundle, and
  opportunity-decision contracts;
- a dedicated `obify.intelligence.market` package;
- deterministic market-profile validation;
- `catalog` and `approved_analytics` modes that fail closed;
- a global public YouTube API-key setting outside channel artifacts;
- public-record TTL settings capped at 30 days in catalog mode;
- a zero-network query and request-count plan;
- `recommended`, `manual_review`, and `insufficient_evidence` decision outcomes;
- mandatory creator selection for every recommendation.

## Market Profile

Create `strategy/market-profile.yaml` inside the channel:

```yaml
schema_version: 1
channel_id: the-currency-gap
niche: practical personal finance and hidden money losses
audience: working adults who want to understand where their money disappears
language: en
regions: [US, GB, CA]
formats: [long_form]
horizon_days: 120
seed_topics:
  - hidden recurring expenses
  - lifestyle inflation
seed_queries:
  - why small fees keep people poor
exclusions:
  - individualized financial advice
tracked_channel_ids: []
objectives:
  - Find urgent, evidence-rich problems with a differentiated teaching angle
max_queries: 20
```

Supported formats are `long_form`, `shorts`, `live`, and `all`. The `all`
format cannot be combined with another format. Regions use two-letter country
codes. At least one topic seed, explicit query, or tracked channel is required.

## Global Settings

The public API key belongs in global settings or the
`OBIFY_YOUTUBE_PUBLIC_API_KEY` environment variable. It must not be written to a
channel YAML file.

```yaml
youtube:
  public:
    api_key: null
    search_request_limit: 100
    data_request_limit: 1000
    record_ttl_days: 30
    max_results_per_query: 25
    max_pages_per_query: 1
    approval_path: null
```

The environment variable overrides the YAML key. Obify never includes the key
in the dry-run plan or CLI output.

## Dry Run

```powershell
obify discover market the-currency-gap --dry-run
obify discover market the-currency-gap --dry-run --json
```

The plan reports exact query dimensions, estimated search and enrichment
request counts, configured request limits, TTL, compliance mode, and warnings.
It always reports `live_requests: 0` in Phase 21. Running without `--dry-run`
fails explicitly.

## Compliance Modes

Without an approval record, Obify uses `catalog` mode. Catalog mode may later
collect and display current public records with attribution, but it cannot
calculate custom public-data-derived momentum, breakout, saturation,
engagement, or composite market scores.

An approval record is separate from channel configuration and must identify:

- approval ID and API project;
- approved use case and effective date;
- policy version and source reference;
- explicitly permitted metric families;
- approved statistical retention;
- public metadata refresh interval;
- active, suspended, or revoked status.

Configuring a missing or malformed approval file is an error. Suspended,
revoked, or future-effective records remain in catalog mode. Even an active
record permits only its named metric families.

## Agent Boundary

No agent is invoked during collection planning. Deterministic code owns profile
validation, policy gates, query dimensions, request estimates, and evidence
lifecycle. Later specialist agents may interpret collected evidence, cluster
topics, compare opportunities, and explain strategic judgment. Agents cannot
invent source records, enable a compliance mode, or bypass creator selection.

## Next Phase

Phase 22, the Public YouTube Market Scanner, is complete. Its implementation is
documented in `56-public-youtube-market-scanner.md`. The next phase is Phase 23,
Topic Clustering and Evidence Map. It adds source-linked topic interpretation,
query and channel diversity, counter-evidence, content-format separation,
bounded audience-language evidence, and typed discovery adapters. Catalog mode
will still produce no custom market score.
