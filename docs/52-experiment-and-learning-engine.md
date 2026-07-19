# Experiment and Learning Engine

Phase 19 turns performance evidence into controlled, explainable learning. It
tracks what creative choice was tested, which version was actually deployed,
which comparable baseline was used, and why a lesson's confidence changed.

The engine does not publish variants, swap thumbnails, pull analytics, or accept
strategy lessons automatically. Those remain explicit operator actions.

## Operating Model

1. Register the hypothesis and creative variants before evaluating the result.
2. Publish the deployed variant through the existing production/upload process.
3. Import a comparable YouTube Studio CSV.
4. Conclude the experiment against one immutable performance snapshot.
5. Review the generated candidate or revised lesson.
6. Explicitly accept a lesson before it can influence creative production.

Every target and baseline snapshot must use the same observation window. For
example, compare `first_7_days` only with other `first_7_days` snapshots.

## Create an Experiment

Variants use `KIND:ID=VALUE`. Supported kinds are `title`, `thumbnail`, `hook`,
and `format`. Exactly one variant must be marked as deployed.

```powershell
obify strategy experiment create the-currency-gap `
  --hypothesis "A concrete dollar loss in the title improves qualified clicks." `
  --category packaging `
  --metric impressions_ctr `
  --video-id VIDEO_ID `
  --pattern-key concrete-loss-title `
  --variant "title:control=You're Losing More Than You Think" `
  --variant "title:challenger=This Fee Cost You $200" `
  --deployed-variant challenger `
  --created-at 2026-07-15
```

Available primary metrics are:

- `impressions_ctr`
- `views`
- `watch_time_hours`
- `average_view_duration_sec`
- `average_percentage_viewed`
- `subscribers_gained`

Use `--expected-direction decrease` when a lower value represents success.
Link an experiment to an existing lesson with `--lesson-id`.

## Relevant Baselines

By default, Obify uses the median of every other video with the same observation
window. Constrain the comparison when only specific videos share the topic,
format, audience, traffic profile, or publication conditions:

```powershell
obify strategy experiment create the-currency-gap `
  ... `
  --baseline-video-id COMPARABLE_VIDEO_A `
  --baseline-video-id COMPARABLE_VIDEO_B
```

The concluded outcome records the exact baseline video IDs, baseline sample
size, observed value, median baseline value, relative effect, and evidence
confidence.

## Conclude and Inspect

```powershell
obify strategy experiment list the-currency-gap

obify strategy experiment conclude the-currency-gap EXPERIMENT_ID `
  --snapshot-id SNAPSHOT_ID `
  --concluded-at 2026-07-22
```

An expected effect of at least `+10%` is `supported`; at most `-10%` is
`contradicted`; values between those thresholds are `inconclusive`. This verdict
describes the registered hypothesis, not whether the video was globally good or
bad.

## Multi-Video Learning

Experiments with the same `pattern-key` must retain the same hypothesis,
category, metric, and expected direction. Obify groups concluded experiments
and classifies the pattern as:

- `emerging`: one supporting result; another comparable test is required.
- `strengthened`: at least two supporting results without contradiction.
- `weakened`: evidence contradicts the hypothesis.
- `contradicted`: the group contains both supporting and opposing evidence.
- `inconclusive`: no result crossed the practical-effect threshold.

The learning report includes a recommended follow-up for every pattern. The top
follow-up clusters are also copied into next-video queue metadata so strategy
review can see what should be retested without silently modifying topic scores.

## Lesson Safety

Single and multi-video patterns create or update candidate lessons. They never
become accepted automatically.

```powershell
obify strategy lessons the-currency-gap
obify strategy lesson the-currency-gap LESSON_ID --status accepted
```

Two or more contradictions can demote an accepted lesson back to `candidate`,
removing it from future channel-memory projections until a person reviews it.
This is a safety action, not automatic rejection.

## Stale-Lesson Decay

Run the lifecycle refresh explicitly:

```powershell
obify strategy learn the-currency-gap --as-of 2026-07-31
obify strategy learn the-currency-gap --stale-after-days 180 --json
```

Accepted lessons whose review/creation evidence exceeds the freshness window,
or whose explicit `expires_at` has passed, return to candidate status and lose
part of their confidence. Repeated refreshes are idempotent.

## Stored Artifacts

```text
analytics/
  experiments.yaml
  learning-events/learning-<hash>.json
  learning-report.json
  lessons.yaml
```

`experiments.yaml` is a versioned registry. Learning events are immutable and
content-addressed. Each event records previous/new confidence and sample size,
evidence IDs, experiment IDs, event type, and the human-readable reason for the
change.

## Phase 20 Follow-Through

Operational hardening is complete. It adds bounded document loading, schema
migration, validated cache recovery, provider contract coverage, a security
review, dry-run maintenance commands, and a pilot-readiness report. The next
step is a real-channel dry-run pilot, not another implementation phase.
