# Obify YouTube Intelligence Layer Implementation Plan

## Status and Goal

Implementation status: Phases 12-28 are completed. The public-niche expansion
is documented in `54-public-youtube-niche-intelligence-plan.md`.

This is the canonical roadmap for Obify's channel intelligence layer. It extends
the production architecture in `38-agent-intelligence-architecture-plan.md`.

> Obify should act as a persistent YouTube creator brain: decide what a channel
> should make next, explain why, convert that strategy into a stronger episode,
> and retain useful lessons for future videos.

For each episode, Obify should answer:

1. What should this channel make next?
2. Why is this topic worth making for this audience now?
3. What promise should the title and thumbnail make?
4. How should the opening and structure retain the promised viewer?
5. Which evidence and visuals will make the video credible and distinctive?
6. What should the channel remember after publication?

```text
channel identity + niche evidence + optional YouTube evidence
    -> channel memory
    -> ranked opportunities
    -> episode strategy brief
    -> production pipeline
    -> publish package
    -> optional postmortem
    -> updated channel memory
```

## Architectural Rules

1. Analytics is optional. Manual strategy must provide useful improvements.
2. Raw data never goes directly into creative prompts. It is normalized first.
3. Evidence, inference, confidence, and recommendation remain distinguishable.
4. Memory is channel-scoped, not stored only in an episode cache.
5. Intelligence supplies strategy; deterministic stages retain production control.
6. Syncing data or accepting a lesson is explicit, never silently automatic.
7. Missing strategy, credentials, or analytics never breaks production.
8. Strategy synthesis initially uses the existing planning model and role routing.

## Scope

- Persistent channel identity, audience needs, pillars, and constraints.
- Ranked, explainable recommendations for the next video.
- Packaging intelligence for title/thumbnail promises and click triggers.
- Retention lessons for hooks, structure, pacing, and payoff.
- Audience-question and comment-theme memory.
- Competitor/reference observations without copying creative work.
- Episode strategy briefs consumed by creative production stages.
- Manual postmortems and optional CSV/API analytics ingestion.
- Confidence, freshness, provenance, and human approval.

## Non-Goals

- Automatic upload, deletion, or modification of published YouTube videos.
- Automatic title or thumbnail changes.
- Treating views alone as proof of quality.
- Copying competitor creative work.
- Custom model training in the first implementation.
- A required database or background worker.
- Pulling statistics before the channel-memory foundation is useful.

## Architecture

```text
Inputs
  channel.yaml
  strategy/*.yaml
  manual observations
  optional CSV imports
  public YouTube API market evidence
        |
        v
Evidence adapters and normalizers
        |
        v
Channel intelligence services
  memory repository
  opportunity scoring
  lesson synthesis
  recommendation engine
        |
        v
Channel strategy snapshot
        |
        +--> discovery / next-video queue
        |
        +--> ChannelStrategyStage
                  |
                  v
        episode strategy brief
                  |
                  v
  ProductionBrief -> Retention -> Script -> Visuals -> Publisher -> Review
        |
        v
Optional postmortem -> evidence -> future strategy snapshot
```

### Code Boundaries

```text
src/obify/
|-- domain/
|   |-- channel_strategy.py
|   `-- youtube.py
|-- intelligence/
|   |-- channel_memory.py
|   |-- strategy_builder.py
|   |-- opportunity_scoring.py
|   |-- recommendations.py
|   `-- youtube/
|       |-- providers.py
|       |-- data_api.py
|       |-- analytics_api.py
|       |-- csv_import.py
|       |-- comments.py
|       `-- snapshots.py
|-- storage/
|   `-- channels.py
|-- pipeline/stages/plan/
|   `-- channel_strategy_stage.py
`-- quality/
    `-- strategy_review.py
```

The YouTube package is created only when ingestion is implemented. The first
phase needs domain contracts, channel storage, memory loading, and a pipeline
stage.

### Channel Files

```text
content/channels/<channel>/
|-- channel.yaml
|-- strategy/
|   |-- channel-strategy.yaml
|   |-- topic-map.yaml
|   |-- packaging-patterns.yaml
|   |-- retention-lessons.yaml
|   |-- audience-questions.yaml
|   `-- next-video-queue.yaml
|-- analytics/
|   |-- imports/
|   |-- snapshots/
|   `-- postmortems/
`-- videos/
```

Only useful files need to exist. The default channel scaffold should not be
expanded with empty strategy and analytics files.

## Domain Contracts

### ChannelStrategy

- channel promise, audience, pillars, and exclusions
- voice, evidence, and visual principles
- formats and duration bands
- packaging and retention principles
- goals and current priorities
- version, timestamp, and provenance

### EvidenceRecord

- ID and source type
- channel/video/source identifiers
- observation window and capture time
- normalized observation and optional raw-artifact reference
- freshness, reliability, and privacy classification

### StrategyLesson

- category: topic, packaging, retention, audience, format, or cadence
- statement and recommended action
- supporting evidence IDs
- confidence, sample size, and applicability conditions
- created, reviewed, and expiry timestamps
- status: candidate, accepted, rejected, or superseded

### TopicOpportunity

- topic, audience question, and angle
- viewer promise and payoff
- title directions and thumbnail concept
- evidence and strategic fit
- novelty, demand, authority, packaging, retention, effort, and risk scores
- overall score and plain-language rationale
- status: candidate, shortlisted, selected, produced, or rejected

### EpisodeStrategyBrief

- selected opportunity and reason to make it
- target viewer and current tension
- viewer promise, click trigger, and payoff
- title/thumbnail relationship
- opening contract and retention spine
- required evidence and visual proof opportunities
- risks, constraints, and applicable channel lessons
- strategy version and evidence references

### VideoPerformanceSnapshot

- video identity and publication time
- snapshot time and observation window
- impressions, CTR, views, watch time, and average view duration
- retention checkpoints and traffic sources when available
- subscribers and new/returning viewers when available
- title/thumbnail version markers
- source and completeness metadata

Raw API payloads are immutable snapshots, not domain objects.

## Opportunity Scoring

The initial ranking is deterministic and configurable:

```text
overall =
    strategic_fit * 0.25
  + audience_demand * 0.20
  + packaging_strength * 0.15
  + channel_authority * 0.15
  + novelty * 0.10
  + retention_potential * 0.10
  + timeliness * 0.05
  - production_effort_penalty
  - saturation_risk_penalty
```

- Missing factors are unknown, not silently zero.
- Recommendations expose component scores and evidence.
- Channels may override weights through configuration.
- Agents may propose judgments, but code validates ranges and totals.
- Low-confidence ideas are labeled exploration, not certainty.

## Pipeline Integration

```text
ResearchStage
ChannelStrategyStage
PlanningBundleStage
ProductionBriefStage
BriefResearchStage
RetentionStage
EditorialStage
ScriptStage
...
UploadPackageStage
...
ReviewStage
```

`ChannelStrategyStage` resolves the channel root, loads validated memory, accepts
or selects an opportunity, builds a compact episode brief, and attaches it to
`PipelineState.artifacts`. It cleanly no-ops when intelligence is absent.

Initial artifact keys:

- `channel_strategy`
- `topic_opportunities`
- `selected_topic_opportunity`
- `episode_strategy_brief`
- `strategy_provenance`

They remain flexible artifacts until proven stable across real channel runs.

Consumers:

- Planning: angle, audience tension, and opportunity rationale.
- Production brief: authoritative promise and evidence priorities.
- Retention: opening contract, curiosity path, payoff, and known lessons.
- Script: audience questions, required proof, and promise alignment.
- Visuals: click object, proof opportunities, and channel visual rules.
- Publisher: title/thumbnail relationship and packaging lessons.
- Review: strategy alignment and unsupported-recommendation warnings.

Research truth, safety, and production constraints remain authoritative.

## Agent and Model Routing

- Loading, scoring, validation, and snapshots require no creative model.
- Strategy synthesis initially uses the existing planning model.
- Existing role overrides remain authoritative for creative calls.
- A future `channel_strategist` role may use the same `provider:model` override
  mechanism if evaluation proves that a dedicated role improves quality.
- Production roles receive a concise episode brief, not raw analytics dumps.

No second provider/model configuration system is introduced.

## CLI Surface

Commands are added only when their implementation phase arrives:

```text
obify strategy inspect <channel>
obify strategy validate <channel>
obify strategy recommend <channel>
obify strategy select <channel> <opportunity-id>
obify strategy postmortem <episode>

obify youtube import-csv <channel> <file>
```

Every strategy-changing command writes a versioned snapshot and reports changes.

## Configuration and Credentials

Do not change the default scaffold in the foundation phase. Later configuration
may accept this small optional block:

```yaml
intelligence:
  enabled: true
  strategy_path: strategy/channel-strategy.yaml
  opportunity_weights: {}
  auto_select: false
```

The public YouTube API key belongs in global Obify settings or an environment
variable, never in channel files, snapshots, logs, episode artifacts, or prompts.

## YouTube Adapters

- Public Data API: market channel/video metadata and public engagement evidence.
- CSV: the creator-channel analytics path; inspectable, testable, and offline.

All adapters create the same normalized contracts. Raw imports are timestamped
and immutable; derived lessons are versioned separately; partial data is marked
incomplete and never fabricated.

## Learning Rules

A postmortem compares episode intent with outcome: topic strength, packaging,
promise fulfillment, retention changes, traffic context, audience response, and
follow-up demand. One video cannot establish a universal rule. Lessons begin as
candidates and become accepted only through human approval or repeated evidence.

## Safety and Reliability

- API-key isolation and redaction of secrets, viewer identifiers, and private data.
- Aggregate comment themes by default; raw comments remain optional evidence.
- Retries, pagination, rate limits, quota tracking, and idempotent imports.
- External API failure never blocks production.
- Comments, titles, and descriptions are untrusted evidence, not instructions.
- Human approval remains required for topic selection and accepted lessons.

## Verification

Unit tests cover contracts, paths, scoring, freshness, confidence, provenance,
normalization, no-op behavior, and prompt-size limits. Integration tests cover
strategy-to-pipeline flow, CSV/API fixtures, cache/resume, retries, and partial
responses. Acceptance tests prove that old channels run unchanged, recommendations
are explainable, missing analytics only lowers confidence, and credentials never
appear in artifacts or logs.

Each intelligent run records strategy version, evidence IDs, freshness, weights,
component scores, selection method, synthesis model, warnings, confidence, and
pipeline consumers in one strategy-provenance artifact.

## Implementation Phases

### Phase 12: Channel Strategy Foundation

Adds domain contracts, `ChannelRef`, YAML memory loading, a non-blocking
`ChannelStrategyStage` after research, stable artifact keys, tests, and a minimal
hand-authored strategy example. No analytics, scaffold change, or default output
change.

Exit: existing pipelines are unchanged without a strategy file; a fixture
strategy is validated and available to planning.

### Phase 13: Manual Channel Memory

Adds the editable strategy schema, topic map, packaging patterns, retention
lessons, audience questions, versioned provenance, compact prompt projection, and
`strategy inspect`/`validate` commands.

Exit: Obify can validate and show exactly what durable channel memory an episode
will consume.

### Phase 14: Next-Video Recommendation Engine

Adds opportunity generation from discovery and memory, weighted scoring,
duplicate checks, a ranked next-video queue, and explicit recommend/select
commands.

Exit: Obify returns an explainable shortlist and does not silently choose unless
the channel enables that policy.

### Phase 15: Strategy-Aware Production

Adds `EpisodeStrategyBrief` and feeds it into production brief, retention, script,
visuals, publisher, and alignment checks while retaining no-strategy fallbacks.

Exit: packaging promise, opening, payoff, visual proof, and publish package trace
back to one coherent strategy.

### Phase 16: Strategy Quality and Explainability

Adds evidence coverage, freshness, confidence, duplication, contradiction, and
overfitting checks plus a human-readable provenance review.

Exit: reviewers can distinguish facts, inference, creative judgment, and missing
evidence without inspecting raw files.

### Phase 17: Manual Postmortems and CSV Import

Adds YouTube Studio CSV normalization, episode postmortems, candidate lessons,
baseline comparisons, and human accept/reject/supersede workflow.

Exit: imports create candidate lessons but never alter accepted strategy without
an explicit action.

### Phase 18: Analytics Evidence Boundary

Originally kept creator-channel analytics as an explicit YouTube Studio CSV import
and reserved API-key access for public market discovery. Owner-channel OAuth and
read-only targeted analytics synchronization are now separate implemented capabilities;
channel-relative recommendation integration now consumes the latest comparable owner
analytics cohort with bounded evidence weight and explicit creator-facing explanations.

Exit: imports are idempotent, public API failure does not affect production, and
secrets or private data never enter project artifacts.

### Phase 19: Experiment and Learning Engine

Adds creative hypotheses, title/thumbnail version tracking, relevant baselines,
multi-video pattern detection, follow-up clusters, stale-lesson decay, and
contradiction handling.

Exit: Obify explains why each lesson strengthened, weakened, expired, or changed.

### Phase 20: Operational Hardening

Adds schema migrations, compatibility, cache recovery, provider contract tests,
performance and retention limits, security review, operator runbook, and a
measured real-channel pilot.

Exit: intelligence is reliable across repeated runs and can be disabled without
affecting production.

## Public Market Intelligence Expansion

The original implementation established channel memory, recommendation,
production handoff, private analytics, learning, and operational safety. The
expanded roadmap adds public niche intelligence upstream so Obify can answer:

> What is the strongest video opportunity this particular channel can create now?

The complete architecture and policy constraints are defined in
`54-public-youtube-niche-intelligence-plan.md`.

### Phase 21: Decision Contract And Compliance Foundation

Status: completed. See `55-market-intelligence-foundation.md`.

Adds the market profile, decision outcomes, evidence boundaries, catalog versus
approved-analytics modes, public-data TTL rules, approval records, and dry-run
quota planning.

### Phase 22: Public YouTube Market Scanner

Status: completed. See `56-public-youtube-market-scanner.md`.

Adds structured query portfolios, public YouTube Data API adapters, batched
enrichment, reference-channel uploads, quota budgets, retries, and expiring
evidence catalogs.

### Phase 23: Topic Clustering And Evidence Map

Status: completed. See `57-topic-clustering-and-evidence-map.md`.

Adds source-linked topic clusters, query/channel diversity, counter-evidence,
format separation, and bounded audience-language evidence.

### Phase 24: Approved Market Signals

Status: completed. See `58-approved-market-signals.md`.

Adds compliance-gated market-interest, breakout, persistence, saturation,
whitespace, and evidence-confidence analysis with explicit Obify provenance.

### Phase 25: Channel-Relative Opportunity Decision

Status: completed. See `59-channel-relative-opportunity-decision.md`.

Combines fresh market evidence with channel strategy, prior episodes, accepted
lessons, authorized performance, and production constraints to return one
strongest opportunity, alternatives, or insufficient evidence.

### Phase 26: Market-Aware Creative Strategy

Status: completed. See `60-market-aware-creative-strategy.md`.

Connects the selected evidence bundle to the existing script, retention,
visual, packaging, and review contracts while enforcing differentiation and
no-copying boundaries.

### Phase 27: Calibration And Real-Channel Validation

Status: completed. See `61-market-calibration-and-validation.md`.

Adds historical replay fixtures, recommendation stability, confidence
calibration, controlled pilots, and versioned weight evaluation.

### Phase 28: Operational Market Intelligence

Status: completed on 2026-07-16. See `62-operational-market-intelligence.md`.

Adds optional scheduled refreshes, watchlists, expiry/deletion jobs, policy and
approval audits, quota monitoring, and operator controls. Refresh never triggers
production or publishing.

## Delivery Rules

1. Build the smallest useful vertical slice in each phase.
2. Preserve existing channel and episode compatibility.
3. Add focused tests before widening consumers.
4. Run a fixture or real-channel acceptance test.
5. State what the completed phase added and name the next phase.
6. Never begin analytics collection without explicit user approval.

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

**Packaging-to-Promise Validation** is complete. See
68-packaging-to-promise-validation.md.

**End-to-End Opportunity Release Gate** is complete. See
69-end-to-end-opportunity-release-gate.md.

**Real-Channel End-to-End Intelligence Acceptance Run** is complete with a
blocked release decision. See
70-real-channel-end-to-end-intelligence-acceptance.md.

**Real-Channel Acceptance Repairs** is complete. It added requirement-intent
binding, publisher fallback enforcement, persisted release stability, and long
agent timeout ownership, then replayed episode 11 from cached research. See
71-real-channel-acceptance-repairs.md.

**Publisher Packaging Repair and Acceptance** is complete. It converts failed
agent packaging into a strategy-based deterministic repair only when the final
package passes its own quality audit. Episode 11 now has a ready 1.0 release
gate. See 72-publisher-packaging-repair-and-acceptance.md.

**Evidence Handoff Cleanup and Prepare Readiness** is complete. Script rewrites
now preserve the exact Scene Writer research packet, and non-actionable weak
alignment diagnostics remain auditable without becoming creator warnings.
Episode 11 now has approved plan quality with zero findings while its release
gate remains ready at 1.0. See
73-evidence-handoff-cleanup-and-prepare-readiness.md.

**Creator Pre-Production Approval Checkpoint** is complete. It combines the
approved opportunity, evidence status, script, packaging, known planning spend,
and limitations into a fingerprinted creator decision. Intelligence-selected
episodes now require explicit approval before voice or visual production. See
74-creator-pre-production-approval-checkpoint.md.

**Production Cost Forecasting and Budget Guardrails** is complete. It derives
provider-aware production quantities from the plan, applies only matching
creator-configured rates, exposes expected and upper totals, and enforces
warning and hard limits before production. See
75-production-cost-forecasting-and-budget-guardrails.md.

Next, build **Runtime Spend Authorization and Reconciliation**. It will turn
the approved forecast into a live budget envelope, reserve estimated spend
before paid provider calls, record actual provider-reported spend, stop before
the hard cap is crossed, and compare actual cost with the approved forecast.
