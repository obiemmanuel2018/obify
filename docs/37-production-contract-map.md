# Production Contract Map

The V2 pipeline exposes 11 creator-visible milestones while retaining independently persisted typed contracts for recovery and inspection.

| Milestone | Primary contracts and artifacts | Gate or invariant |
| --- | --- | --- |
| `plan_foundation` | `ProductionBrief`, `ResearchDossier`, `research-not-required.json` | Research need is explicit; collected claims retain provenance |
| `story` | `RetentionPlan`, `EditorialPlan`, `ScriptPlan`, `ScenePlan` | Script and source-grounding repair are bounded internal operations |
| `plan_validation` | evidence binder, plan-quality report, `PublishPackage`, cost forecast | Factual evidence, packaging, and opportunity checks remain enforced; cost is forecast |
| plan_validation internal production gate | readiness, evidence, packaging, and production-cost forecasting | Automation continues when deterministic readiness checks pass; cost is reported |
| `voiceover` | `VoiceoverChunkPlan`, voiceover asset, `VoiceoverAlignment` | Narration media and provider timing must exist |
| `timing` | `TimingPlan`, `ClipPlan` | Voice, scenes, and clip boundaries agree |
| `visual` | `VisualPlan`, `EpisodeVisualBible`, `SceneVisualPlan`, one `ShotCard` per clip, visual `AssetRequest` records, `visual-plan.json`, `visual-plan.md` | Clip timing/coverage, framing variety, progression, evidence, generation mode, anchor IDs, and provider capacity are valid |
| `character_continuity` | `CharacterPlan`, balanced identity packs, look/location/prop `ProductionAnchorPlan`, `ContinuityPlan` | Every required anchor is technically valid and bound in provider order without silent delivery loss |
| `assets` | `AssetDecisionPlan`, `AssetPlan`, continuity-delivery proof | Cost/provenance decisions, provider delivery, and media integrity are recorded |
| `render` | optional `MotionPlan`, `RenderPlan` | Motion is internal and conditional; render failures remain blocking |
| `finalize` | `AssemblyPlan`, mixed/muxed audio, subtitle sidecars | Final MP4 includes voiceover; caption burn-in is optional |
| `review` | `ReviewReport`, creator handoff | Deterministic publishability checks precede final creator approval |

## Contract policy

Only graph-version-2 milestone snapshots and current typed contracts are supported. Removed stages, reviewer artifacts, and stage aliases are not part of rehydration or execution.

Any new implementation must identify the typed contract it creates, consumes, validates, or invalidates. Top-level stages are added only when the creator needs a new durable command or approval boundary.
