# Strategy-Aware Production

Phase 15 makes an explicitly selected `EpisodeStrategyBrief` the shared creative
contract for one production run. It does not select a topic, fetch analytics, or
change channels that have no selected opportunity.

## Starting the Workflow

```powershell
obify strategy recommend <channel-id>
obify strategy select <channel-id> <opportunity-id>
obify plan <episode-path>
```

`ChannelStrategyStage` loads the selected opportunity and attaches a typed
`episode_strategy_brief` artifact. Every later consumer reads that same artifact
or the typed plans derived from it.

Immediately afterward, `AgentCreativeBriefStage` resolves the selected strategy
with channel memory, episode input, accepted lessons, and role overrides. It writes
`cache/plans/agent-creative-brief.json`; every model-backed agent receives its own
relevant projection and the same source provenance.

## Authority Rules

The producer and other creative agents may enrich missing strategy fields. They
cannot silently replace non-empty requirements from an explicit selection. Fixed
safety, evidence, schema, and role boundaries remain above all creative direction.

The selected strategy is authoritative for:

- target viewer and viewer tension
- viewer promise and click trigger
- opening contract and closing payoff
- title directions, thumbnail concept, and title/thumbnail relationship
- retention spine and applicable lessons
- required evidence and visual-proof opportunities
- risks, constraints, and evidence identifiers

The original producer and retention values remain under `strategy_application`
metadata. Reapplying the strategy is idempotent and preserves that first trace.

## Consumer Handoffs

| Consumer | Strategy effect |
| --- | --- |
| Plan Director | Receives the complete compact strategy before bundled planning. |
| Production brief | Uses the selected topic, angle, audience, promise, hook, story spine, evidence requirements, and risks. |
| Retention | Uses the opening contract, viewer tension, reveal spine, lessons, and payoff. |
| Scene writer | Receives strategy, promise alignment, required evidence, visual proof, constraints, and payoff during writing and duration repair. |
| Visual director | Receives strategy for beat, clip, and scene-batch direction; visual plans retain strategy provenance. |
| Publisher | Receives strategy alongside the finished episode; deterministic publishing also uses selected title and thumbnail directions. |
| Upload handoff | Carries the complete episode strategy and alignment contract in metadata. |
| Quality review | Checks that production, retention, script, visuals, and publishing retained the same opportunity ID. |

The shared adapter lives in `src/obify/pipeline/stages/plan/strategy/handoff.py`. It produces
three trace records:

- `episode_strategy`: the bounded creative contract supplied to roles
- `strategy_alignment`: the requirements later stages should preserve
- `strategy_opportunity_id`: the stable cross-stage identity

## Promise-to-Payoff Path

The selected strategy is merged into the existing production creative brief.
That shared promise payload now includes the viewer promise, click trigger, title
and thumbnail angles, visual click object, retention promise, opening contract,
and payoff. Scripts and visual requests retain this payload, while publishers
also receive the full episode strategy.

The Phase 15 review is advisory. It proves that the contract reached each
consumer and warns when a handoff is missing; it does not claim that metadata
alone proves the finished creative execution is strong. Phase 16 adds deeper
evidence, contradiction, confidence, and explainability checks.

## Cache Safety

Production-brief, retention, editorial, and story fingerprints include the
selected strategy payload. Visual fingerprints include the strategy-aware
production brief, and review fingerprints include the publish package. Changing
the selected opportunity therefore invalidates stale creative and visual cache
entries instead of silently reusing the previous video's direction.

The stage-cache schema also includes the role creative-brief fingerprints. Channel
memory, episode input, selected strategy, accepted lessons, and prompt-override
changes therefore invalidate affected production and intelligence work.

## No-Strategy Fallback

When no opportunity is explicitly selected:

- the strategy adapter returns existing production and retention objects unchanged
- agents receive an empty `episode_strategy` mapping
- agents still receive channel memory and episode input through the creative brief
- when channel memory is absent, title, input, audience, tone, visual identity, and constraints form the safe fallback brief
- no strategy trace checks are added

This preserves existing channels and standalone episode workflows. YouTube API
access and analytics remain optional and are not used by this phase.
