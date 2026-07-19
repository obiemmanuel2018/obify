# Topic Clustering And Evidence Map

Phase 23 turns a fresh Phase 22 public YouTube catalog into an editorial map a
creator can inspect. It does not decide what Obify should produce next and does
not calculate demand, momentum, engagement, saturation, breakout, confidence,
or opportunity scores.

## Command

Create the map with deterministic clustering:

```powershell
obify discover market-map the-currency-gap
obify discover market-map the-currency-gap --json
```

The command requires a fresh catalog whose market-profile hash still matches.
It makes no YouTube API request. When no matching catalog exists, run:

```powershell
obify discover market the-currency-gap
```

Optionally export clusters into a separate discovery artifact:

```powershell
obify discover market-map the-currency-gap --export-discovery
```

This writes `cache/discovery/market-evidence-ideas.json`. Obify deliberately
does not overwrite `cache/discovery/ideas.json` or alter the current
recommendation queue.

## Optional Specialist Agent

Deterministic clustering is the default. A configured `market_researcher` can
interpret topic boundaries and concise audience language:

```yaml
agents:
  enabled: true
  roles:
    market_researcher: {}

models:
  creative:
    provider: openai
    planning:
      model: gpt-5.5
    roles:
      market_researcher:
        model: anthropic:claude-sonnet-4-5
```

Run it explicitly:

```powershell
obify discover market-map the-currency-gap --agent
```

The role override wins over the planning bucket and can also switch providers
with `provider:model`. The default channel scaffold is unchanged; channels opt
into this role deliberately.

`--agent-fallback block` rejects an invalid result. `--agent-fallback warn`
records the rejection and uses deterministic clustering. The configured global
agent fallback policy applies when the option is omitted.

## Evidence Contract

Every evidence item preserves:

- exact public video and channel IDs;
- title, description, publication time, and source URL;
- the queries that found it;
- a format classification of `long_form`, `short_duration_candidate`, `live`,
  or `unknown`.

Short duration remains a candidate classification, not proof that YouTube
distributed a video through the Shorts surface. Live classification uses exact
live-stream fields when available and the query format otherwise.

Every topic cluster preserves:

- exact supporting record IDs;
- exact counter-evidence record IDs when the specialist supplies them;
- exact query, channel, and format memberships;
- an inference label and summary;
- optional audience phrases that must occur verbatim in a supporting title or
  description.

Every catalog record must support exactly one cluster or be explicitly listed
as unclustered. Unknown IDs, duplicate support membership, omitted records,
support/counter overlap, and invented audience phrases reject agent output.
Public comments are not collected or interpreted in this phase.

## Storage

```text
channels/<channel>/cache/intelligence/public-youtube/
  current-evidence-map.json
  scans/<scan-id>/
    evidence-map.json

channels/<channel>/cache/discovery/
  market-evidence-ideas.json  # only with --export-discovery
```

The evidence map expires with its source catalog and enforces
`contains_derived_market_metrics: false`. Labels and summaries are explicitly
inferences; API records remain facts.

## Phase 24 Consumer

Phase 24 is complete. See `58-approved-market-signals.md`. It consumes a fresh
evidence map without modifying its source facts and emits only explicitly
approved, source-linked Obify diagnostics.

## Phase 25 Consumer

Phase 25 is complete. See `59-channel-relative-opportunity-decision.md`. It
combines the current map and approved signals with this channel's strategy,
history, learning, and production constraints while preserving explicit
creator selection.
