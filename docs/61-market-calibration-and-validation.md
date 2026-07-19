# Market Calibration And Real-Channel Validation

Phase 27 evaluates whether Obify's channel-relative market decisions are
reproducible, stable, and honestly confident. It surrounds the Phase 25 decision
engine with measurement; it does not replace the engine or automatically tune it.

## Four Separate Records

### Replay fixture

A replay fixture freezes the decision, evidence-map, and signal-set hashes plus:

- channel, decision, evidence, signal, memory, and approval lineage;
- candidate order, scores, confidence, components, and penalties;
- source-record IDs without copying public titles or descriptions;
- decision, evidence, signal, and formula versions;
- the exact decision weights and recommendation thresholds;
- expiry and deletion boundaries.

The fixture proves what inputs and formulas produced a decision. A later version
can compare current artifacts with the hashes and report any mismatch.

### Stability report

Obify applies symmetric changes to one recorded decision weight at a time and
recalculates candidate ranking. It records:

- leading-bundle retention;
- recommendation-status retention;
- mean top-three overlap;
- maximum rank movement;
- every perturbation scenario and resulting order.

The report is `stable`, `advisory`, or `unstable`. It never writes the perturbed
weights back to channel configuration or decision artifacts.

### Pilot outcome

A pilot outcome connects one explicitly selected market opportunity to one
imported performance snapshot. The selected queue must still reference the same
market decision. Obify compares the target with the median of other channel
videos using the same observation window.

Supported primary metrics are impressions click-through rate, views, watch time,
average view duration, average percentage viewed, and subscribers gained. A
default 10 percent material-difference threshold returns `above_baseline`,
`inconclusive`, or `below_baseline`.

Outcomes are immutable. Recording one does not accept a lesson, modify a weight,
select a topic, start production, upload, or publish.

### Calibration report

Calibration groups resolved outcomes by confidence band, decision-analysis
version, and weight-profile ID. It reports empirical success rate and Brier
score as an evaluation proxy. Phase 25 confidence is evidence confidence, not a
guaranteed performance probability, so these values must remain advisory.

Obify refuses to call confidence calibrated when there are fewer than five
resolved outcomes or fewer than two channels. `calibrated` requires at least ten
resolved outcomes, at least three channels, and a Brier score at or below 0.20.
These gates prevent one channel or one successful video from tuning the system.

## Commands

Freeze and stress-test the current decision:

```powershell
obify strategy market-validate the-currency-gap
obify strategy market-validate the-currency-gap --json
obify strategy market-validate the-currency-gap --replay-id MARKET_REPLAY_ID
```

After importing a comparable YouTube Studio snapshot, record the outcome of the
explicitly selected opportunity:

```powershell
obify strategy market-outcome the-currency-gap `
  --opportunity-id MARKET_OPPORTUNITY_ID `
  --video-id YOUTUBE_VIDEO_ID `
  --metric views
```

Inspect one-channel evidence or aggregate every channel under the content root:

```powershell
obify strategy market-calibration the-currency-gap
obify strategy market-calibration
```

All commands are local evaluation operations. They make no YouTube API request.

## Storage

```text
channels/<channel>/analytics/market-validation/
  current-replay.json
  current-validation.json
  current-calibration.json
  replays/
    market-replay-<id>.json
  outcomes/
    market-outcome-<id>.json
```

Replay fixtures preserve compact hashes, IDs, formulas, and scorecards rather
than retaining public content beyond its policy lifecycle. Phase 28 owns expiry
and deletion operations.

## Safety Boundaries

- A replay fails when decision, evidence, signal, channel, or approval lineage
  differs.
- Stability tests operate on copies of recorded weights.
- Outcomes require explicit selection and comparable same-window baselines.
- Inconclusive outcomes do not become calibration successes or failures.
- Duplicate outcome IDs are immutable and cannot be silently rewritten.
- Calibration never promotes lessons or updates production configuration.
- Reports explicitly record that no production or publishing was triggered.

## Main Code Paths

- `src/obify/domain/market_validation.py`: replay, stability, outcome, and
  calibration contracts.
- `src/obify/intelligence/market/validation.py`: deterministic evaluation.
- `src/obify/intelligence/market/validation_store.py`: immutable outcome and
  replay persistence.
- `src/obify/app/cli/market_validation_commands.py`: operator commands.

## Completed Next Phase

Phase 28, **Operational Market Intelligence**, is complete. It adds opt-in due
refreshes, watchlists, expiry and deletion jobs, approval and policy audits,
quota monitoring, sanitized exports, and operator controls. See
`62-operational-market-intelligence.md`. The immediate next step is a controlled
real-channel rollout; refresh remains separate from creator selection,
production, upload, and publishing.
