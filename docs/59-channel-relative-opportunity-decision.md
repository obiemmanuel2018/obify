# Channel-Relative Opportunity Decision

Phase 25 answers Obify's central intelligence question:

> What is the strongest video opportunity this particular channel can create now?

It extends the existing next-video queue and explicit creator-selection workflow.
It does not create a second recommendation system, select an episode, start
production, upload, or publish.

## Required Inputs

A Phase 25 decision requires all of the following:

- a current Phase 23 market evidence map;
- a current Phase 24 approved market-signal set from the same scan and map;
- the currently active approval ID, API project ID, and policy version;
- valid channel strategy and memory;
- existing episode topics and public own-channel upload titles for duplicate and
  cannibalization checks.

Accepted channel lessons and authorized same-window performance snapshots are
used when available. They are optional and appear as explicit unknowns when
absent. Performance comparisons never mix observation windows.

## Workflow

```powershell
obify discover market the-currency-gap --refresh
obify discover market-map the-currency-gap
obify discover market-signals the-currency-gap
obify strategy recommend the-currency-gap
```

When current market artifacts exist, `strategy recommend` activates Phase 25.
When they do not exist, the established manual/discovery recommendation path is
unchanged. Use `--no-market` to explicitly run that legacy path even when market
artifacts exist.

The decision command makes no public YouTube API request. It reads local
evidence, approved diagnostics, strategy memory, existing episodes, and optional
private performance snapshots.

## Opportunity Bundles

Each topic cluster becomes one `OpportunityEvidenceBundle` containing:

- exact supporting and counter-evidence record IDs;
- factual support, channel, query, and counter-evidence counts;
- cluster and approved-signal inferences;
- channel-relative creative judgments;
- generation and expiry timestamps;
- analysis version and derived-metrics approval ID.

Public source titles and descriptions are not copied into the durable decision
artifact. Signal IDs and authorized private snapshot IDs are stored separately
from public source-record IDs.

## Explainable Assessment

Every candidate records the values that explain its rank:

- `channel_fit`: strategy, audience, packaging, authority, and retention fit;
- `market_strength`: approved interest, breakout, persistence, whitespace, and
  evidence-confidence signals;
- `evidence_quality`: the approved evidence-confidence diagnostic;
- `performance_affinity`: optional topic-relative performance within one private
  channel observation window;
- `feasibility`: channel format fit and applicable accepted lessons.

Market saturation and cannibalization are explicit penalties. Every assessment
also stores reasons, unknowns, signal IDs, performance snapshot IDs, duplicate
references, confidence, and formula version through the decision analysis
version.

## Decision Outcomes

Phase 25 returns exactly one of these outcomes:

- `recommended`: one strongest bundle and at least two credible alternatives;
- `manual_review`: promising candidates exist, but confidence, ranking margin,
  feasibility, cannibalization, or alternative depth needs creator judgment;
- `insufficient_evidence`: no candidate passes the safety gates or no candidate
  has usable approved market strength and evidence confidence.

A recommendation requires at least three eligible candidates, confidence at or
above the configured threshold, and a meaningful lead over the next candidate.
Close scores deliberately become `manual_review` instead of false precision.

## Safety Gates

- Stale evidence maps or signal sets fail closed.
- Revoked, missing, or mismatched approval provenance fails closed.
- Strong duplicates are rejected and retain the matched episode, queue, or
  `youtube-own:<video-id>` reference.
- Public own-upload titles and descriptions classify each candidate as `new`,
  `adjacent`, or `repeat` without using private analytics or derived metrics.
- `adjacent` candidates remain eligible only with source-linked differentiation
  terms and receive a conservative coverage penalty; `repeat` candidates are
  rejected.
- Moderate similarity becomes a cannibalization penalty or manual review.
- Channel exclusions reject off-brand candidates.
- Format mismatches require creator review.
- Missing approved market values return `insufficient_evidence`.
- A recommendation never changes `selected_opportunity_id`.
- An existing explicit selection is preserved even when it is not the winner.

The Phase 23 market-researcher agent may help interpret source-linked topic
structure. Phase 25 scoring itself is deterministic so identical inputs and
timestamps produce the same bundles, scores, outcome, and decision ID.

Catalog-only recommendations also apply the real-channel quality gates described
in `63-real-channel-recommendation-quality-gates.md`. These record label quality,
matched channel-context terms, and one ordered rejection reason per market
candidate. Manual opportunities are not filtered by these catalog gates.

## Storage And Lifecycle

```text
channels/<channel>/analytics/market-decisions/
  current.json
  runs/market-decision-<id>.json

channels/<channel>/strategy/
  next-video-queue.yaml
```

The decision is usable only until `expires_at`, which is the earlier evidence
or signal expiry. The approved statistical artifact may remain for audit only
until `delete_by`. The queue links to the decision and evidence bundle IDs
without changing creator selection.

## Next Rollout Milestone

The real-channel recommendation gates are complete. See
`63-real-channel-recommendation-quality-gates.md`.

**Creator-Ready Opportunity Preview** is complete. See
`64-creator-ready-opportunity-preview.md`.

Next, **Preview-to-Selection Handoff** preserves the creator's chosen preview in
the selected opportunity and authoritative planning contract.
