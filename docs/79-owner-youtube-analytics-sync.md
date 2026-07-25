# Owner YouTube Analytics Synchronization

Obify can download read-only performance evidence for the channel connected through
Google OAuth.

## Creator Workflow

Connect once:

```powershell
obify youtube connect <channel>
```

Then use the normal creator command:

```powershell
obify next-video <channel>
```

`next-video` checks the connected owner channel automatically. It reuses the current
saved window before creating a Google API client and synchronizes only when the
configured window has changed. The default covers a rolling 90-day window ending two
days before the current date, reducing incomplete trailing data.

The explicit `obify youtube sync <channel>` and `obify youtube status <channel>` commands
remain available for inspection, custom windows, and troubleshooting.

## What Is Collected

For up to 500 videos in the window, Obify normalizes:

- Views.
- Watch time.
- Average view duration.
- Average percentage viewed.
- Subscribers gained and lost.
- Likes, comments, and shares.
- Video title, publish time, and duration.

A separate audience geography snapshot stores country-level views, view share, watch
time, average view duration, and average percentage viewed.

The targeted YouTube Analytics API does not provide thumbnail impressions, impressions
CTR, or a detailed retention curve through this sync. Those fields remain explicitly
missing rather than being estimated.

## Cache And Refresh

A successful sync stores a small state pointer and an immutable manifest. Running the
same window again reuses that manifest before Google API services are initialized.

Use `--refresh` on the creator command to deliberately refresh both public market and
connected owner evidence:

```powershell
obify next-video <channel> --refresh
```

For owner-only troubleshooting, `obify youtube sync <channel> --refresh` remains
available.

Use another rolling window or an explicit date range when needed:

```powershell
obify youtube sync <channel> --days 30
obify youtube sync <channel> --start-date 2026-04-01 --end-date 2026-06-30
```

`--start-date` and `--end-date` must be supplied together. Date windows cannot exceed 3650
days or end in the future.

For prompt-free automation:

```powershell
obify youtube sync <channel> --json
```

## Global Settings

Advanced defaults live in global `settings.yaml`:

```yaml
youtube:
  max_retries: 3
  owner:
    client_secrets_file: C:/Users/YourName/.config/obify/youtube-oauth-client.json
    lookback_days: 90
    reporting_lag_days: 2
    max_videos: 500
```

These values are machine-level settings. Do not put OAuth client files or credentials
inside a channel workspace.

## Stored Artifacts

Obify writes:

```text
analytics/api/sync-state.json
analytics/api/syncs/<sync-id>.json
analytics/api/raw/<sync-id>/response.json
analytics/api/geography/<snapshot-id>.json
analytics/snapshots/<video-id>/<snapshot-id>.json
```

The raw response is retained for auditability but never contains OAuth tokens or
client secrets. Refresh credentials remain in the operating system keyring.

Normalized video snapshots use the same `VideoPerformanceSnapshot` contract as manual
YouTube Studio CSV imports, so existing postmortem, baseline, and learning tools can
read them without a parallel data model.

## Current Boundary

Synchronization makes genuine owner performance available inside Obify. The next
`obify next-video <channel>` or `obify strategy recommend <channel>` run builds a
channel-relative profile from the latest comparable sync cohort and may reorder close
opportunities.

The profile compares each upload with the channel's own median views, watch time,
average percentage viewed, subscriber conversion, and available engagement. Candidate
topics are matched to related past uploads, while audience-country alignment is used
only as a small supporting signal. Obify does not mix different observation windows.

Owner evidence has a maximum recommendation weight of 15%, reduced further by evidence
coverage and topic similarity. At least three comparable uploads are required. One
related upload caps evidence confidence, and no related upload leaves the market rank
unchanged. This evidence describes what has worked on this channel; it is not market
demand or a prediction of future views.

Creator cards show a `Your channel evidence` line. JSON output includes the owner
evidence status, channel-relative fit, evidence coverage, explanation, and supporting
video titles. A new sync changes the owner profile fingerprint, invalidating the queue
and previews while preserving reusable YouTube market scans and evidence analysis.

Synchronization still never approves lessons, edits channel strategy, selects a video,
creates an episode, or starts production automatically.

## Goal Reached

The owner analytics workflow is complete: one Google connection enables automatic
read-only synchronization, channel-relative recommendation influence, creator-facing
explanations, cache reuse, and explicit provenance. A disconnected or temporarily
unavailable owner connection never blocks public-market recommendations. Obify reports
one corrective command and continues with saved and public evidence.
