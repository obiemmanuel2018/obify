# Public YouTube Niche Intelligence Plan

Status: Phases 21-25 completed by 2026-07-16; Phases 26-28 remain planned. Phase 21
implementation details are in `55-market-intelligence-foundation.md`. This document expands Obify's intelligence
roadmap around one product question:

> What is the strongest video opportunity this particular channel can create now?

The answer must be channel-relative, evidence-backed, current, explainable, and
honest about uncertainty. Public YouTube evidence identifies market conditions;
private channel analytics calibrates what works for this channel; Obify's
existing strategy and production layers execute the selected opportunity.

## Product Decision Contract

The intelligence layer must return one of three outcomes:

1. `recommended`: one strongest opportunity plus ranked alternatives.
2. `manual_review`: promising evidence exists but a creator must resolve an
   ambiguity, policy boundary, or strategic tradeoff.
3. `insufficient_evidence`: Obify cannot make a responsible recommendation yet.

A recommendation must include:

- topic and differentiated angle;
- target viewer, tension, promise, payoff, and reason to make it now;
- channel fit and why this channel can credibly win;
- public evidence records with source, retrieval time, and freshness;
- known facts separated from Obify inference and creative judgment;
- competition and differentiation evidence;
- duplicate and cannibalization checks against existing channel videos;
- own-upload coverage classification (`new`, `adjacent`, or `repeat`) with an
  explicit angle delta for adjacent opportunities;
- packaging hypotheses, hook direction, retention potential, and visual proof;
- production effort, research risk, and time sensitivity;
- confidence, unknowns, counter-evidence, and expiry time;
- at least two alternatives and an explanation of why they ranked lower;
- explicit creator selection before production.

The output must never imply access to another channel's CTR, impressions,
retention, traffic sources, watch time, or other private analytics.

## Intelligence Sources

### 1. Required channel context

- channel promise and target audience;
- content pillars, exclusions, priorities, and goals;
- preferred formats and duration bands;
- evidence, visual, packaging, and retention principles;
- prior episode topics and selected opportunities;
- production capabilities and constraints.

### 2. Public YouTube market evidence

- search results for a structured query portfolio;
- video title, description, publication time, duration, category, and channel;
- public video statistics exposed by the Data API;
- public channel metadata and statistics;
- uploads from explicitly tracked reference channels;
- selected public comment threads for audience-language research;
- source URLs and retrieval timestamps.

Public evidence is market context, not proof of private performance. Searches
must use the YouTube Data API rather than scraping or downloading audiovisual
content.

### 3. Authorized channel evidence

- private YouTube Analytics for the connected channel;
- YouTube Studio CSV imports;
- same-window views, watch time, average view duration and percentage viewed;
- subscribers gained/lost and traffic-source mix;
- impressions and CTR when supplied through an available authorized source;
- controlled creative experiment outcomes.

### 4. Obify-owned evidence

- selected and rejected recommendations;
- scripts, briefs, title/thumbnail hypotheses, and production metadata;
- accepted, rejected, superseded, contradicted, and expired lessons;
- research dossiers and creator-supplied audience questions;
- human decisions and reasons.

## YouTube Policy And Compliance Gate

This subsystem must treat compliance as architecture, not documentation added at
the end.

Current YouTube policies generally prohibit API clients from creating custom
derived metrics from API Data unless the developer has accepted and been
approved for the applicable analytics/derived-metrics terms. Public
non-authorized API Data must be refreshed or deleted within 30 calendar days.
Approved derived-metrics use cases may receive different statistical-data
retention allowances, while titles, descriptions, creator names, and comment
text remain subject to refresh/deletion requirements.

Authoritative references:

- [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- [Derived metrics and data storage](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [Quota and compliance audits](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits)
- [Search API](https://developers.google.com/youtube/v3/docs/search/list)
- [Videos API](https://developers.google.com/youtube/v3/docs/videos/list)
- [Channels API](https://developers.google.com/youtube/v3/docs/channels/list)

Obify therefore needs two explicit modes:

### Catalog mode

The default before derived-metrics approval:

- fetch and display current public records with YouTube attribution;
- let the creator inspect and manually select references;
- permit existing non-YouTube/manual strategy inputs to drive recommendations;
- do not calculate public-data-derived momentum, breakout, engagement,
  saturation, channel-comparison, or composite opportunity scores;
- expire or refresh public API records within policy limits.

### Approved analytics mode

Enabled only when the operator records the applicable approval:

- calculate permitted custom metrics and topic-level evidence;
- clearly label every custom value as an Obify metric, not a YouTube metric;
- retain only the data classes and durations allowed by the approval;
- continue refreshing metadata and honoring deletion/revocation requirements;
- keep an auditable record of approval, policy version, and enabled features.

Configuration must fail closed. A boolean hidden in channel YAML is not enough;
the approval record must identify the API project, approved use case, effective
date, policy version, and permitted retention behavior.

## Target Architecture

```text
Channel strategy + market profile
                 |
                 v
          Query portfolio
                 |
                 v
    Public YouTube Data API adapter
                 |
                 v
     Fresh market evidence catalog
                 |
      +----------+-----------+
      |                      |
      v                      v
Catalog-only review    Approved market analysis
                             |
                             v
              Topic clusters and market signals
                             |
          +------------------+------------------+
          |                                     |
          v                                     v
 Existing channel memory            Authorized channel analytics
          |                                     |
          +------------------+------------------+
                             |
                             v
             Channel-relative opportunity engine
                             |
                             v
        strongest opportunity / manual review / insufficient
                             |
                             v
                 explicit creator selection
                             |
                             v
       existing strategy brief and production pipeline
                             |
                             v
                post-publication learning loop
```

## Proposed Domain Model

Add `src/obify/domain/market_intelligence.py` with immutable contracts:

- `MarketProfile`: niche, audience, language, region, formats, horizon, seeds,
  exclusions, the creator-owned public channel ID, tracked reference channels, and
  objectives.
- `MarketQuery`: query text, intent, time window, format, locale, and rationale.
- `PublicVideoRecord`: exact API fields, source time, expiry, and provenance.
- `PublicChannelRecord`: exact public channel fields and expiry.
- `MarketScanManifest`: query coverage, quotas, pages, warnings, and freshness.
- `MarketEvidenceCatalog`: normalized records without derived scores.
- `TopicCluster`: additive Obify topic label, supporting record IDs, and
  counter-evidence.
- `MarketSignal`: approved Obify-derived value with formula/version/provenance.
- `OpportunityEvidenceBundle`: all facts and inferences for one candidate.
- `VideoOpportunityDecision`: winner, alternatives, confidence, unknowns,
  expiry, and decision status.

Every derived object must carry:

- `source_record_ids`;
- `generated_at` and `expires_at`;
- `analysis_version`;
- `provenance_class`: `fact`, `inference`, or `creative_judgment`;
- `youtube_derived_metrics_approval_id` when applicable.

## Proposed Services

Add narrowly owned modules under `src/obify/intelligence/`:

```text
market_profile.py          validate channel market definition
market_queries.py          deterministic query portfolio construction
youtube_public_api.py      API-key public Data API boundary
market_scan.py             search, batch enrichment, quota and retry orchestration
market_store.py            TTL, refresh, deletion and immutable scan manifests
market_normalization.py    exact API normalization and content-type separation
topic_clustering.py        additive Obify taxonomy and supporting evidence
market_signals.py          compliance-gated derived analysis
opportunity_synthesis.py   convert clusters into candidate opportunities
opportunity_decision.py    combine market, channel, history and feasibility
```

Extend existing modules instead of duplicating them:

- `discovery_inputs.py`: retain manual discovery compatibility and add an
  adapter from fresh market candidates.
- `recommendations.py`: accept a typed market opportunity set alongside manual
  discovery and channel memory.
- `opportunity_scoring.py`: preserve current channel-relative factors; add
  evidence-backed market factors only in approved analytics mode.
- `recommendation_queue.py`: store evidence bundle IDs, freshness, and decision
  status without copying the public catalog into durable strategy files.
- `strategy_quality.py`: reject stale, unsupported, or compliance-invalid market
  claims.
- `hardening.py`: audit TTL, approval records, quota ledgers, deletion state,
  source provenance, and forbidden long-lived public records.

## Storage Layout

```text
channels/<channel>/
  strategy/
    market-profile.yaml
    market-watchlist.yaml
    next-video-queue.yaml
  cache/
    intelligence/
      public-youtube/
        current.json
        scans/<scan-id>/manifest.json
        scans/<scan-id>/search-pages/*.json
        scans/<scan-id>/videos/*.json
        scans/<scan-id>/channels/*.json
        scans/<scan-id>/comments/*.json
        expiry-index.json
  analytics/
    market-decisions/
      decision-<id>.json
    compliance/
      youtube-derived-metrics-approval.json
```

Public API payloads live in an expiring cache, not permanent channel memory.
Durable decisions contain source IDs, timestamps, reasoning, and policy state.
Retention of derived statistics must follow the recorded approval. The cache
must support refresh, deletion, revocation, and a dry-run compliance audit.

## Query Portfolio

A single niche keyword is not enough. The query planner should generate a
bounded, reviewable portfolio from the market profile:

- broad niche terms;
- audience problems and questions;
- outcomes and transformations;
- costly mistakes, myths, comparisons, and contrarian angles;
- timely developments and recurring seasonal needs;
- beginner, intermediate, and advanced intent;
- format-specific searches for long-form and Shorts;
- tracked-channel uploads;
- creator-approved seed queries.

Each query records why it exists. Queries are deduplicated, locale-aware,
content-type-aware, quota-budgeted, and deterministic for the same profile.
Search calls are cached; video and channel IDs are enriched in batches. Reference
channel uploads should use uploads playlists rather than repeatedly searching
for the same channel.

## Market Analysis Model

Approved analytics mode should evaluate evidence at topic-cluster level, never
rank ideas from one viral video. Candidate factors include:

- **coverage:** independent queries and channels supporting the topic;
- **recency:** whether evidence is current for the configured horizon;
- **market interest:** current public activity, without claiming private demand;
- **breakout evidence:** unusual public performance relative to an approved,
  clearly documented comparison method;
- **persistence:** repeated evidence across more than one time window;
- **saturation:** volume and similarity of existing coverage;
- **angle whitespace:** important audience questions or consequences not clearly
  addressed by existing titles/descriptions/comments;
- **format fit:** long-form compared with long-form and Shorts with Shorts;
- **packaging diversity:** whether the channel can communicate a distinct
  promise rather than copy a title or thumbnail;
- **channel fit:** promise, pillars, audience, authority, goals, and exclusions;
- **channel novelty:** duplication/cannibalization against existing episodes;
- **owned evidence:** this channel's same-window performance and lessons;
- **execution fit:** research burden, visual proof, production effort, and shelf
  life.

Penalties include stale evidence, one-channel concentration, weak query coverage,
format mismatch, duplicate topics, off-brand audience, excessive production
cost, legal/research risk, and unsupported claims.

Initial weights must be configurable and conservative. They must be calibrated
through fixtures, historical backtests where permitted, and controlled channel
pilots rather than chosen solely by intuition.

## Accuracy Guardrails

- Never recommend from a single viral result.
- Require evidence diversity across queries and channels for high confidence.
- Separate Shorts, live, and long-form comparisons.
- Keep exact public facts separate from every Obify inference.
- Preserve counter-evidence and explain why alternatives lost.
- Use `insufficient_evidence` rather than manufacturing certainty.
- Expire recommendations when their market evidence expires.
- Revalidate evidence before turning an old queue item into a new production.
- Do not infer competitor CTR, retention, revenue, traffic sources, or audience
  demographics.
- Do not infer sensitive traits from comments or creator metadata.
- Do not download competitor audiovisual content or imitate protected creative
  expression.
- Require explicit human selection before production.

## CLI Experience

Fit the feature into the existing command groups:

```powershell
obify discover market <channel> --dry-run
obify discover market <channel> --refresh
obify discover market <channel> --catalog-only
obify strategy recommend <channel>
obify strategy review <channel> --opportunity-id <id>
obify strategy select <channel> <opportunity-id>
obify strategy audit <channel>
```

The dry run prints query count, expected API operations, quota budget, cache
reuse, expiry actions, compliance mode, and output paths. It makes no API call.

Human output for the strongest opportunity should read like an editorial
decision, not a data dump:

```text
Strongest opportunity: <topic and differentiated angle>
Why now: <fresh public evidence>
Why this channel: <promise, audience, authority and history>
Evidence: <facts and independent sources>
Differentiation: <what current coverage leaves unresolved>
Risk: <uncertainty, saturation, research or timing>
Confidence: <level and missing evidence>
Alternatives: <two candidates and why they ranked lower>
Next: explicitly select, refresh evidence, or gather more evidence
```

## Implementation Phases

### Phase 21: Decision Contract And Compliance Foundation

Status: completed on 2026-07-15.

Adds `MarketProfile`, public/authorized/Obify evidence boundaries,
`VideoOpportunityDecision`, catalog versus approved-analytics modes, approval
records, TTL policy, API-key settings, and dry-run quota planning.

Exit:

- market profiles validate deterministically;
- the decision contract supports recommended/manual/insufficient outcomes;
- derived analysis fails closed without an approval record;
- public records carry freshness and deletion metadata;
- no production behavior changes when market intelligence is absent.

### Phase 22: Public YouTube Market Scanner

Status: completed on 2026-07-15. See `56-public-youtube-market-scanner.md`.

Adds query portfolios, public Data API adapters, search pagination, batched video
and channel enrichment, reference-channel uploads, raw manifests, retries,
quota budgets, idempotency, and expiring cache storage.

Exit:

- one explicit command produces a reproducible fresh market catalog;
- repeated scans reuse valid cached requests;
- partial failures preserve usable evidence and warnings;
- no custom market score is calculated in catalog mode.

### Phase 23: Topic Clustering And Evidence Map

Status: completed on 2026-07-15. See `57-topic-clustering-and-evidence-map.md`.

Adds normalized topic labels, cluster membership, query/channel diversity,
counter-evidence, format separation, bounded title/description language, and
typed adapters into the existing discovery system.

Exit:

- every cluster links to exact current public records;
- exact query, channel, and format memberships remain inspectable rather than
  being converted into an unapproved score;
- agent output cannot invent source IDs, omit records, or fabricate audience phrases;
- comments remain outside this phase, avoiding sensitive audience profiling.

### Phase 24: Approved Market Signals

Status: completed on 2026-07-15. See `58-approved-market-signals.md`.

Adds compliance-gated market interest, breakout, persistence, saturation,
whitespace, and evidence-confidence calculations. Every custom metric is labeled
as Obify-derived with formula, version, source records, and approval ID.

Exit:

- the phase remains unavailable in catalog mode;
- formulas are deterministic and contract-tested;
- stale or concentrated evidence lowers confidence;
- policy and retention audits pass.

### Phase 25: Channel-Relative Opportunity Decision

Status: completed on 2026-07-16. See `59-channel-relative-opportunity-decision.md`.

Combines market evidence with channel strategy, prior episodes, accepted lessons,
authorized same-window performance, production constraints, and strategic goals.
Extends the existing queue and scorecard rather than replacing them.

Exit:

- Obify returns one strongest opportunity, alternatives, or insufficient
  evidence;
- every ranking difference is explainable;
- duplicate, cannibalization, off-brand, and feasibility checks are enforced;
- selection remains explicit.

### Phase 26: Market-Aware Creative Strategy

Status: completed on 2026-07-16. See `60-market-aware-creative-strategy.md`.

Connects the selected evidence bundle to the existing episode strategy brief.
Adds differentiated angle, reference boundaries, packaging hypotheses,
must-cover evidence, hook/retention implications, and a no-copying review.

Exit:

- script, visuals, title/thumbnail, and review consume the same opportunity
  contract;
- public references inform strategy without becoming unsupported claims;
- production still works identically when market intelligence is disabled.

### Phase 27: Calibration And Real-Channel Validation

Status: completed on 2026-07-16. See `61-market-calibration-and-validation.md`.

Adds historical replay fixtures, recommendation stability tests, controlled
pilots, confidence calibration, weight/version tracking, and decision outcome
measurement.

Exit:

- evidence available at decision time can be reconstructed;
- recommendation quality is compared against channel-relative baselines;
- no metric is tuned only to one channel or one successful video;
- failures and false confidence produce explicit model changes.

### Phase 28: Operational Market Intelligence

Status: completed on 2026-07-16. See `62-operational-market-intelligence.md`.

Adds optional scheduled refreshes, watchlists, scan budgets, expiry/deletion
jobs, policy-version monitoring, approval audits, alerting, export/deletion, and
operator runbooks.

Exit:

- automatic refresh is opt-in and never triggers production or publishing;
- stale public data cannot silently drive a recommendation;
- quota, retention, deletion, and approval state are observable and recoverable.

## Test Strategy

### Contract fixtures

- recorded synthetic API pages for search, videos, channels, playlists, and
  comments;
- pagination, missing/hidden statistics, deleted/private videos, disabled
  comments, Shorts, live streams, malformed dates, and duplicate IDs;
- no live network dependency in unit tests.

### Determinism and provenance

- identical fresh evidence produces identical queries, clusters, and scores;
- every signal resolves to source records;
- no fact is silently converted into an inference;
- analysis version changes invalidate affected caches.

### Policy and security

- derived metrics fail closed without approval;
- TTL refresh/deletion behavior is tested with a controlled clock;
- revocation deletes authorized data on schedule;
- API keys and provider credentials never enter channel artifacts;
- errors cannot leak credentials or full private payloads;
- symlinks, path escape, oversized pages, and response explosions are bounded.

### Decision quality

- one viral video cannot produce high confidence;
- cross-query and cross-channel evidence raises confidence;
- stale, concentrated, or format-mismatched evidence lowers confidence;
- duplicate and off-brand candidates cannot win;
- `insufficient_evidence` is covered as a successful outcome;
- creator selection and lesson promotion remain human-only.

## Success Measures

The system is not successful because it collected many videos. Measure:

- percentage of recommendations with fresh, diverse, traceable evidence;
- percentage returning an honest insufficient-evidence outcome when warranted;
- creator acceptance rate and reasons for rejection;
- recommendation stability under small evidence changes;
- duplicate/cannibalization escape rate;
- selected-video performance against the channel's same-window baseline;
- whether top-three alternatives remain strategically credible;
- calibration: how often high-confidence recommendations justify that confidence;
- compliance, expiry, quota, and deletion failures;
- ability to disable the subsystem without affecting production.

Views alone must not define success. The market profile chooses the objective:
reach, watch time, subscriber conversion, authority, series development, revenue
support, or a weighted combination based on authorized channel evidence.

## Non-Goals

- scraping YouTube pages or downloading competitor videos;
- pretending to know private competitor analytics;
- copying titles, thumbnails, scripts, or visual identity;
- fully autonomous topic selection, production, upload, or publishing;
- using comments to profile sensitive audience attributes;
- retaining public API data indefinitely;
- ranking channels or creators in a way that encourages harassment;
- replacing creator judgment with one opaque composite number.

## Existing Work Reused

The following Phase 12-20 systems remain the downstream foundation:

- channel strategy and durable memory;
- manual discovery inputs and topic maps;
- opportunity scorecards and recommendation queues;
- duplicate detection and explicit selection;
- episode strategy briefs and production handoff;
- strategy quality and provenance reports;
- private analytics snapshots and CSV import;
- postmortems, experiments, lessons, decay, and contradiction handling;
- schema migration, recovery, resource limits, and operational audits.

The correction is architectural: public market evidence becomes the primary
upstream discovery source, while private channel analytics becomes the feedback
and calibration source.

## Immediate Next Step

The first **Real-Channel Intelligence Rollout** is complete through channel
setup, controlled catalog collection, source-linked evidence mapping,
own-channel coverage grounding, angle differentiation, and recommendation
quality gates. See `63-real-channel-recommendation-quality-gates.md`.

**Creator-Ready Opportunity Preview** is complete. See
`64-creator-ready-opportunity-preview.md`.

**Preview-to-Selection Handoff** is complete. See
65-preview-to-selection-handoff.md.

**Selected Opportunity Research Contract** is complete. See
66-selected-opportunity-research-contract.md.

**Research-to-Script Requirement Gate** is complete. See
67-research-to-script-requirement-gate.md.

Next, build **Packaging-to-Promise Validation**. It verifies that final titles
and thumbnail directions preserve the selected click promise, remain original,
and are supported by the completed script.

