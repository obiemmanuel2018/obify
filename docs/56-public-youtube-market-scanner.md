# Public YouTube Market Scanner

Phase 22 adds explicit public YouTube collection to Obify. It uses an API key
and reads public market evidence; it does not access owner-channel analytics.

The scanner produces a fresh evidence catalog. It does not calculate momentum,
breakout, saturation, engagement, opportunity, or other custom market scores.

## Configuration

Configure the public client in global settings or set
`OBIFY_YOUTUBE_PUBLIC_API_KEY`:

```yaml
youtube:
  max_retries: 3
  public:
    api_key: null
    search_request_limit: 100
    data_request_limit: 1000
    record_ttl_days: 30
    max_results_per_query: 25
    max_pages_per_query: 1
    approval_path: null
```

`max_results_per_query` is limited to 50. `max_pages_per_query` is limited to
10. Catalog-mode public records cannot be configured beyond a 30-day TTL. The
API key remains global and is never written into a channel artifact or printed.

The channel's `strategy/market-profile.yaml` controls seeds, locales, formats,
horizon, `own_channel_id`, tracked reference channels, exclusions, objectives, and
query cap. The own channel is kept distinct from competitor/reference channels. See
`55-market-intelligence-foundation.md` for an example.

## Commands

Inspect the request plan without calling YouTube:

```powershell
obify discover market the-currency-gap --dry-run
obify discover market the-currency-gap --dry-run --json
```

Run an explicit scan:

```powershell
obify discover market the-currency-gap
obify discover market the-currency-gap --refresh
obify discover market the-currency-gap --catalog-only
obify discover market the-currency-gap --max-pages 2
```

Normal runs reuse a fresh current catalog when its profile hash still matches.
`--refresh` bypasses that reuse. `--catalog-only` records catalog mode even when
an active derived-metrics approval is configured. None of these commands start
episode production or publishing.

## Collection Flow

1. Load and validate the channel market profile.
2. Build the deterministic query portfolio and local request budget.
3. Reuse a fresh matching catalog unless refresh is requested.
4. Search public videos with bounded pagination and configured locale/horizon.
5. Resolve the own channel and tracked reference channels, then enumerate their uploads playlists.
6. Enrich video IDs and channel IDs in batches of at most 50.
7. Normalize exact public fields and attach retrieval, refresh, and deletion
   timestamps.
8. Write raw API responses, an immutable manifest, a score-free catalog, the
   current-catalog pointer, and the expiry index.

One failed query, page, batch, or tracked channel does not discard evidence from
successful requests. The manifest is marked partial and records each warning.
Local ledgers stop requests before configured search or data limits are crossed.

## Cache Layout

```text
channels/<channel>/cache/intelligence/public-youtube/
  current.json
  expiry-index.json
  scans/<scan-id>/
    manifest.json
    catalog.json
    search-pages/*.json
    playlist-items/*.json
    videos/*.json
    channels/*.json
```

The catalog contains:

- exact normalized public video and channel records;
- query-to-video and tracked-channel-to-video source mappings;
- an explicit own-channel identity used for upload coverage grounding;
- YouTube attribution;
- profile hash, retrieval time, expiry, and manifest paths;
- an enforced `contains_derived_market_metrics: false` marker.

Raw responses make the run reproducible without pretending that Obify owns or
permanently controls the source data. Expired catalogs are never reused.
Scheduled cleanup and policy audits remain Phase 28 work.

## Format Boundary

The YouTube Data API's short-duration search filter is not proof that a video
was distributed through the Shorts surface. Obify records this limitation as a
warning. Reliable long-form, Shorts, and live separation is added during Phase
23 normalization and evidence mapping.

## Agent Boundary

Phase 22 is deterministic collection. Agents do not choose winners from raw
results and cannot mutate API facts. Agent intelligence begins consuming these
catalogs in Phase 23, where source-linked topic clusters, evidence diversity,
counter-evidence, and format-aware market maps are created.

## Phase 23 Consumer

Phase 23 is complete. See `57-topic-clustering-and-evidence-map.md`. It consumes
a fresh catalog without another API call and produces a source-linked editorial
taxonomy. The optional specialist agent cannot alter API facts or add scores.

## Phase 24 Consumer

Phase 24 is complete. See `58-approved-market-signals.md`. Approved scans now
carry the exact approval ID, API project, policy version, and metric families;
a mismatch forces a fresh collection before derived analysis.

## Next Phase

Phase 25 is Channel-Relative Opportunity Decision. It combines fresh market
evidence with channel-specific fit, history, learning, and feasibility.
