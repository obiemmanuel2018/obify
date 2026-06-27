# Agent Intelligence Architecture Plan

## Purpose

This document defines how Obify should wire agent intelligence into the clean V2
production system.

The goal is not to make Obify an uncontrolled agent swarm. The goal is to make
Obify a reliable production engine with a strong creative brain.

```text
Agents decide what the video should become.
Pipeline stages execute those decisions reliably.
Domain contracts are the boundary between them.
```

This plan covers the work needed to make Obify produce high-quality YouTube
videos from an idea, story, news item, research topic, script, media folder, or
After Effects template.

## Final Architecture Decision

Obify V2 should use this model:

```text
Creative Intelligence Layer
  -> typed production contracts
Deterministic Production Pipeline
  -> validated artifacts
Provider Layer
  -> generation/rendering tools
Quality Layer
  -> review, repair, approval
```

Agents must not directly mutate files, run render commands, invent paths, or
silently skip failed requirements. Agents produce structured intent. Stages
validate and execute that intent.

## Non-Negotiable Product Requirements

Obify must support:

```text
idea to final video
research to final video
news to final video
story to final video
Bible/history/documentary videos
faceless YouTube storytelling
FFmpeg-only rendering
After Effects/Nexrender rendering
hybrid FFmpeg + AE rendering
voiceover-timed clips
character continuity
template-aware visual generation
asset reuse before generation
professional audio mix
automated review and human approval
```

Obify must avoid:

```text
free-text agent outputs
guessing timing after voiceover exists
generating visuals before knowing template needs
generating character scenes before references exist
regenerating paid assets without an explicit decision
duplicated stage responsibilities
agents doing low-level execution work
old V1 planning/development structure returning as the source of truth
```

## Target User Workflow

The desired user experience:

```text
1. User creates or selects a channel.
2. User gives Obify an idea, story, news item, document, or script.
3. Obify researches if needed.
4. Obify creates a production brief.
5. Obify writes or improves the script.
6. Obify generates voiceover and locks real word timing.
7. Obify plans scenes and timed clips.
8. Obify chooses visual style and templates.
9. Obify creates or reuses character references.
10. Obify chooses existing media where suitable.
11. Obify generates only missing assets.
12. Obify renders with FFmpeg, AE/Nexrender, or hybrid mode.
13. Obify mixes audio.
14. Obify reviews the result.
15. Human approves or requests repair.
16. Obify produces the final publish-ready MP4.
```

## Agent Roles

### Research Agent

Owns:

```text
source discovery
source summary
claim extraction
uncertainty tracking
visual research opportunities
```

Output contract:

```text
ResearchDossier
```

The Research Agent must be used for factual, historical, news, documentary,
educational, biographical, geopolitical, medical, legal, financial, and
source-grounded videos.

### Producer Agent

Owns:

```text
video intent
audience
format
angle
hook
duration target
truth sensitivity
risk level
production route
```

Output contract:

```text
ProductionBrief
```

The Producer Agent decides what kind of video Obify is making before writing
begins.

### Story Editor Agent

Owns:

```text
narrative structure
emotional arc
source discipline
opening promise
story beats
retention strategy
```

Output contracts:

```text
EditorialPlan
ScriptPlan draft
```

The Story Editor should shape the episode before final scene writing.

### Scene Writer Agent

Owns:

```text
final narration scenes
scene summaries
visual anchors
character presence
lower-third ideas
music/SFX notes
source references
timing risk
```

Output contracts:

```text
ScriptPlan
ScenePlan
```

The Scene Writer turns the production brief and editorial plan into machine-
usable scenes.

### Creative Director Agent

Owns:

```text
overall visual language
scene treatment
template strategy
render mode strategy
pacing style
scene-to-template routing
```

Output contracts:

```text
TemplateDirectionPlan
TemplateUsagePlan draft
CreativeDirection metadata
```

The Creative Director is the main taste layer. It decides whether a scene should
feel like a timeline, cinematic image sequence, map, quote card, opener, lower
third, chapter card, or simple narration-over-image segment.

### Visual Director Agent

Owns:

```text
clip-level visual intent
image/video prompts
character usage
reference image requirements
composition rules
template-safe framing
motion style
visual-to-narration match
```

Output contracts:

```text
ClipPlan
AssetDecisionPlan draft
ContinuityPlan inputs
```

The Visual Director must work from voiceover timing and clip anchors. It should
not create generic images for whole scenes when the narration requires timed
visual progression.

### Sound Director Agent

Owns:

```text
music bed intent
SFX moments
silence and emphasis
audio mood
mix intent
scene-level audio cues
```

Output contracts:

```text
SoundPlan or sound metadata on scenes/clips
AssetDecisionPlan draft for music/SFX
```

The Sound Director should not mix audio directly. It describes what the mix
should accomplish.

### Copy Director Agent

Owns:

```text
template text
lower thirds
timeline labels
quote cards
chapter titles
onscreen captions where needed
text length constraints
```

Output contracts:

```text
TemplateUsagePlan slot text
```

The Copy Director keeps template typography short, strong, and slot-safe.

### Quality Reviewer Agent

Owns:

```text
creative quality review
visual-to-narration review
character consistency review
template appropriateness review
pacing review
publishability judgment
repair recommendations
```

Output contract:

```text
ReviewReport
```

The Quality Reviewer complements deterministic checks. It should catch creative
weaknesses that metadata checks cannot see.

## Pipeline Shape

The final V2 production pipeline should be:

```text
1. Research
2. Production Brief
3. Editorial Plan
4. Script
5. Scenes
6. Voiceover
7. Timing
8. Creative Direction
9. Clip Planning
10. Visual Direction
11. Character References
12. Continuity
13. Sound Direction
14. Template Direction
15. Asset Decisions
16. Asset Generation / Reuse
17. Visual Quality Review / Repair
18. Template Mapping
19. Render
20. Assembly
21. Audio Mix
22. Review
23. Human Approval
```

The pipeline may skip stages when they are not needed, but the responsibility
boundaries should remain stable.

## Stage Responsibility Rules

### Keep Separate

Keep these responsibilities separate:

```text
research vs production brief
production brief vs script
voiceover vs timing
timing vs clip planning
creative direction vs template mapping
visual direction vs asset generation
asset decision vs asset generation
render vs assembly
review vs approval
```

### Merge Or Remove

Remove or merge any stage that:

```text
only passes data through
duplicates another stage's decision
exists only because of old V1 structure
does not create, consume, or validate a domain contract
cannot explain its acceptance criteria
```

### Do Not Add

Do not add:

```text
multiple overlapping QA agents
agent approval after every tiny operation
renderer-specific creative planning
provider-specific domain contracts
new stages that only wrap one function call
```

## Domain Contracts Required

The agent layer must speak through typed contracts:

```text
ResearchDossier
ProductionBrief
EditorialPlan
ScriptPlan
ScenePlan
VoiceoverAlignment
TimingPlan
ClipPlan
ContinuityPlan
AssetDecisionPlan
AssetPlan
TemplateDirectionPlan
TemplateUsagePlan
RenderPlan
AssemblyPlan
ReviewReport
ApprovalRecord
```

If a new feature does not create, consume, or validate one of these contracts,
it should not be implemented in this milestone.

## Agent Contract Format

Every agent call should use:

```text
AgentInput
  role
  task
  context
  constraints
  prior_intent

AgentResult
  intent
  notes
  messages
  confidence
  metadata
```

Then each stage maps `AgentResult.intent` into a domain object.

Agents must return structured JSON-compatible data only. No agent output should
be trusted until converted into a validated domain model.

## Provider Strategy

Agent providers should live under:

```text
src/obify/generation/providers/
```

The agent system should support:

```text
configured deterministic agents
OpenAI-compatible agents
future Anthropic-compatible agents
manual/human supplied artifacts
test/fake agents
```

Provider adapters must not leak into domain models.

## Research Strategy

Bring research back as a first-class V2 capability.

Required work:

```text
1. Create src/obify/research/.
2. Add ResearchProvider protocol.
3. Add ManualResearchProvider.
4. Add web/deep research provider adapters later.
5. Add ResearchStage before ProductionBriefStage.
6. Store raw research artifacts separately from normalized ResearchDossier.
7. Require claim/source IDs for source-grounded scripts.
8. Block factual scripts when research is required but missing.
```

Acceptance:

```text
For a factual video, Obify can show exactly what sources and claims shaped the
script.
```

## Template Intelligence Strategy

Templates should be selected before asset generation when possible.

Required behavior:

```text
Creative Director chooses scene/template treatment.
Template Direction records slots, text limits, duration, and composition needs.
Visual Director generates assets that fit those needs.
Copy Director fills text slots safely.
Template Stage maps assets/text into renderable usage.
Render Stage executes through FFmpeg, AE/Nexrender, or hybrid mode.
```

Acceptance:

```text
The same TemplateUsagePlan can feed FFmpeg/static rendering and AE/Nexrender
rendering.
```

## Character Continuity Strategy

Character continuity must be planned before visual generation.

Required behavior:

```text
extract all important characters
create a character bible
generate/import reference images
support multiple references per character
support multiple characters per image
bind references to clip asset requests
review generated assets for continuity risk
repair or regenerate failed assets
```

Acceptance:

```text
A recurring character should remain recognizable across the video unless the
script intentionally changes age, era, costume, or condition.
```

## Asset Reuse Strategy

Before generating any paid media, Obify should check:

```text
explicit user media
episode approved media
channel approved media
template bundled media
cached generated media
```

Only then should Obify generate new assets.

Each asset must have a decision record:

```text
reuse
import
cache
generate
repair
blocked
```

Acceptance:

```text
Running the same episode again should not regenerate assets unless the user
explicitly asks for regeneration or an asset failed review.
```

## Quality Strategy

Quality should be both deterministic and agent-reviewed.

Deterministic checks:

```text
required artifacts exist
voiceover alignment exists
timing coverage is complete
clip coverage is complete
asset decisions are resolved
template slots are filled
rendered files exist
audio is not too quiet or clipped
duration drift is acceptable
final video exists
```

Agent checks:

```text
story clarity
visual-to-narration match
character continuity
template taste
pacing
thumbnail/title promise fit
publishability
```

Acceptance:

```text
Final approval is blocked until deterministic checks pass and human approval is
recorded.
```

## Cleanup Strategy

The old V1 concepts are useful, but V2 is the source of truth.

Remove or quarantine:

```text
old planning/development pipeline code
old duplicate providers
old agent chains that bypass V2 contracts
old render paths that do not consume RenderPlan
old template expansion experiments that bypass TemplateUsagePlan
dead commands that point to V1 flows
```

Keep or port:

```text
research concepts
role-based agent idea
locked artifact idea
structured JSON agent response idea
provider abstraction idea
telemetry idea
```

Acceptance:

```text
There is one supported production path: the V2 pipeline.
```

## Implementation Plan

### Phase 1: Agent Contract Hardening

Goal:

```text
Make the agent boundary strong enough for real creative intelligence.
```

Work:

```text
1. Audit src/obify/agents/base.py and registry.
2. Add schema validation helpers for AgentResult intent.
3. Add typed mappers from AgentResult to domain models.
4. Add trace metadata for every agent call.
5. Add tests for valid/invalid agent output.
```

Acceptance:

```text
No stage consumes raw agent dictionaries without validation.
```

### Phase 2: Research Stage

Goal:

```text
Bring research back as a first-class V2 stage.
```

Work:

```text
1. Create src/obify/research/.
2. Port useful V1 research ideas into clean V2 modules.
3. Add ResearchProvider protocol.
4. Add ManualResearchProvider from settings/artifacts.
5. Add ResearchStage before ProductionBriefStage.
6. Persist raw and normalized research artifacts.
7. Add research-required blocking rules.
```

Acceptance:

```text
Factual videos cannot move into final script development with a missing required
ResearchDossier.
```

### Phase 3: Producer And Editorial Agents

Goal:

```text
Turn idea/source/research into a strong production strategy and editorial plan.
```

Work:

```text
1. Strengthen Producer Agent schema.
2. Strengthen Story Editor Agent schema.
3. Make ProductionBriefStage prefer validated agent output when configured.
4. Make EditorialStage consume ResearchDossier and ProductionBrief.
5. Add tests for news, history, Bible story, and fictional story inputs.
```

Acceptance:

```text
Obify can explain what video it is making, why, for whom, and with what risk
boundaries before scripting.
```

### Phase 4: Script And Scene Intelligence

Goal:

```text
Make scripts machine-usable without losing creative quality.
```

Work:

```text
1. Strengthen Scene Writer Agent schema.
2. Require scene metadata: visual anchors, character IDs, source IDs, lower-third
   ideas, sound notes, timing risk.
3. Validate factual scene claims against ResearchDossier.
4. Ensure SceneStage preserves script metadata into ScenePlan.
```

Acceptance:

```text
ScenePlan contains enough information for timing, visuals, sound, templates, and
review without guessing.
```

### Phase 5: Creative Director Integration

Goal:

```text
Make the Creative Director the scene/template/taste brain.
```

Work:

```text
1. Define CreativeDirection output schema.
2. Provide template library context to the Creative Director.
3. Route scenes to treatments: opener, timeline, image sequence, map, quote
   card, lower-third, chapter card, outro, simple FFmpeg visual.
4. Store scene-to-template strategy in TemplateDirectionPlan.
5. Add fallback deterministic routing when no agent is configured.
```

Acceptance:

```text
Every scene has a clear creative treatment before visual generation.
```

### Phase 6: Visual Director Integration

Goal:

```text
Make visuals follow narration timing, template needs, and character continuity.
```

Work:

```text
1. Strengthen Visual Director schema.
2. Feed it TimingPlan, ClipPlan, TemplateDirectionPlan, and ContinuityPlan.
3. Require clip-level prompts, composition, characters, references, template
   constraints, and motion style.
4. Ensure generated asset requests carry all visual direction metadata.
5. Add visual-to-narration review hooks.
```

Acceptance:

```text
Each timed clip knows what it should show, why it should show it, which
characters appear, and how it fits the selected template.
```

### Phase 7: Character Reference And Continuity Upgrade

Goal:

```text
Make character continuity production-grade.
```

Work:

```text
1. Support multiple references per character.
2. Support multi-character reference requirements.
3. Add approval status per reference.
4. Add reference binding rules per clip.
5. Add continuity review and repair instructions.
6. Ensure FAL/reference-image providers receive the correct references.
```

Acceptance:

```text
Recurring characters use approved references across all relevant generated
visuals.
```

### Phase 8: Sound Director Integration

Goal:

```text
Make audio intentional, not just attached.
```

Work:

```text
1. Define Sound Director schema.
2. Add music/SFX cues to scenes and clips.
3. Feed cue metadata into AssetDecisionStage.
4. Reuse existing music/SFX before generation.
5. Keep final mix deterministic in AudioMixStage.
```

Acceptance:

```text
Music and SFX choices are traceable to story moments and do not fight the
voiceover.
```

### Phase 9: Copy Director And Template Slot Text

Goal:

```text
Make template text professional and slot-safe.
```

Work:

```text
1. Define Copy Director schema.
2. Generate lower-third, timeline, quote, chapter, and title text.
3. Validate text against template slot limits.
4. Add repair for overlong or weak text.
```

Acceptance:

```text
Template text is concise, readable, and fits its slots.
```

### Phase 10: Asset Reuse And Cost Safety

Goal:

```text
Stop unnecessary regeneration and make every asset decision explainable.
```

Work:

```text
1. Strengthen available-media scanning.
2. Rank explicit, episode, channel, template, and cached assets.
3. Require decision reasons.
4. Add force-regenerate controls.
5. Add asset decision review.
```

Acceptance:

```text
Existing suitable media is used before paid generation.
```

### Phase 11: Quality Reviewer Agent

Goal:

```text
Add creative review on top of deterministic review.
```

Work:

```text
1. Define Quality Reviewer schema.
2. Feed it rendered chunks, final metadata, thumbnails/stills where available,
   and script/timing context.
3. Add review categories: story, visuals, continuity, templates, audio,
   publishability.
4. Convert findings into repair actions where possible.
```

Acceptance:

```text
Obify can identify creative problems, not only missing files.
```

### Phase 12: Cleanup And Source-Of-Truth Freeze

Goal:

```text
Remove old paths that compete with the V2 architecture.
```

Work:

```text
1. Find dead V1-style modules and commands.
2. Remove or quarantine old planning/development flows.
3. Remove duplicate provider abstractions.
4. Ensure commands call V2 only.
5. Update documentation.
```

Acceptance:

```text
There is one supported Obify production architecture.
```

### Phase 13: Real Channel Pilot

Goal:

```text
Prove Obify can produce a publishable video on a real channel.
```

Work:

```text
1. Select one The Footnoted episode.
2. Run full pipeline with research if needed.
3. Use real voiceover timing.
4. Use character references where needed.
5. Use FFmpeg baseline or hybrid rendering.
6. Review and repair until clean.
7. Record human approval.
```

Acceptance:

```text
A real creator would publish the final video.
```

## Completion Definition

This plan is complete when Obify can repeatedly produce a publish-ready video
from a raw idea or source with:

```text
research when required
strong production brief
structured script
real voiceover timing
timed clip plan
template-aware visual direction
character continuity
asset reuse
professional rendering
professional audio mix
automated review
human approval
```

At that point, foundational implementation should stop and Obify should move
into channel production, polish, and targeted feature expansion.

## Current Recommended Next Phase

```text
Phase 1: Agent Contract Hardening
```

Do not start provider experiments, new renderers, or more template features
until the agent contract boundary is hardened.

## Implementation Status

```text
Current batch: Batch 1 - Agent Contract Foundation
Current batch scope: Phase 1, Phase 2, Phase 3
```

Completed in Batch 1:

```text
agent contract validation helper
agent trace metadata helper
provider-backed agent adapter package under `src/obify/agents/providers`
OpenAI agent provider adapter for OpenAI-backed role agents
Anthropic agent provider adapter for Claude-backed role agents
project/channel agents configuration handoff
model-backed AgentRegistry construction from settings
producer stage validation before mapping AgentResult to ProductionBrief
editorial stage validation before mapping AgentResult to EditorialPlan
scene writer validation before mapping AgentResult to ScriptPlan
visual director validation in clip planning and visual asset requests
sound director validation before music/SFX prompts are accepted
creative director validation before template recommendations are accepted
quality reviewer validation before visual quality decisions are accepted
V2 research package skeleton
ManualResearchProvider
ResearchStage
research-before-production-brief pipeline order
raw manual research artifact persistence
missing-research block mode
creator-facing diagnostics for rejected agent output
factual-topic research requirement inference
settings-controlled research missing policy
strong producer strategy schema validation
strong story editor beat schema validation
provider prompt contracts include role-specific required fields
agent acceptance CLI for producer/story_editor provider probes
live OpenAI agent acceptance passed with gpt-5.1 on 2026-06-23
focused Batch 1 tests
```

Remaining in Batch 1:

```text
Batch 1 complete.
```

Current batch: Batch 2 - Research And Producer/Editorial Intelligence

Completed in Batch 2:

```text
ResearchBriefing helper for compact agent-safe research context
research validation issues for missing sources, missing claims, and unknown source IDs
ResearchStage validation metadata and block-mode source grounding
Producer receives normalized research briefing before creating ProductionBrief
ProductionBrief records research_status from supplied dossier
Story Editor receives normalized research briefing before editorial beats
Story Editor must attach source_notes when research is supplied
source-note normalization to claim_ids and source_ids
normalized claim/source IDs flow from editorial beats into script segments
genre research behavior tests for news, history, Bible story, and fiction
ProductionBrief research inference aligned with ResearchStage genre cues
agent acceptance supports supplied research dossier probes
live OpenAI research-grounded agent acceptance passed with gpt-5.1 on 2026-06-23
focused Batch 2 tests
```

Remaining in Batch 2:

```text
Batch 2 complete; continue to Batch 3 script and scene intelligence.
```

Current batch: Batch 3 - Script And Scene Intelligence

Completed in Batch 3:

```text
Scene Writer receives compact research briefing instead of raw dossier objects
Scene Writer contract requires non-empty segment objects
Scene Writer segment contract requires text/narration and visual_anchor
researched Scene Writer output must include source_notes, source_ids, or claim_ids
Scene Writer source_notes normalize into source_ids and claim_ids
explicit source_ids and claim_ids merge with normalized source-note matches
ScriptStage preserves evidence, visual, copy, sound, timing, and template tags from Scene Writer output
SceneStage carries source_ids, claim_ids, and template_tags into scene and beat metadata
provider-facing Scene Writer role contract documents required and optional segment fields
Scene Writer prompt documents evidence grounding requirements
focused Batch 3 tests for scene-writer evidence normalization and unsourced fallback
agent acceptance probe now runs Producer -> Story Editor -> Scene Writer -> SceneStage
agent acceptance CLI configures scene_writer alongside producer and story_editor
acceptance output reports script segments, first scene visual anchor, and script-level source/claim IDs
live OpenAI scene-writer acceptance passed with gpt-5.1 and supplied research on 2026-06-23
```

Remaining in Batch 3:

```text
Batch 3 complete; continue to Batch 4 visual direction and asset decision intelligence.
```

Current batch: Batch 3.5 - Native Agent Structured Outputs

Completed in Batch 3.5:

```text
Pydantic provider-output envelopes for Producer, Story Editor, and Scene Writer
generic provider-output envelope for later roles
OpenAI Agents provider receives role-specific output_type models
Claude Agent SDK provider receives role-specific output_format JSON Schema
Claude result collector prefers structured_output before text parsing
provider result parser accepts Pydantic model_dump output
fake provider records output_model and output_schema for contract tests
unit coverage for role-specific schemas and typed provider output normalization
OpenAI strict-schema compatibility hardened by forbidding extra provider-output fields
live OpenAI structured-output acceptance passed with gpt-5.1 and supplied research on 2026-06-23
```

Remaining in Batch 3.5:

```text
Batch 3.5 complete; continue to Batch 4 visual direction and asset decision intelligence.
```

Current batch: Batch 4 - Visual Direction And Asset Decision Intelligence

Completed in Batch 4:

```text
Visual Director native structured-output schema added
Visual Director provider contract expanded beyond prompt-only output
Visual Director can return asset_action: reuse_existing, import, or generate
Visual Director can return source_path, negative_prompt, composition notes, continuity notes, template-fit notes, generation priority, and provider model
VisualStage validates unsafe reuse/import decisions before asset planning
VisualStage carries rich Visual Director metadata into AssetRequest metadata
AssetDecisionStage can now import Visual Director selected media through source_path
invalid Visual Director import/reuse output falls back to deterministic visual prompt
focused tests cover rich visual asset intent, unsafe import fallback, and Visual Director structured schema
AssetDecisionStage scores approved media against prompt, narration, visual brief, template role, scene/clip IDs, and character IDs
AssetDecisionStage prefers better approved media matches before generation
episode approved media wins over channel approved media on equal match quality
focused tests cover approved-media scoring and tie-breaking
AssetDecisionStage scans episode/channel media folders when inherit_channel_existing_assets or media_library.scan is enabled
episode/channel media library matches are imported before cache/generation
force_regenerate still overrides approved media and library scanning
focused tests cover episode library scan, channel library scan, and force-regenerate override
agent acceptance supports fast visual-only scope for Visual Director structured-output probes
visual-only acceptance uses synthetic timing so it does not depend on TTS/alignment
live OpenAI Visual Director structured-output acceptance passed with gpt-5.1 on 2026-06-23
```

Remaining in Batch 4:

```text
Batch 4 complete; continue to Batch 5 sound/copy/quality agent structured outputs and acceptance.
```

Current batch: Batch 5 - Stage Cache And Resume Intelligence

Completed in Batch 5:

```text
fingerprint-based stage cache module for expensive agent planning stages
stage cache fingerprints include context settings and upstream creative inputs
stage cache fingerprints ignore stage_cache metadata so cache stamps do not poison downstream hashes
ProductionBrief, Editorial, and Script stages can reuse persisted valid plan outputs
cached stage reuse skips agent/provider calls when input fingerprints match
changed settings/prompts invalidate cached stage outputs and rerun the stage
orchestrator stamps cache metadata on persisted stage outputs after real execution
orchestrator preserves downstream cached plans when a previous stage was reused from cache
focused tests cover agent-plan reuse, stale-input invalidation, and stable fingerprints
stage-scoped AssetRequest cache helpers added for shared AssetPlan stages
VisualStage reuses cached Visual Director asset requests without rerunning the agent
VisualStage now skips only existing visual requests, not unrelated sound/media requests
VisualStage cache invalidates when scene/timing/clip/template inputs change
SoundStage reuses cached music/SFX requests without rerunning the Sound Director
VisualStage and SoundStage only skip in-memory stage requests when cache stamps match current inputs
focused tests cover visual request reuse, visual stale-input invalidation, and sound request reuse
TemplateDirectionStage can reuse cached template routing when scenes/settings/template registry match
TemplateDirectionStage cache fingerprints include renderer preference and template registry signature
VisualQualityStage can reuse cached visual review decisions when assets/reviewer/enforce mode match
ReviewStage can reuse cached publishability review reports when upstream plans match
orchestrator supports optional stage-provided cache fingerprints for locally configured stages
focused tests cover template-registry invalidation, reviewer invalidation, and review report reuse
full unit suite passed with 222 tests
```

Remaining in Batch 5:

```text
Batch 5 cache/resume intelligence is complete for current expensive planning/review stages.
```

Current batch: Batch 6 - Copy Director And Template Slot Text

Completed in Batch 6:

```text
CopyItem and CopyPlan domain contracts added for slot-safe on-screen text
PipelineState and persistence now include copy-plan.json
CopyStage added as a first-class production stage after TemplateDirection and before VisualStage
CopyStage creates deterministic lower-third/title/quote/date/template text from scene metadata and narration
CopyStage can call Copy Director agents for slot-specific text intent
CopyStage rejects overlong or invalid Copy Director output and falls back to deterministic slot-safe copy
Copy Director native structured-output schema added
provider-backed agent prompt contract now includes Copy Director requirements
TemplateStage consumes CopyPlan items for text slots before falling back to scene titles
standard production stage order now routes template_direction -> copy -> visual
focused tests cover deterministic copy, agent copy, overlong-agent fallback, structured output schema, and template slot consumption
CopyStage now scores copy quality, records quality findings, and repairs common weak text
CopyStage repairs duplicate-narration copy, markup/shouting/generic placeholder issues when a better role-specific fallback exists
CopyStage stores role-specific copy variants for future human/agent review
CopyPlan metadata now records min_quality_score, weak_copy_count, and repair_count
focused tests cover duplicate-narration repair, auditable weak copy, copy variants, and template slot consumption
full unit suite passed with 228 tests
```

Remaining in Batch 6:

```text
Batch 6 copy director and template slot text is complete for current V2 production needs.
```

Current batch: Batch 7 - Asset Reuse And Cost Safety

Completed in Batch 7:

```text
AssetDecisionStage now includes a deterministic safety_review summary for decision plans
decision safety review records import_count, blocked_count, paid/free generation counts, missing reasons, and cost_risk
media library scanning now covers episode/channel music and SFX/audio folders
media library scanning now covers template-bundled media folders
template media, episode media, channel media, approved media, cached media, and generation are all auditable decision paths
AssetStage now honors import decisions directly for compatible source files instead of relying on provider-specific import support
AssetStage can import selected music/SFX/voiceover/audio files into the cache before generation
focused tests cover template media reuse, existing music reuse, safety review metadata, force-regenerate override, and audio import execution
AssetDecisionStage now supports configured asset budgets through asset_budget/cost_budget settings
enforced budgets block paid generation that would exceed max_paid_cost or max_paid_generations
warn-only budgets preserve generation decisions while surfacing budget warnings
AssetDecisionPlan metadata now includes budget and creator-facing decision_summary sections
budget-blocked requests are marked blocked before AssetStage so paid providers are not called
focused tests cover enforced budget blocking and warn-only budget summaries
full unit suite passed with 233 tests
```

Remaining in Batch 7:

```text
Batch 7 asset reuse and cost safety is complete for current V2 production needs.
```

Current batch: Batch 8 - Quality Reviewer Agent

Completed in Batch 8:

```text
Quality Reviewer native structured-output schema added
provider-backed agent prompt contract now includes Quality Reviewer status, scores, findings, and categories
ReviewStage now accepts configured agents and calls quality_reviewer when available
Quality Reviewer is additive to deterministic review; deterministic technical findings still remain authoritative
ReviewStage builds a whole-production review context covering scenes, timing, assets, asset decisions, copy, visual quality, templates, render, assembly, and deterministic findings
Quality Reviewer can return story/visual/audio/template/publishability scores, strengths, recommendations, and findings
ReviewStage records quality_reviewer_used, quality_reviewer_status, scores, strengths, recommendations, and diagnostics in ReviewReport metadata
ReviewStage cache fingerprint includes the configured Quality Reviewer agent name
standard production pipeline now passes configured agents into ReviewStage
invalid Quality Reviewer contracts fall back to deterministic review without breaking the pipeline
focused tests cover structured schema, agent findings, revise status, and invalid-agent fallback
full unit suite passed with 235 tests
```

Remaining in Batch 8:

Completed in Batch 8 final gate:

```text
ReviewStage now passes bounded media evidence to the Quality Reviewer:
- final assembled video reference
- rendered scene/segment references
- selected image/video/audio/subtitle asset references

Each media input includes path, existence, size, and relevant render/asset metadata.

ReviewStage now supports enforce_quality_reviewer:
- default false: Quality Reviewer revise status is advisory unless deterministic errors exist
- true: revise/blocked status prevents publish approval

ProductionPipelineOptions exposes enforce_quality_reviewer so final-channel builds can require Quality Reviewer approval while draft/pilot builds stay fast.

Focused tests cover media handoff and advisory-vs-strict publish gate behavior.
```

Completed in Batch 9:

```text
Batch 9 - Agent-Informed Final Publish Decision

Added build_final_publish_decision as the V2 source of truth for final publish readiness.
build_publish_gate now includes final_status and final_decision while preserving the legacy status field.

Supported final outcomes:
- publish_ready
- needs_revision
- blocked
- needs_human_approval

The decision combines:
- final assembly/output existence
- deterministic automated review pass/fail
- Quality Reviewer approved/revise/blocked status
- human approve/approve_with_notes/revision_requested decision

Human approval records and publish packages now include final_status and final_decision.
CLI publish gate summaries now print both legacy status and final V2 decision.
Focused tests cover all four final outcomes and publish package handoff.
```

Completed in Batch 10:

```text
Batch 10 - Channel Policy And Publish Readiness Profiles

Added PublishReadinessPolicy and built-in draft, pilot, and publish profiles.

Profiles control:
- human approval requirement
- zero-warning review requirement
- rendered assembly requirement
- media preflight requirement
- real media requirement
- real voiceover requirement
- template readiness enforcement
- visual quality enforcement
- strict Quality Reviewer enforcement

load_readiness_policy reads channel/episode readiness config and boolean overrides.
_v2_project_settings attaches parsed readiness_policy beside generation_policy.
standard production pipeline uses readiness_policy to enforce visual repair, template readiness,
rendered assembly, and strict reviewer behavior.
CLI run/resume/approval paths now reuse the same readiness policy.
publish packages use context readiness_policy when available.
config/settings.example.yaml documents the channel-level readiness block.
focused tests cover profiles, overrides, pipeline enforcement, draft vs publish behavior, and policy-blocked approval.
```

Completed in Batch 11:

```text
Batch 11 - Publish Readiness Inspect And Explain

Added build_publish_readiness_report.

The report explains:
- active readiness profile
- final publish status
- publishable true/false
- reason
- next action
- required check count
- failed required check count
- every readiness check with required/passed/status/detail
- failed required checks
- underlying publish gate

CLI inspect and approval summaries now print:
- publish gate status
- publish readiness profile/status
- reason
- next action
- first failed required checks

Inspect now loads project settings so channel-level readiness profiles are reflected in the explanation.
Focused tests cover the report builder and CLI inspect readiness explanation.
```

Completed in Batch 12:

```text
Batch 12 - Production Acceptance Matrix

Added build_production_acceptance_matrix.

The matrix evaluates all default combinations:
- draft / ffmpeg
- draft / after_effects
- draft / hybrid
- pilot / ffmpeg
- pilot / after_effects
- pilot / hybrid
- publish / ffmpeg
- publish / after_effects
- publish / hybrid

Each case checks:
- renderer availability for the requested production mode
- template readiness enforcement matches the profile
- visual quality enforcement matches the profile
- rendered assembly enforcement matches the profile
- Quality Reviewer enforcement matches the profile
- publish readiness checks pass under that profile

Added `obify acceptance matrix <episode>` with optional `--use-ae-renderer-shell`.
The command writes `cache/reviews/production-acceptance-matrix.json` and prints a compact case table.

Focused tests cover matrix construction, AE shell behavior, and CLI report writing.
```

Completed in Batch 13:

```text
Batch 13 - Publish Profile Fixtures

Added deterministic publish-profile fixture materialization.

Fixtures:
- draft-ready
- pilot-ready
- publish-ready
- publish-failing

Each fixture writes:
- obify.yaml with readiness profile
- deterministic media placeholders
- persisted cache/plans state
- review report
- approval record where the profile requires approval
- publish media preflight report for publish-ready

Added `obify acceptance fixtures <output-dir>`.
The command creates all fixture projects and prints profile/expected status per fixture.

Focused tests cover fixture creation, persisted-plan loading, known-good publish matrix behavior,
known-failing publish matrix behavior, and CLI fixture generation.
```

Completed in Batch 14:

```text
Batch 14 - Acceptance Matrix Release Bar

Added evaluate_acceptance_release_bar on top of the production acceptance matrix.

Release bars now separate:
- draft-ready
- pilot-ready
- publish-ready

Each release bar evaluates only the required cases for that level and reports:
- ready true/false
- required case count
- failed required case count
- failed required cases
- optional cases
- summary
- next action

Publish-ready requires draft, pilot, and publish profiles to pass in FFmpeg and hybrid modes.
Direct After Effects cases remain optional unless `--use-ae-renderer-shell` is enabled, where AE cases become required.

`obify acceptance matrix <episode>` now prints the selected release-bar verdict and writes it into
`production-acceptance-matrix.json`.

Focused tests cover publish-ready fixtures, known failing fixtures, AE-shell requirements, and CLI output.
```

Completed in Batch 15:

```text
Batch 15 - Real Channel Release Candidate Runbook

Added a real-channel release candidate runbook and CLI planner.

`obify pilot release-candidate <episode>` now prints:
- selected production mode
- target release bar
- recommended readiness profile
- exact run, inspect, proof, creator-review, approve, and acceptance-matrix commands
- stop conditions
- success condition

The official release candidate path requires:
- strict pilot run with media and template readiness
- inspect explanation
- proof video validation
- creator review before approval
- human approval record
- publish release bar pass

Documentation now links the release candidate runbook from the production runbook and docs index.
Focused tests cover the helper, CLI planner, and doc linkage.
```

Completed in Batch 16:

```text
Batch 16 - Release Candidate Dry Run On Provider Acceptance Fixture

Added a deterministic release-candidate dry run.

`obify acceptance release-candidate-dry-run <output-dir>` now:
- creates a publish-profile fixture
- builds the release-candidate command path
- runs the production acceptance matrix against the fixture
- evaluates the selected release bar
- writes production-acceptance-matrix.json
- writes release-candidate-dry-run.json
- prints the verdict and next action

The dry run defaults to the `publish-ready` fixture and supports `publish-failing`
for validating failure explanations.

Focused tests cover passing fixtures, failing fixtures, CLI output, and persisted reports.
```

Completed in Batch 17:

```text
Batch 17 - Real Channel Candidate Selection

Added real-channel candidate selection.

`obify pilot select-candidate <episode>` now inspects a real episode without running live providers.

It reports:
- episode and channel path
- target release bar
- planned production mode
- title and prompt/story readiness
- readiness profile match
- template library/fallback strategy
- media reuse/generation strategy
- image and voice generation policy
- required failures and advisory warnings
- planned release-candidate run and matrix commands

Strict mode exits non-zero when required selection checks fail.

Required checks are intentionally narrow:
- episode directory exists
- episode obify.yaml exists
- title exists
- prompt or story text exists
- readiness profile matches the target release bar

Template, media, image, and voice settings are surfaced as advisory checks because
Obify can still use fallback templates or generate missing assets when the creator approves.

Focused tests cover selected candidates, blocked candidates, CLI output, and strict-mode failure.
```

Completed in Batch 18:

```text
Batch 18 - Creator Approval Checkpoint For Live Providers

Added a separate live-provider approval checkpoint.

`obify pilot approve-live <episode> --confirm-spend --note "..."`
now records:
- selected candidate status
- approval scope
- approved_by
- note
- production mode
- target release bar
- candidate checks
- planned live run command
- planned release-bar command
- explicit `not_publish_approval: true`

This writes `cache/reviews/live-provider-approval.json`.

The checkpoint requires:
- candidate selection to pass
- a non-empty note
- explicit `--confirm-spend`

Focused tests cover successful approval, blocked candidates, CLI confirmation enforcement, and persisted checkpoint output.
```

Completed in Batch 19:

```text
Batch 19 - Creator-Facing Produce Command

Added the creator-facing production command:

`obify produce <episode>`

This command:
- loads episode/channel config
- runs the V2 production pipeline
- executes render and assembly
- includes review
- uses the existing internal readiness/quality safeguards
- writes `cache/reviews/produce-summary.json`
- stops at creator review instead of final publish approval

The output is intentionally human-facing:
- producing episode
- production mode
- status
- final video path
- review summary
- next action

The advanced gates remain available under:
- `obify run`
- `obify pilot`
- `obify proof`
- `obify acceptance`
- `obify inspect`

Focused tests cover CLI exposure, command execution, summary persistence, and creator-review status.
```

Completed in Batch 20:

```text
Batch 20 - Auto-Repair Loop Productization

The normal `obify produce` flow now exposes auto-repair behavior as creator-facing output.

Changes:
- `obify produce` defaults to at least two visual repair attempts.
- `produce-summary.json` records auto-repair status.
- CLI output prints auto-repair counts.
- CLI output prints unresolved creator-facing issue count.
- unresolved issues include severity, category, message, fix hint, and suggested action.

The summary now reports:
- visual repair attempt count
- selected repaired visual count
- copy repair count
- audio mix status
- audio loudness measurements when available
- unresolved creator-facing issues

This does not replace deeper repair work. It makes the existing automatic repair loop visible in the simple creator command
and keeps detailed gate language in advanced diagnostics.
```

Next gate:

```text
Batch 21 - Creator Review Actions

Add simple creator-facing next actions after `obify produce`: approve, request revision, rerun visual repair,
remix audio, or rerender. These should map to existing advanced commands without exposing gate terminology.
```

Completed:

- added `obify review actions <episode>` for plain creator next steps
- added `obify review approve <episode> --note ...`
- added `obify review request-revision <episode> --note ...`
- embedded creator review actions into `cache/reviews/produce-summary.json`
- documented the creator review flow in the production runbook

What it adds:

Obify now has a human-friendly draft review layer. A creator can watch the draft,
see the next actions, approve it, or request revisions without knowing internal
gate names.

Next gate:

```text
Batch 22 - Real Proof Episode Through Produce Command

Run one real channel episode through `obify produce`, inspect the creator review
actions, approve or request revision, and only implement fixes discovered from
that proof run. This validates that the clean V2 path works as a publishable
creator workflow, not just as isolated unit-tested stages.
```

Completed:

- ran `obify produce` on `the-footnoted/videos/episode-gate10-proof`
- proved the real episode renders through FFmpeg and writes `dist/final.audio.mp4`
- found and fixed a real proof-run defect where visual repair assets were selected but had no asset decisions
- added repair asset decisions with `kind: repair` so final review has a complete audit trail
- tightened creator review actions so resolved visual repairs do not offer another visual repair
- reran the real proof episode successfully
- recorded creator revision request because the factual episode still has a research-source warning

What it adds:

Obify now proves the simple creator workflow against a real channel episode:
produce, auto-repair, final assembly, review actions, and human revision
decision. The proof also hardened the visual repair audit path so repaired
assets become first-class production decisions.

Next gate:

```text
Batch 23 - Source-Grounded Research Readiness

Make factual/storytelling episodes produce or require cited research sources
before publish approval. The system should keep non-factual creative videos
flexible, but documentaries, history, news, explainers, and source-led channels
must have a source dossier that can survive creator and publish review.
```

Completed:

- added `require_source_grounding` to `PublishReadinessPolicy`
- inferred source-grounding requirements from source-led, documentary, history, news, explainer, research, biography, true-story, and factual channel/episode config
- kept non-factual creative videos flexible by not enabling source grounding for fiction/creative config by default
- added publish approval blockers when a required `ResearchDossier` is missing, has no sources, has no claims, or has claims pointing to unknown source IDs
- added a publish readiness check named `source_grounding`
- verified the real proof episode now blocks publish approval for the correct reason: missing cited research sources
- documented the source-grounded approval boundary in the production runbook

What it adds:

Obify can now distinguish between “draft is rendered and ready for creator review”
and “factual video is publish-ready.” Source-led and factual channels can still
produce drafts quickly, but final approval requires a real source trail.

Next gate:

```text
Batch 24 - Research Dossier Production Path

Add the creator-facing path for producing or importing source dossiers. Obify
should accept manual source packs now, prepare a provider-backed research path
later, and persist a `ResearchDossier` with sources, claims, uncertainties, and
visual opportunities before final publish approval.
```

Completed:

- added `obify research import <episode> <research.yaml|json>`
- added `obify research inspect <episode>`
- persisted imported dossiers to `cache/plans/research-dossier.json`
- made `ManualResearchProvider` reuse an imported cached dossier during `obify produce`
- added readiness summaries for source count, claim count, uncertainty count, visual opportunity count, and validation issues
- documented manual research import in the production runbook

What it adds:

Creators can now clear the source-grounding blocker without waiting for live
research providers. A researcher, editor, or creator can prepare a small source
pack, import it, inspect readiness, then rerun `obify produce` or approval.

Next gate:

```text
Batch 25A - Tavily Source Discovery

Add Tavily as a source discovery provider. Tavily should find candidate sources,
snippets, and visual references, but it must not generate publish-ready claims or
clear source-grounding approval by itself.
```

Completed:

- added `providers.tavily.api_key` in global settings
- added `TavilyResearchProvider` behind the V2 `ResearchProvider` boundary
- added `obify research discover <episode> --query ...`
- persisted Tavily discovery output to `cache/plans/research-dossier.json`
- corrected Tavily output to `status: needs_synthesis`
- kept Tavily from generating publish-ready claims
- documented that Tavily is source discovery, not final source-grounded research

What it adds:

Obify can now discover source candidates and current web references through
Tavily while preserving the stronger research boundary. Tavily helps find
material, but it does not clear publish approval by itself.

Next gates:

```text
Batch 25B - GPT Researcher Deep Research Provider

Add GPT Researcher as the deep research/synthesis provider. It should consume
topic/source context, run provider-backed research, and persist report/context
artifacts without making creative agents depend directly on GPT Researcher.

Batch 25C - ResearchDossier Synthesizer/Normalizer

Convert manual imports, Tavily discovery, and GPT Researcher output into the
final publish-ready ResearchDossier contract: sources, supported claims, quotes,
timeline, uncertainties, and visual opportunities.

Batch 25D - Research-to-Agent Handoff Proof

Prove Producer, Editorial, Script, Scene, Visual Director, and Review stages use
ResearchDossier and do not invent unsupported factual claims.
```

Completed:

- added `GPTResearcherProvider` behind the V2 `ResearchProvider` boundary
- added `obify research deep <episode> --query ...`
- allowed `research.provider: gpt_researcher` in normal produce/resume provider wiring
- persisted raw GPT Researcher output to `cache/research/gpt-researcher-output.json`
- normalized GPT Researcher output to `status: needs_normalization`
- kept GPT Researcher from creating publish-ready claims directly
- kept `gpt-researcher` as an optional provider dependency

What it adds:

Obify can now produce a deep research report/context artifact for factual,
historical, documentary, and news-style videos without coupling the creative
agents directly to GPT Researcher. The output is useful research material, but
it still requires the next normalizer gate before scripts treat it as verified
source-grounded claims.

Research configuration rule:

- global Obify settings hold provider credentials and machine runtime paths only
- `channel.yaml` owns the channel's default research behavior, provider choice,
  depth, tone, and source policy
- episode `obify.yaml` overrides only the unique query, depth, or source scope
  for that specific video
- CLI flags override both channel and episode config for one run
- `_v2_project_settings` must always load channel config, even when an episode
  has no `obify.yaml` yet

Next gate:

```text
Batch 25C - ResearchDossier Synthesizer/Normalizer

Convert manual imports, Tavily discovery, and GPT Researcher output into the
final publish-ready ResearchDossier contract: sources, supported claims, quotes,
timeline, uncertainties, and visual opportunities.
```

Completed:

- added `normalize_research_dossier` for conservative source-grounding normalization
- added `obify research normalize <episode>`
- made `research inspect` recommend normalization for intermediate dossiers
- tightened source-grounding validation so readiness requires verified claims
  with known source IDs
- preserved manual source-backed claims while extracting claims from source notes
  for Tavily/GPT Researcher intermediate dossiers
- persisted normalized dossiers back to `cache/plans/research-dossier.json`

What it adds:

Obify can now move from collected research material to a final source-grounded
claim package that creative agents may safely use. Discovery and deep research
remain separate, but `research normalize` creates the first publish-ready
ResearchDossier contract.

Next gate:

```text
Batch 25D - Research-to-Agent Handoff Proof

Prove Producer, Editorial, Script, Scene, Visual Director, and Review stages use
ResearchDossier and do not invent unsupported factual claims.
```

Completed:

- added `build_source_grounding_report` for stage-by-stage research handoff proof
- persisted `cache/reviews/source-grounding.json` during automated review
- made ReviewStage convert source-grounding proof failures into editorial findings
- added review metadata for source-grounding status, readiness, issue count, and report path
- passed research briefing and source-grounding summary into the Quality Reviewer agent context
- proved editorial, script, scene, and visual handoffs must carry valid `source_ids`
  or `claim_ids` when source grounding is required

What it adds:

Obify can now prove that normalized research survives the creative pipeline.
Producer declares the research need, Story Editor and Scene Writer carry evidence,
Scene planning preserves it, Visual planning keeps it attached to asset requests,
and Review blocks factual productions when any stage loses the source trail.

Next gate:

```text
Batch 26 - Research-backed Agent Quality Acceptance

Run live/open provider acceptance on the research-backed agent chain and prove the
agents can produce source-linked editorial/script/visual outputs without relying
on deterministic fallback.
```

Completed:

- upgraded `obify acceptance agents --with-research` into a research-backed
  source-grounding acceptance gate
- reused `build_source_grounding_report` inside the agent acceptance probe
- persisted `cache/reviews/source-grounding.json` during agent acceptance
- persisted `cache/reviews/agent-acceptance.json` with accepted agent roles,
  source/claim handoff IDs, and source-grounding status
- made acceptance fail when agents return structured output with fake/unknown
  source IDs or claim IDs
- clarified dry-run output as a research-backed source-grounding dossier probe

What it adds:

Obify can now test live OpenAI/Claude-backed creative agents against the same
source-grounding proof used by production review. A provider is not accepted
just because it returns valid JSON; it must preserve real ResearchDossier source
and claim IDs through Producer, Story Editor, Scene Writer, Scene planning, and
Visual Director handoff.

Next gate:

```text
Batch 27 - Research-backed Pilot Run

Run a small real channel/episode pilot with normalized research, live agents,
voice timing, visual generation, review, and approval readiness.
```

Completed:

Implementation notes:

- added `obify pilot run <episode> --research-backed`
- the research-backed pilot mode forces `research_missing_policy=block`
- when no explicit research need is configured, it defaults the pilot to
  `research_need=standard`
- it upgrades the run readiness policy with `require_source_grounding=True`
- it preflights the persisted normalized dossier before provider/render spend
- it writes `cache/reviews/research-backed-pilot.json`
- imagegen-created visuals stay outside the core provider contract for now:
  generate/approve them first, put them into episode/channel media folders, and
  let Obify consume them through `visual_sources` or
  `inputs.inherit_channel_existing_assets: true`

What it adds:

Obify now has a concrete rehearsal mode for factual videos. A documentary/news
pilot cannot accidentally move into agent generation and rendering with a
missing or intermediate research dossier. This is the bridge from source
discovery/deep research into a real pilot episode.

Next gate:

```text
Batch 28 - Proof Episode Media Review

Run a longer proof episode using source-grounded research, voice timing, reusable
imagegen/imported visuals, audio mix, automated review, and creator approval.
```

Completed:

- strengthened `evaluate_proof_video_gate` beyond duration/final-file checks
- proof now requires persisted asset and visual-quality plans
- proof fails when visual image/video assets are missing or placeholders
- proof fails when real voiceover timing is missing or placeholder-backed
- proof fails when visual quality review is missing or has unapproved decisions
- proof fails when the final audio mix did not reach `mixed`
- proof includes source-grounding status in metadata and blocks source-required
  episodes when the research handoff proof is not ready
- `obify proof video <episode>` now prints voiceover, visual media, visual
  quality, audio mix, and source-grounding summaries
- `obify proof video <episode>` writes `cache/reviews/proof-video.json`

What it adds:

Obify can now separate a merely rendered MP4 from a proof episode that is safe to
judge creatively. This is the production confidence layer for longer episodes:
the proof must have real narration timing, real or reusable visuals,
reviewed visuals, final audio ownership, clean automated review, and creator
approval.

Next gate:

```text
Batch 29 - External Proof Visual Asset For Dry Run

Use a manually generated proof visual, place it into the episode media folder,
and prove Obify reuses it through the existing media import/selection path. No
imagegen-specific Obify code should be added; generated images are just normal
creator/proof media.
```

Completed:

- preserved media-library provenance through AssetDecision when SceneStage
  already selected an existing media file
- generated a sample proof visual with Codex image generation and copied it to:
  `scratch/imagegen-proof-pack/assets/stills/elijah-dry-brook-lower-third-safe.png`
- kept the generated image as a normal external/creator media asset; no
  imagegen-specific provider, quality module, or CLI command was kept in Obify
- proved the existing media path still imports external proof visuals before
  generation

What it adds:

Obify’s architecture stays clean: Fal remains the image provider path, while
temporarily generated proof images are treated exactly like creator-supplied
assets. The only product behavior we kept is the general media-library
provenance fix.

Next gate:

```text
Batch 30 - Real Proof Episode Assembly Dry Run

Create or select one source-grounded proof episode, attach the external proof
visual, run the pipeline through media selection and proof reporting, and
identify the remaining blockers before a full provider-backed render.
```

Completed:

- added `obify proof assembly-dry-run <episode>`
- the command runs a no-spend proof planning path through media selection,
  visual asset decisions, and asset import
- the command defaults to scanning episode/channel media folders before
  generation
- it writes `cache/reviews/proof-assembly-dry-run.json`
- the report separates dry-run blockers from expected full-proof blockers
- it reports visual media counts, visual asset-decision counts, selected source
  paths, and the next action
- proved the scratch proof fixture:
  `scratch/imagegen-proof-pack`
- the dry run imported the external visual and did not generate a visual:
  `real=1 placeholder=0 imported=1 cached=0`

What it adds:

Obify now has a cheap truth gate before paid provider/render work. It can prove
that the episode will reuse external or creator media before generation, then
clearly list the remaining full-proof requirements: real voiceover duration,
visual quality, templates, render, assembly, audio mix, automated review, and
human approval.

Next gate:

```text
Batch 31 - Final Proof Close-Out Decision

Decide whether to run the full provider-backed proof now or pause implementation.
If provider credits are available, run one real proof through produce/proof video.
If not, close V2 implementation at the no-spend proof gate and document the
remaining external-provider acceptance step.
```

Current agent configuration shape:

```yaml
agents:
  provider: openai
  model: gpt-default
  temperature: 0.2
  roles:
    producer:
      model: gpt-producer
      temperature: 0.1
    story_editor: true
    scene_writer: true
    creative_director: true
    visual_director: true
    sound_director: true
```

Equivalent Claude/Anthropic-backed shape:

```yaml
agents:
  provider: anthropic
  model: claude-sonnet-default
  temperature: 0.2
  roles:
    producer: true
    story_editor: true
    scene_writer: true
    creative_director: true
    visual_director: true
    sound_director: true
```

Credential rule:

```text
providers.openai.api_key and providers.anthropic.api_key stay in global settings.yaml.
Agent role/model choices live in channel.yaml or episode obify.yaml.
```

Current agent package structure:

```text
src/obify/agents/
  base.py
  contracts.py
  registry.py
  roles/
    producer.py
    story_editor.py
    scene_writer.py
    creative_director.py
    visual_director.py
    sound_director.py
    copy_director.py
    quality_reviewer.py
    timing_director.py
    publisher.py
  providers/
    base.py
    configured.py
    openai.py
    anthropic.py
    fake.py
  prompts/
    producer.md
    story_editor.md
    scene_writer.md
    creative_director.md
    visual_director.md
    sound_director.md
    copy_director.md
    quality_reviewer.md
```
