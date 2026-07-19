# Manual Postmortems and CSV Import

Phase 17 adds an optional, local learning loop. It imports aggregate YouTube
Studio CSV files, normalizes immutable video snapshots, compares an episode with
compatible channel baselines, and proposes low-confidence candidate lessons.

It does not connect to YouTube, upload anything, or automatically change channel
strategy.

## Import A CSV

Export a per-video table from YouTube Studio, then run:

```powershell
obify youtube import-csv <channel-id> <csv-file> `
  --observation-window first_7_days
```

Use a stable observation-window label such as `first_24_hours`, `first_7_days`,
or `first_28_days`. Obify compares only snapshots with the exact same non-unknown
window. This prevents a one-day result from being compared with a lifetime total.

Optional deterministic capture time:

```powershell
obify youtube import-csv <channel-id> <csv-file> `
  --captured-at 2026-07-15T12:00:00Z `
  --observation-window first_7_days
```

The importer recognizes common YouTube Studio columns for video/content ID,
title, publish time, duration, impressions, impression CTR, views, watch time,
average view duration, average percentage viewed, subscribers, and viewer counts.
Missing metrics remain `null` and are listed under `missing_metrics`; they are
never inferred as zero.

Storage:

```text
analytics/
|-- imports/       # original CSV and import manifest, content-addressed
|-- snapshots/     # normalized immutable per-video JSON snapshots
|-- postmortems/   # immutable episode comparisons
|-- history/       # prior lesson-store versions
`-- lessons.yaml   # candidate and explicitly reviewed lessons
```

Importing identical CSV bytes again reuses the original capture metadata and
snapshot IDs. Reusing the same file with a conflicting observation window fails
instead of silently reinterpreting historical evidence.

## Create A Postmortem

```powershell
obify strategy postmortem <episode-path> --video-id <youtube-video-id>
```

Use `--snapshot-id` to select a specific import. Without it, Obify uses the
latest imported snapshot for the video.

The postmortem records:

- the episode and imported snapshot identity
- production strategy opportunity and viewer promise when persisted plans exist
- median baselines from other videos with the same observation window
- relative differences for packaging, views, watch time, retention, and subscribers
- strengths, cautions, and candidate lessons tied to snapshot evidence

A single video can only create candidate lessons with low confidence and sample
size one. No baseline means no comparative lesson.

## Review Lessons

```powershell
obify strategy lessons <channel-id>
obify strategy lesson <channel-id> <lesson-id> --status accepted
obify strategy lesson <channel-id> <lesson-id> --status rejected
obify strategy lesson <channel-id> <lesson-id> `
  --status superseded --superseded-by <replacement-lesson-id>
```

Every decision creates a new `analytics/lessons.yaml` document version and
archives the prior version. Candidate and rejected lessons never enter creative
prompts. Only explicitly accepted lessons appear under `learned_lessons` in the
channel-memory projection used by future productions.

Creator-channel analytics enter Obify through this deliberate CSV and manual
postmortem workflow; it remains fully usable without credentials or network access.

