# Optional YouTube API Sync

Phase 18 adds an explicit, read-only synchronization path for channel metadata,
video analytics, and traffic-source evidence. It is optional: planning,
production, upload, CSV import, and postmortems continue to work without Google
credentials or the YouTube dependency set.

## What It Adds

- OAuth authorization for the channel owner's account with read-only YouTube
  Data and Analytics scopes.
- Refresh credentials stored in the operating-system keyring, never in channel
  YAML, settings, logs, raw evidence, or project files.
- Incremental enumeration of the channel uploads playlist with a configurable
  lookback window and an explicit full-refresh option.
- Paginated Data API and Analytics API adapters using the maintained Google
  client libraries and bounded retries.
- A persistent local Data API quota ledger checked before every request.
- Immutable raw response artifacts and normalized performance snapshots that
  use the same contract as manual YouTube Studio CSV imports.
- Content-addressed sync and snapshot identifiers, making repeated identical
  syncs idempotent.

The production pipeline never starts a sync automatically. API failure cannot
block planning or production because synchronization only runs through the
explicit `obify youtube sync` command.

## Setup

1. In a Google Cloud project, enable the YouTube Data API v3 and YouTube
   Analytics API.
2. Configure the OAuth consent screen and create an OAuth client of type
   **Desktop app**.
3. Keep the downloaded client JSON outside the Obify repository and channel
   directories.
4. Install Obify's optional integration dependencies:

```powershell
pip install -e ".[youtube]"
```

5. Connect a channel:

```powershell
obify youtube connect the-currency-gap --client-secrets C:\secure\youtube-client.json
obify youtube status the-currency-gap
```

The browser consent flow requests only:

- `https://www.googleapis.com/auth/youtube.readonly`
- `https://www.googleapis.com/auth/yt-analytics.readonly`

Disconnecting deletes the locally stored refresh credential:

```powershell
obify youtube disconnect the-currency-gap
```

## Synchronization

The default analytics window is the 28 days ending yesterday. The normal sync
uses its saved upload cursor plus the configured lookback period:

```powershell
obify youtube sync the-currency-gap
```

Use an explicit comparable window when collecting evidence for postmortems:

```powershell
obify youtube sync the-currency-gap \
  --start-date 2026-06-01 \
  --end-date 2026-06-28
```

Useful controls:

```powershell
obify youtube sync the-currency-gap --full
obify youtube sync the-currency-gap --no-traffic-sources
obify youtube sync the-currency-gap --quota-limit 250
```

`--full` ignores the saved upload cursor for that run. It does not delete old
snapshots. `--no-traffic-sources` saves Analytics requests when source mix is
not needed.

## Non-Secret Settings

The optional system settings are operational controls only:

```yaml
youtube:
  quota_limit: 1000
  max_retries: 3
  lookback_days: 7
  include_traffic_sources: true
```

There is intentionally no token, client secret, or credential-file setting.
The quota limit is a local safety budget, not a replacement for the quota rules
configured in Google Cloud.

## Stored Evidence

For a channel at `content/channels/<channel-id>`, sync writes:

```text
analytics/
  api/
    quota/YYYY-MM-DD.json
    raw/youtube-sync-<hash>/response.json
    sync-state.json
  snapshots/<video-id>/ytapi-<video-id>-<hash>.json
```

The raw artifact contains API responses and request parameters, but never OAuth
credentials. Normalized snapshots record views, watch time, average view
duration, average percentage viewed, subscribers gained/lost, duration, and
traffic-source shares when available.

## Evidence Limits

The supported YouTube Analytics channel reports do not expose the same
thumbnail impressions and impressions click-through-rate fields shown in
YouTube Studio. API snapshots therefore mark `impressions` and
`impressions_ctr` as unknown and remain `partial`. Continue using
`obify youtube import-csv` when evaluating title and thumbnail packaging.

Analytics data can also lag or be unavailable for some videos and date ranges.
Obify records missing metrics instead of converting missing values to zero.

## Recovery

- Re-run the same sync safely after a network or API failure. A sync state is
  saved only after normalization succeeds.
- Use `obify youtube status <channel-id>` when authorization is uncertain.
- Reconnect when Google revokes the refresh token or scopes change.
- Inspect `analytics/api/quota/<date>.json` before raising the local budget.
- Use `--full` if the upload cursor is stale or a previously hidden video must
  be rediscovered.

Phase 19 adds the Experiment and Learning Engine described in
`docs/52-experiment-and-learning-engine.md`. It tracks creative variants and turns
these optional API snapshots into controlled, explainable lesson evidence.
