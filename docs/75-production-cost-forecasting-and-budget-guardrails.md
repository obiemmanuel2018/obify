# Production Cost Forecasting And Budget Guardrails

Status: completed on 2026-07-18.

This phase replaces the pre-production checkpoint's single manual remaining
cost with a provider-aware, plan-derived forecast and creator-controlled budget
policy. It does not call providers or invent current prices.

## Forecast Contract

`cache/plans/production-cost-forecast.json` records:

- actual planning spend already reported by providers;
- enabled production components and their configured provider/model;
- billing unit, expected quantity, upper quantity, and quantity assumption;
- creator-configured unit price and provider-match status;
- expected and upper component costs;
- expected and upper episode totals, including planning spend;
- contingency, coverage, unknown components, exclusions, and budget decision.

The forecast currently models narration characters, image generations,
motion seconds, music minutes, SFX generations, and visual-review assets.
Possible repair attempts, extra sound accents, and music overlap contribute to
upper quantities. Local rendering, storage, bandwidth, tax, subscriptions,
unresolved character references, and direct video/b-roll generation remain
explicit limitations.

## Channel Configuration

New channel scaffolds include this under `quality.preproduction`:

```yaml
cost_forecast:
  enabled: true
  contingency_percent: 20
  warning_limit_usd: null
  hard_limit_usd: null
  require_complete_pricing_for_hard_limit: true
  pricing:
    voice: {provider: elevenlabs, per_1000_characters_usd: null}
    image: {provider: fal, per_generation_usd: null}
    motion: {provider: depthflow, per_second_usd: 0.0}
    music: {provider: elevenlabs, per_minute_usd: null}
    sfx: {provider: elevenlabs, per_generation_usd: null}
    review: {provider: openai, per_asset_usd: null}
```

Prices are applied only when the pricing provider matches the production
provider. A provider change therefore makes the old rate unknown instead of
silently applying stale pricing. Changing a rate, limit, provider, quantity,
or plan also changes the pre-production fingerprint and invalidates any prior
creator approval.

## Budget Decisions

- `warning_limit_usd` reports risk but does not stop production.
- `hard_limit_usd` blocks before voice or media production when the upper
  episode estimate exceeds the limit.
- By default, a hard limit also blocks when an enabled component lacks a price,
  because Obify cannot prove the run is within budget.
- Invalid forecast configuration blocks approval and production.
- The hard-budget gate applies even when creator pre-production approval is
  disabled.

The previous `estimated_remaining_cost_usd` field remains accepted as a legacy
aggregate fallback, but new scaffolds use component pricing.

## Episode 11 Acceptance

The Currency Gap channel was migrated without guessing cloud-provider rates.
Its episode 11 forecast reports:

- 7,149 narration characters;
- 47 image generations;
- 515 motion seconds through local DepthFlow at USD 0;
- 8.5833 music minutes;
- 12 expected SFX/ambience generations;
- USD 0.5133 known planning spend;
- partial forecast coverage with no warning or hard limit configured.

The episode remains ready for creator approval. No paid production call or
approval artifact was created.

## Verification

- Forecast, budget, approval, persistence, and scaffold regressions: 13 passed.
- Full suite: 679 passed.
- Ruff: clean for changed modules and tests.

## Next Phase

**Runtime Spend Authorization And Reconciliation** will turn the approved
forecast into a live production budget envelope. Paid provider calls will
reserve estimated spend before execution, record reported actual spend after
execution, stop subsequent calls before the hard cap can be crossed, and
compare final actual cost with the approved forecast so future estimates can
be calibrated.
