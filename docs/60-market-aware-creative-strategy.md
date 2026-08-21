# Market-Aware Creative Strategy

Phase 26 connects an explicitly selected Phase 25 market opportunity to Obify's
existing production pipeline. It turns the selected evidence into creative
direction without treating public competitor content as a script source.

## What Changes

For a selected market opportunity, Obify builds one `MarketCreativeStrategy`
contract containing:

- the decision, evidence bundle, opportunity, and topic-cluster IDs;
- source-linked research leads and counter-evidence;
- market facts separated from Obify inferences;
- differentiation and independent-research requirements;
- script, retention, visual, and packaging implications;
- no-copying rules and deterministic review requirements;
- generation, expiry, analysis-version, and approval provenance.

The contract is attached to the episode strategy brief and travels through the
existing production brief, research, script, retention, visual, publisher, and
review handoffs. There is no parallel production pipeline.

## Operator Workflow

```powershell
obify discover market the-currency-gap --refresh
obify discover market-map the-currency-gap
obify discover market-signals the-currency-gap
obify strategy recommend the-currency-gap
```

The recommendation command does not select a topic. The creator must explicitly
select an eligible market opportunity through the established queue workflow.
Only then can `plan` or `pilot` carry that opportunity into production.

If the queue has no decision ID, or the decision, evidence map, bundle,
approval, channel, timestamps, and source records do not agree, planning fails
with a recovery command. `insufficient_evidence` decisions cannot enter
production.

## Research Boundary

Public YouTube videos are discovery and verification leads. Their URLs and
source IDs may enter the research brief, but their titles and descriptions do
not enter creative prompts. The research stage is forced to at least `standard`
for a market-aware episode, even if an upstream producer requests no research.

The researcher must independently verify factual claims with suitable sources.
Views, breakouts, clusters, and whitespace signals may justify why a subject is
interesting; they are not proof that a factual claim is true.

Counter-evidence remains visible so the writer cannot receive only supporting
signals. Missing counter-evidence produces a review warning.

## Differentiation And No Copying

The creative contract asks each production role to develop the opportunity for
this channel's audience, authority, format, and strategic gap. It forbids:

- copying or lightly paraphrasing source titles and descriptions;
- reproducing competitor scripts, thumbnail composition, branding, or visual
  identity;
- presenting a market inference as an independently verified fact;
- using one public video as the creative blueprint.

The final review checks trace continuity across production artifacts and blocks
an exact normalized title match against any selected public reference. Human
review still decides whether broader creative similarity is acceptable.

## Compatibility

When no selected market opportunity exists, Obify's established manual and
channel-memory production behavior is unchanged. Phase 26 does not call the
YouTube API, automatically select a topic, start production, upload, or publish.

## Main Code Paths

- `src/obify/domain/market_creative.py`: durable creative contract.
- `src/obify/intelligence/market/creative_strategy.py`: validation, construction,
  and episode-strategy enrichment.
- `src/obify/pipeline/stages/plan/strategy/channel_strategy_stage.py`: selected decision
  and evidence-map loading.
- `src/obify/pipeline/stages/plan/strategy/handoff.py`: downstream contract propagation.
- `src/obify/pipeline/stages/plan/research/research_stage.py`: independent-research gate.
- `src/obify/quality/market_creative_review.py`: trace and no-copying checks.

## Next Phase

Phase 27 is complete. See `61-market-calibration-and-validation.md` for replay,
stability, controlled outcome, and calibration operations.

Phase 28 is **Operational Market Intelligence**. It adds opt-in refresh schedules,
watchlists, expiry and deletion jobs, policy and approval audits, quota
monitoring, and operator controls without triggering production or publishing.
