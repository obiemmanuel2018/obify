# Next-Video Recommendations

Obify can turn durable channel memory and already-saved discovery ideas into an
explainable next-video queue. The advanced `strategy recommend` workflow is local and
deterministic: it does not call YouTube or silently choose a topic, but it can read
previously synchronized owner analytics from the channel workspace.

## Inputs

The recommendation engine combines available inputs from:

- manual opportunities in `strategy/channel-strategy.yaml`
- active and experimental entries in `strategy/topic-map.yaml`
- saved discovery ideas in `cache/discovery/ideas.json`
- existing episode topics under `videos/`
- the previous recommendation queue
- the latest comparable owner analytics cohort, when available

Missing discovery data is allowed. A channel can operate entirely from manual
memory. Exact candidate topics from multiple sources are merged while retaining
their origins and evidence identifiers.

## Creator Command And Automatic Analytics

`obify next-video <channel-id>` checks a connected owner channel before ranking. It
reuses the current analytics window without constructing a Google client, or downloads
the configured rolling window when needed. `--refresh` deliberately refreshes both
public market evidence and connected owner analytics. Missing or broken OAuth remains
optional: Obify reports one corrective command and continues with saved and public
evidence.

## Queue Workflow

Generate or refresh the queue:

```powershell
obify strategy recommend <channel-id>
obify strategy recommend <channel-id> --limit 15
obify strategy recommend <channel-id> --duplicate-threshold 0.85
```

This writes `strategy/next-video-queue.yaml`. Each item includes its component
scores, overall score, confidence, rationale, rank, source metadata, and any
duplicate reference. A previous queue version is archived under
`strategy/history/` whenever the queue changes.

Recommendation does not select a new topic. For a current public-market shortlist,
create side-by-side creative previews before deciding:

```powershell
obify strategy preview <channel-id> --limit 3
```

This writes generated system output to `strategy/opportunity-previews.yaml` and
does not change the queue. Selection remains a separate, explicit command:

```powershell
obify strategy select <channel-id> <opportunity-id>
```

Only one opportunity can have `status: selected`. Rejected duplicates and
already-produced items cannot be selected. Refreshing the queue preserves an
existing explicit selection when that opportunity remains available.

## Scoring

Eligible opportunities are ranked with these default positive weights:

| Factor | Weight |
| --- | ---: |
| Strategic fit | 0.25 |
| Audience demand | 0.20 |
| Packaging strength | 0.15 |
| Channel authority | 0.15 |
| Novelty | 0.10 |
| Retention potential | 0.10 |
| Timeliness | 0.05 |

Production effort has a `0.10` penalty weight and saturation risk has a `0.20`
penalty weight. Unknown positive factors are omitted instead of guessed;
confidence reports how much of the configured positive weight had usable
evidence. This keeps a sparse manual channel usable without pretending its
evidence is complete.

Weights can be overridden per channel without changing the scaffold:

```yaml
intelligence:
  opportunity_weights:
    strategic_fit: 0.30
    audience_demand: 0.25
    timeliness: 0.00
```

Unspecified factors retain their defaults. Unknown factor names, negative
weights, and configurations with no positive scoring weight are rejected.

## Owner Performance Adjustment

When at least three comparable owner snapshots exist, Obify builds a channel-relative
profile from the latest observation window. It compares views, watch time, average
percentage viewed, subscriber conversion, available engagement, and a small
audience-country alignment signal. Similar past uploads can move close candidates, but
the adjustment is capped at 15% and reduced when evidence coverage or title relevance
is weak.

Owner performance is never labeled market demand and is not a success forecast. One
related upload has capped confidence; no related upload leaves the score unchanged.
The queue records the profile ID, formula version, source snapshot IDs, pre-adjustment
score, component fit, explanation, and unknowns for auditability.

## Duplicate Protection

Before ranking, Obify compares each opportunity with existing episode topics and
the previous queue. Similarity at or above the configured threshold marks the
candidate as rejected, records `duplicate_of` and `duplicate_similarity`, and
sets its overall score to zero. The default threshold is `0.82`.

The check is intentionally deterministic and explainable. It is a strong first
line of protection against repeating a topic, not a semantic replacement for
creator judgment.

## Inspection and Production Handoff

```powershell
obify strategy inspect <channel-id> --json
```

Inspection reports the queue version, counts, generation time, source memory
version, and selected opportunity. Once explicitly selected, the opportunity is
loaded into channel memory and becomes the `EpisodeStrategyBrief` used at the
strategy boundary of the production pipeline.

Phase 15 now expands that handoff so the production brief, retention plan,
script, visual direction, publisher, and alignment checks all consume the
selected strategy consistently. See `docs/48-strategy-aware-production.md`.
