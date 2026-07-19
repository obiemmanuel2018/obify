# Approved Market Signals

Phase 24 adds deterministic topic-level diagnostics over a fresh Phase 23
evidence map. These values are explicitly labeled as Obify-derived metrics;
they are not YouTube metrics, rankings, recommendations, or proof of private
competitor performance.

The feature fails closed. It is unavailable unless an active approval record
permits each requested metric family and the source catalog was collected under
the same approval ID, API project, policy version, and approved family list.

## Policy Boundary

YouTube's default Developer Policies prohibit creating new or derived metrics
from API Data. The additional derived-metrics allowance applies only to audited
analytics use cases that explicitly requested and received permission. Approved
statistical and derived data may be retained for up to 36 months, while titles,
descriptions, creator names, and comment text remain subject to the normal
30-day refresh/deletion boundary.

Authoritative references:

- [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- [Additional policies for derived metrics and data storage](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [Complying with YouTube's Developer Policies](https://developers.google.com/youtube/terms/developer-policies-guide)

An Obify approval YAML records permission; it does not grant permission by
itself. Its identifiers must describe the approval actually issued for the API
project.

```yaml
schema_version: 1
approval_id: youtube-analytics-approval-2026
api_project_id: obify-market-project
approved_use_case: Market analytics for creator topic research
effective_date: 2026-06-01
policy_version: youtube-derived-metrics-2026-06
source_reference: compliance/youtube-approval.pdf
approved_metric_families:
  - market_interest
  - breakout
  - persistence
  - saturation
  - whitespace
  - evidence_confidence
statistical_retention_days: 1095
metadata_refresh_days: 30
status: active
```

Configure the path globally under `youtube.public.approval_path`. Obify limits
approved statistical retention to 1 through 1095 days.

## Workflow

After configuring a genuine active approval, collect a fresh catalog tied to
that approval, rebuild the evidence map, then calculate signals:

```powershell
obify discover market the-currency-gap --refresh
obify discover market-map the-currency-gap
obify discover market-signals the-currency-gap
```

Calculate only selected approved families:

```powershell
obify discover market-signals the-currency-gap `
  --metric market_interest `
  --metric evidence_confidence
```

`market-signals` uses existing local evidence and makes no YouTube API request.
It does not modify discovery ideas, recommendation queues, selected episodes,
production state, uploads, or publishing.

## Formula Registry

All Phase 24 values use the unit `index_0_1`, formula version `1.0.0`, exact
source record IDs, and an `available` or `insufficient_evidence` status.

### Market interest

Median percentile of each supporting video's public views-per-day rate within
its content-format cohort. Rates are log-transformed before percentile ranking.
At least two supporting records and a format cohort of at least three are
required.

### Breakout

Share of supporting records at or above the 90th percentile of their
format-relative public views-per-day cohort. It requires at least two supporting
records and cohorts of at least five. One isolated video is insufficient.

### Persistence

Share of the market profile's three equal time bands containing supporting
records. At least two records are required.

### Saturation

Mean of the cluster's share of all currently clustered records and its share of
all current query coverage. It describes current catalog coverage, not all of
YouTube.

### Whitespace

Source-language gap between exact audience phrases found in supporting
descriptions and the current supporting titles, tempered by counter-evidence
breadth. It is unavailable when the evidence map has no exact audience phrases.

### Evidence confidence

Conservative mean of source breadth, query breadth, channel breadth, and
freshness. Evidence from fewer than three records or fewer than two channels is
capped at `0.49`; limited query coverage is capped at `0.69`. This is confidence
in evidence coverage, not confidence that a topic will succeed.

## Storage And Expiry

```text
channels/<channel>/analytics/market-signals/
  current.json
  runs/market-signal-set-<id>.json
```

Signal artifacts contain aggregate formula inputs and source record IDs, but do
not copy titles or descriptions. Each signal has two lifecycle boundaries:

- `expires_at`: the earlier of source-evidence expiry and the approved derived
  artifact deletion date, after which the signal cannot support a current
  decision;
- `delete_by`: the approved maximum retention date for the derived statistical
  artifact.

An expired signal may remain as approved historical statistical evidence until
`delete_by`, but it cannot be treated as current market evidence.

## Phase 25 Consumer

Phase 25 is complete. See `59-channel-relative-opportunity-decision.md`. It
combines fresh market evidence and approved signals with channel strategy, prior episodes,
accepted lessons, authorized same-window performance, and production
constraints. It returns one strongest opportunity, alternatives, manual
review, or insufficient evidence, while preserving explicit creator selection.
