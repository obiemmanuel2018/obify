# Production Contract Map

This map supports `CREATIVE_ENGINE_PLAN.md` Gate 1.

Each creative-engine feature must attach to one of these contracts.

| Contract | Domain model | Current owner | Operational gate |
| --- | --- | --- | --- |
| ProductionBrief | `obify.domain.ProductionBrief` | Production brief stage | Gate 2 |
| ResearchDossier | `obify.domain.ResearchDossier` | Manual import, research stage provider boundary, production brief fallback | Gate 2 |
| ScriptPlan | `obify.domain.ScriptPlan` | Script stage | Gate 3 |
| VoiceoverAlignment | `obify.domain.VoiceoverAlignment` | Alignment stage, pending | Gate 4 |
| ClipPlan | `obify.domain.ClipPlan` | Clip planning stage, pending | Gate 5 |
| CharacterPlan | `obify.domain.ContinuityPlan` and character registry | Continuity stage | Gate 6 |
| AssetDecisionPlan | `obify.domain.AssetDecisionPlan` | Asset decision stage, pending | Gate 7 |
| TemplateUsagePlan | `obify.domain.TemplateUsagePlan` | Template usage stage, pending | Gate 8 |
| RenderPlan | `obify.domain.RenderPlan` | Render stage | Gate 8 |
| ReviewReport | `obify.domain.ReviewReport` | Review stage | Gate 9 |
| ApprovalRecord | `obify.domain.ApprovalRecord` | Approval command/stage, pending | Gate 9 |

## Existing Coverage

Already implemented before Gate 1:

```text
ScriptPlan
TimingPlan
AssetPlan
ContinuityPlan
TemplatePlan
RenderPlan
ReviewReport
```

Added during Gate 1:

```text
ProductionBrief
ResearchDossier
VoiceoverAlignment
ClipPlan
AssetDecisionPlan
TemplateUsagePlan
ApprovalRecord
```

## Rule

Any new implementation must identify which contract it creates, consumes, or
validates. If it does not touch one of these contracts, it is outside the current
creative-engine milestone.
