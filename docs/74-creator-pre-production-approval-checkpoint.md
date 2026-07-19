# Creator Pre-Production Approval Checkpoint

Status: completed on 2026-07-18.

This phase adds an explicit creator decision between an approved plan and
media production. Obify can prepare the opportunity, evidence, script, scenes,
and upload package, but it cannot begin voiceover direction or downstream
production until the current plan is approved when approval is required.

## Decision Contract

`cache/plans/preproduction-checkpoint.json` summarizes:

- the selected opportunity and viewer promise;
- script segment count and planned duration;
- source-grounding, claim, source, and bound-segment coverage;
- final title and thumbnail concepts;
- known planning spend and optional remaining-production estimate;
- readiness checks, blockers, and limitations;
- the current approval status and exact next command.

The artifact has a deterministic fingerprint over the opportunity, script,
evidence, package, cost, and checks. An approval is valid only for that exact
fingerprint. Replanning or editing any covered input makes the prior decision
stale and requires a fresh review.

## Channel Configuration

New channel scaffolds include:

```yaml
quality:
  preproduction:
    required: auto # auto | true | false
    estimated_remaining_cost_usd: null # optional creator estimate
```

`auto` requires approval for intelligence-selected opportunities and leaves
ordinary manually planned episodes compatible with the existing flow. `true`
requires approval for every episode. `false` disables this checkpoint gate.

## Creator Commands

```powershell
obify preproduction summary <episode>
obify preproduction approve <episode> --note "Approved for production."
obify preproduction request-revision <episode> --note "Explain what must change."
```

`obify plan` now ends at the checkpoint. `obify prepare`, `obify produce`, a
full `obify run`, and executable resume paths report a clear approval error
instead of entering downstream production with an unapproved plan.

This decision is separate from final publish approval. Pre-production approval
authorizes making the video; publish approval authorizes releasing the
finished video.

## Episode 11 Acceptance

The checkpoint was generated for
`11-how-families-move-money-without-a-bank` without external provider calls.
It reports:

- ready for approval;
- 12 script segments and 515 seconds planned duration;
- 123 sources, 12 claims, and all 12 segments evidence-bound;
- USD 0.5133 known planning spend;
- remaining production cost unknown rather than invented;
- approval required and awaiting the creator.

A fresh resume dry run selects `preproduction_approval` as the next stage. No
voice, image, motion, rendering, or publishing stage was started.

## Verification

- Pre-production contract and CLI regressions: 5 passed.
- Scaffold and focused integration regressions: 6 passed.
- Full suite: 672 passed.
- Ruff: clean for the changed modules and tests.

## Next Phase

**Production Cost Forecasting and Budget Guardrails** will replace the unknown
remaining-cost line with a provider-aware estimate before approval. It will
derive expected voice, image, motion, music, and review usage from the approved
plan, show a range and assumptions, warn when the configured budget is tight,
and block production when a creator-defined hard limit would be exceeded.
