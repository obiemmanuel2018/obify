# Creator-Ready Opportunity Preview

Status: completed on 2026-07-16.

This real-channel rollout milestone turns eligible recommendation candidates into
side-by-side creative decision briefs before selection. It does not select a
topic, start production, call YouTube, or treat public video descriptions as
factual script evidence.

## Command

```powershell
obify strategy preview <channel-id>
obify strategy preview <channel-id> --limit 3
obify strategy preview <channel-id> --no-agent
```

The default path uses the configured `opportunity_strategist` agent. `--no-agent`
creates clearly labeled `needs_review` seeds rather than pretending deterministic
packaging is creator-ready.

## Inputs

The preview builder reads only existing local artifacts and channel strategy:

- the current `strategy/next-video-queue.yaml` shortlist;
- the current source-linked market evidence map;
- channel promise, audience, pillars, exclusions, and creative principles;
- quality-gate explanations and own-channel coverage classification;
- public source titles, description excerpts, record IDs, and URLs as untrusted
  discovery leads.

No approved market metrics are supplied in catalog-only mode. Demand, trends,
views, CTR, retention, and expected performance remain explicit unknowns.

## Agent Boundary

`opportunity_strategist` is a dedicated planning-model role. It is separate from:

- `market_researcher`, which owns evidence taxonomy and cannot make creative or
  performance claims;
- `producer`, `retention_director`, and `story_editor`, which build production planning after explicit selection;
- `publisher`, which packages a finished episode for upload.

The strategist returns exactly one preview per supplied opportunity. Each preview
contains:

- channel fit, target viewer, tension, promise, and click trigger;
- exactly three original title directions;
- exactly two mobile-readable thumbnail concepts;
- an opening hook and a three-to-five-beat retention path;
- differentiation from own-channel coverage and the competing shortlist;
- independent evidence requirements, creative risks, and unknowns;
- the strongest selection case and clearest selection risk.

## Safety And Validation

Obify rejects agent output that:

- omits, repeats, or invents an opportunity ID;
- repeats a title direction or exactly copies a public source title;
- returns the wrong number of titles, thumbnails, or retention beats;
- uses thumbnail overlays outside the one-to-five-word limit;
- drops source linkage or bypasses explicit creator selection.

Every accepted preview retains exact public source record IDs and URLs, coverage
classification, the matched own-channel reference when applicable, and source-linked
differentiation terms.

## Storage

```text
channels/<channel>/strategy/
  opportunity-previews.yaml
  history/opportunity-previews.v<version>.<hash>.yaml
```

The artifact is generated system output, not user configuration. It records the
queue version and evidence-map ID it was built from. Regeneration archives the
previous version.

## Scaffold

New channel scaffolds enable:

```yaml
agents:
  roles:
    opportunity_strategist: true
```

The role uses `models.creative.planning` by default. A channel can override it
without changing other creative roles:

```yaml
models:
  creative:
    roles:
      opportunity_strategist:
        model: anthropic:claude-sonnet-4-6
```

## Currency Gap Acceptance

The hardened version 2 real run used `gpt-5.5` and produced three validated `ready` previews in
about 66 seconds. It compared:

1. informal or historical banking systems outside mainstream banks;
2. exchange-rate risk for cross-border earners and businesses;
3. the personal burden of being the family provider abroad.

The preview made the tradeoff visible without choosing for the creator: exchange-rate
risk is the most immediately practical fit; informal banking is the most distinctive
systems story but has higher legal and sourcing risk; the family-provider topic has
the strongest emotional resonance but requires careful tone and practical grounding.

Queue version 11 remained unchanged and `selected_opportunity_id` remained `null`.
The complete repository acceptance suite passes: 624 tests.

## Next Rollout Milestone

**Preview-to-Selection Handoff** carries the creator's explicitly chosen preview
into the authoritative selected opportunity and episode planning contract. It
preserves the chosen title territory, thumbnail direction, hook, viewer promise,
evidence requirements, source trace, coverage differentiation, and no-copying
rules. Stale or mismatched previews fail closed, and selection remains a separate
human command.
