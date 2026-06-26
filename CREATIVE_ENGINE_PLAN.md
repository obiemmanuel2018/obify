# Obify Creative Engine Vision And Execution Plan

## Operating Rule

This document is the source of truth for the next Obify milestone.

Do not add new phases, features, providers, template experiments, or cleanup work
unless they directly advance the current execution gate in this plan.

Every implementation task must attach to one of these contracts:

```text
ProductionBrief
ResearchDossier
ScriptPlan
VoiceoverAlignment
ClipPlan
CharacterPlan
AssetDecisionPlan
TemplateUsagePlan
RenderPlan
ReviewReport
ApprovalRecord
```

If a task does not attach to one of those contracts, pause and reassess before
coding.

## Plan Status

```text
Active plan: CREATIVE_ENGINE_PLAN.md
Historical context: plan.md
Current gate: Gate 10 - Proof Video
Completed gates: Gate 0 - Plan Lock; Gate 1 - Core Production Contract; Gate 2 - Idea/Source To Production Brief; Gate 3 - Structured Script Development; Gate 4 - Voiceover Timing Spine; Gate 5 - Clip-Level Visual Planning; Gate 6 - Character Continuity System; Gate 7 - Asset Decisions And Generation; Gate 8 - Template-Aware Rendering Contract; Gate 9 - Professional Review And Revision Loop
Next gate: Gate 11 - Milestone Freeze
```

Gate changes must be made in this file only after the active gate's acceptance
criteria are met.

## Part 1: Vision

### Final Product Goal

Obify is a top-level AI creative production engine.

A creator should be able to give Obify:

```text
an idea
a story
a news item
a source document
a Bible passage
a historical topic
a script
a media folder
an After Effects template
```

and receive a complete, thoughtful, publish-ready video.

The final output should feel produced, not merely generated.

### Product Promise

Obify should behave like a compact creative studio:

```text
Producer
Researcher
Story Editor
Scene Writer
Visual Director
Creative Director
Timing Director
Sound Director
Editor
Quality Reviewer
Renderer
```

The user should not manage these roles manually. Obify coordinates them through
a clean production contract.

### Expected User Experience

Example input:

```text
Create a 10-minute cinematic documentary about Elijah and the Widow of
Zarephath for The Footnoted. Keep Elijah and the widow visually consistent.
Use existing channel media where useful. Use FFmpeg by default, but use an
After Effects timeline template for major turning points if available.
```

Expected output:

```text
dist/final.mp4
production brief
research dossier if needed
script
voiceover
voiceover timing/alignment
timed clip plan
character registry and references
asset decisions
template assignments and slot fills
rendered chunks
audio mix
review report
human approval record
```

### Creative Quality Bar

A successful Obify video must have:

```text
clear hook
strong narrative structure
source grounding when factual
real voiceover timing
visuals matched to narration
stable character continuity
template-aware composition
music and SFX that support the story
clean final audio
no missing or fake production assets
no broken template slots
no black/blank renders
publish-ready final MP4
```

### Non-Negotiables

```text
Research-driven videos must be source-grounded.
Voiceover timing drives visuals.
One image per scene is not enough for serious videos.
Characters must not drift.
Existing approved media is used before generation.
Paid generation is cached and never repeated by accident.
Templates shape visuals before generation.
After Effects and FFmpeg consume the same production plan.
Quality review happens before final approval.
Human approval is required before publishing.
```

## Part 2: Execution Plan

## Milestone Finish Line

This milestone is complete only when Obify produces one impressive real video
end to end.

The proof video:

```text
Channel: The Footnoted
Type: cinematic story/documentary
Length: 6-10 minutes
Rendering: FFmpeg baseline, with AE-ready contract in place
Required: research optional depending on topic, voiceover timing, clip-level
visuals, character continuity, media reuse, music/SFX, review, approval
```

After this one proof video succeeds, we can expand to news/explainer and full AE
template proof videos. Do not attempt all three at once.

## Gate 0: Plan Lock

Goal:

Freeze the milestone direction and stop uncontrolled phase drift.

Deliverables:

```text
CREATIVE_ENGINE_PLAN.md
current gate clearly identified
old broad phase log treated as historical context only
```

Acceptance:

```text
Future work references this plan and the current gate.
No implementation happens outside the active gate.
```

## Gate 1: Core Production Contract

Goal:

Define the objects that represent a real production from idea to final video.

Contracts:

```text
ProductionBrief
ResearchDossier
ScriptPlan
VoiceoverAlignment
ClipPlan
CharacterPlan
AssetDecisionPlan
TemplateUsagePlan
RenderPlan
ReviewReport
ApprovalRecord
```

Required work:

```text
1. Audit current V2 domain models.
2. Identify what already exists and what is missing.
3. Add missing models without disrupting working stages.
4. Add serialization/deserialization tests.
5. Add a contract map showing which pipeline stage owns each contract.
```

Acceptance:

```text
An episode can be represented as a complete production contract before any
provider-specific rendering occurs.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
ProductionBrief
ResearchDossier
VoiceoverAlignment
ClipPlan
AssetDecisionPlan
TemplateUsagePlan
ApprovalRecord
docs/37-production-contract-map.md
contract persistence and rehydration tests
```

Stop condition:

```text
Do not move to Gate 2 until the contract map exists and tests pass.
```

## Gate 2: Idea/Source To Production Brief

Goal:

Turn raw user input into a clear video strategy before scripting.

Contracts:

```text
ProductionBrief
ResearchDossier when needed
```

Required work:

```text
1. Add production brief model.
2. Add producer agent contract.
3. Decide whether research is required: none, quick, standard, deep.
4. For factual topics, create or import a research dossier.
5. Store angle, audience, hook, duration target, structure, tone, risk, and
   template strategy.
```

Acceptance:

```text
Given only an idea/source, Obify creates a production brief that explains what
video it will make and why.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
ProductionBriefStage
producer agent contract
research need classification
settings-supplied ResearchDossier import
research-required placeholder dossier for factual topics
standard pipeline starts with production_brief
editorial stage consumes ProductionBrief before scripting
resume and CLI support for production_brief checkpoints
Gate 2 tests
```

Stop condition:

```text
Do not write final scripts from raw prompts once this gate is complete. Scripts
must be based on ProductionBrief and ResearchDossier where relevant.
```

## Gate 3: Structured Script Development

Goal:

Create a script that is both creatively strong and machine-usable.

Contracts:

```text
ScriptPlan
CharacterPlan draft
TemplateUsagePlan draft
```

Required work:

```text
1. Add scene writer agent contract.
2. Add story/editorial agent contract.
3. Produce scene-by-scene narration.
4. Include visual anchors, character presence, source notes, lower-third/title
   ideas, music/SFX notes, and timing risk.
5. Validate factual claims against research dossier when one exists.
```

Acceptance:

```text
ScriptPlan contains scenes that can become voiceover, clips, characters, and
template decisions without guessing from loose prose.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
story_editor agent contract through EditorialStage
scene_writer agent contract through ScriptStage
ProductionBrief/ResearchDossier-aware script context
rich ScriptSegment production metadata
visual anchors
character presence
source notes
lower-third/title-card ideas
music/SFX notes
timing risk
SceneStage handoff of script direction into scene beats
Gate 3 tests
```

Stop condition:

```text
Do not generate voiceover from an unstructured or unvalidated script.
```

## Gate 4: Voiceover Timing Spine

Goal:

Make voiceover timing the spine of the production.

Contracts:

```text
VoiceoverPlan
VoiceoverAlignment
TimingPlan
```

Required work:

```text
1. Generate or reuse voiceover.
2. Measure duration.
3. Store sentence-level timing where provider data exists.
4. Estimate sentence timing where exact alignment is unavailable.
5. Map script scenes to voiceover spans.
6. Block final render if timing is missing or inconsistent.
```

Acceptance:

```text
Every scene has a real voiceover-backed start/end time.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
ElevenLabs forced-alignment request after narration generation
alignment sidecar writing and cached-alignment reuse
provider word timing normalization
VoiceoverAlignment creation from provider metadata
TimingStage exact scene cues from VoiceoverAlignment
estimated timing fallback when exact alignment is unavailable
timing consistency guard before render
CLI/resume voiceover timing block messages
Gate 4 tests
```

Stop condition:

```text
No clip planning or final rendering without voiceover-backed timing.
```

## Gate 5: Clip-Level Visual Planning

Goal:

Move from scene-level visuals to timed clip-level visual direction.

Contracts:

```text
ClipPlan
AssetDecisionPlan draft
TemplateUsagePlan draft
```

Required work:

```text
1. Add ClipPlan domain model.
2. Add clip planning stage.
3. Split each scene into timed clips based on narration anchors.
4. Each clip gets visual brief, duration, characters, template role, motion
   style, and asset decision requirements.
5. Add visual director agent contract.
```

Acceptance:

```text
Every meaningful narration span has a planned visual clip.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
ClipPlanningStage
voiceover-timed clip splitting
clip visual briefs from script/scene/timing metadata
clip character IDs
clip template roles
clip motion styles
draft asset decision requirements
draft template usage requirements
VisualStage clip-plan consumption
resume and CLI support for clip_planning checkpoints
Gate 5 tests
```

Stop condition:

```text
Do not rely on one visual per scene for the proof video unless the scene is
short enough to justify it.
```

## Gate 6: Character Continuity

Goal:

Keep recurring characters visually consistent.

Contracts:

```text
CharacterPlan
AssetDecisionPlan
ReviewReport
```

Required work:

```text
1. Extract characters from script and clip plans.
2. Create character profiles: description, traits, wardrobe, age, setting,
   continuity lock.
3. Generate or import reference candidates.
4. Require human approval for high-lock character references.
5. Bind approved references to relevant visual asset requests.
6. Add continuity review.
```

Acceptance:

```text
Recurring characters in the proof video use approved references or are explicitly
declared low-lock/background.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
expanded CharacterProfile continuity contract
configured character registry with traits, wardrobe, age, setting, approval,
source metadata
script and clip character extraction
inferred CharacterPlan through ContinuityPlan.characters
recurring/background lock classification
approved high-lock reference enforcement
continuity bindings on visual asset requests
continuity review metadata
Gate 6 tests
```

Stop condition:

```text
Do not generate high-lock character scenes without approved references.
```

## Gate 7: Asset Decisions And Generation

Goal:

Make every asset choice explainable and cost-safe.

Contracts:

```text
AssetDecisionPlan
AssetPlan
ReviewReport
```

Required work:

```text
1. Use explicit user media first.
2. Use approved episode/channel media second.
3. Use cached generated media third.
4. Generate only when no suitable media exists.
5. Estimate paid generation before execution.
6. Record decision reason for every asset.
7. Support force-regenerate only by explicit user action.
```

Acceptance:

```text
Every image, video, voiceover, music, and SFX asset has a decision record:
reuse, import, cache, generate, repair, or blocked.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
AssetDecisionStage
explicit user media import decisions
approved episode/channel media import decisions
cached output decisions
generate fallback decisions
blocked missing-source decisions
force-regenerate support
estimated paid generation cost metadata
asset decision provenance on resolved assets
resume and CLI support for asset_decisions checkpoints
Gate 7 tests
```

Stop condition:

```text
No paid generation without an AssetDecisionPlan.
```

## Gate 8: Template-Aware Rendering Contract

Goal:

Make templates shape visual generation and rendering.

Contracts:

```text
TemplateUsagePlan
ClipPlan
RenderPlan
```

Required work:

```text
1. Define template roles: opener, lower-third, timeline, quote card, photo card,
   map, chapter card, outro.
2. Store template grammar: slots, duration, text limits, composition hints,
   repeatability.
3. Assign templates per scene or clip.
4. Fill slots from clip assets, script text, timing, and copy director output.
5. Ensure FFmpeg and AE consume the same TemplateUsagePlan.
6. Render FFmpeg baseline.
7. Keep AE/Nexrender path ready for mapped templates.
```

Acceptance:

```text
The proof video can render through FFmpeg from the same contract that an AE
template renderer would consume.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
template role grammar
template repeatability metadata
template composition hints
early template direction with role and repeatability
renderer-neutral TemplateUsagePlan
scene-level template usages
clip-level template usages
slot IDs and required slot metadata in template usage
visual request metadata carrying template role/composition
FFmpeg/static and AE-ready usage contract from the same plan
Gate 8 tests
```

Stop condition:

```text
Do not create renderer-specific creative plans.
```

## Gate 9: Professional Review And Revision Loop

Goal:

Block weak or broken outputs before human approval.

Contracts:

```text
ReviewReport
ApprovalRecord
```

Required checks:

```text
source grounding
voiceover exists
timing coverage
clip coverage
placeholder media
character continuity
visual-to-narration match
template slot coverage
audio mix
black/blank frames
duration drift
render completeness
```

Required work:

```text
1. Add pre-generation review.
2. Add post-asset review.
3. Add post-render review.
4. Add final publishability review.
5. Add revision commands or repair loop for common failures.
```

Acceptance:

```text
The proof video cannot be approved if any required gate fails.
```

Status:

```text
Completed.
```

Completed deliverables:

```text
source-grounding review checks
voiceover and placeholder review checks
timing coverage and overlap checks
clip coverage checks
asset decision coverage and blocked-decision checks
continuity binding checks
visual quality review integration
template usage and readiness checks
render completeness and duration drift checks
audio mix and assembly status checks
human approval remains blocked when automated review fails
Gate 9 tests
```

Stop condition:

```text
No human approval if automated review has unresolved errors or critical warnings.
```

## Gate 10: Proof Video

Goal:

Produce one impressive publish-ready video from idea/source to final MP4.

Proof target:

```text
Channel: The Footnoted
Type: cinematic story/documentary
Length: 6-10 minutes
Renderer: FFmpeg baseline
AE: contract ready, optional mapped-template chunk if available
```

Required output:

```text
ProductionBrief
ResearchDossier if factual
ScriptPlan
VoiceoverAlignment
ClipPlan
CharacterPlan
AssetDecisionPlan
TemplateUsagePlan
RenderPlan
ReviewReport
ApprovalRecord
dist/final.mp4
```

Acceptance:

```text
The final video is good enough that we would publish it on a real channel after
human review.
```

Stop condition:

```text
If the proof video is not impressive, return to the failed gate and fix that
specific weakness. Do not add unrelated features.
```

Gate 10 progress:

```text
Added obify proof video <episode> as the milestone validator.
The proof gate now requires the full persisted production contract, a final MP4,
a clean automated review, human publish approval, and a 6-10 minute timing spine.
Validated the existing The Footnoted episode-v2-pilot and confirmed it is only a
short technical pilot, not the Gate 10 proof video.
```

Remaining Gate 10 work:

```text
Create or update a real 6-10 minute The Footnoted proof episode.
Run it through the production pipeline until all required plan artifacts exist.
Watch the final MP4 and record human approval only if it is publish-ready.
Rerun obify proof video and pass with zero errors.
```

## Gate 11: Milestone Freeze

Goal:

Stop foundational implementation once the proof is real.

Required work:

```text
1. Document the final workflow.
2. Remove or quarantine obsolete experimental paths.
3. Create creator-facing commands.
4. Create channel production checklist.
5. Decide next milestone: news/explainer proof or AE-template proof.
```

Acceptance:

```text
Obify can repeatedly produce the proof-video workflow without developer
intervention.
```

## Current Gate

```text
Gate 10: Proof Video
```

Next implementation must complete Gate 10, then move to Gate 11.

## How To Use This Plan

At the start of every work session:

```text
1. State the current gate.
2. State the contract being worked on.
3. Implement only that gate.
4. Validate with tests or proof artifacts.
5. Update this document's Current Gate only when acceptance is met.
```

If a new idea appears, place it under the correct future gate. Do not implement
it immediately unless it belongs to the current gate.
