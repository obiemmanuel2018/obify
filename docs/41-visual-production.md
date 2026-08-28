# Visual Production

Obify is still-first. The public graph stays at 11 milestones; image acceptance runs inside
the existing `assets` milestone rather than adding a parallel production path.

## Internal flow

```text
visual
  → episode visual bible
  → one visual plan per scene
  → one shot card per timed clip
  → visual asset requests

character_continuity
  → balanced identity packs
  → wardrobe/look references
  → recurring/story-critical location anchors
  → hero/evidence prop anchors
  → ordered per-shot reference binding

assets → generate or reuse the planned shots → per-shot quality acceptance
render → optional motion, scene rendering, and assembly
```

## Cinematic storyboard flow

Before it writes provider prompts, the existing `visual` milestone builds an episode visual
bible and a scene storyboard. Each shot has a story function, evidence class, camera and
composition decision, continuity anchors, required change from the prior shot, transition, and
planned image or video media kind. This keeps a sequence from becoming a run of near-identical
illustrations of consecutive narration lines.

The default `visual_story_mode: auto` selects documentary treatment when the episode has research
or source-linked clips; otherwise it selects narrative treatment. Documentary shots are marked as
`sourced_asset`, `faithful_reconstruction`, `explanatory_graphic`, or `metaphorical_visual`.
Imports remain limited to existing approved episode or channel media; the asset-decision stage is
still the authority that chooses import, reuse, cache, or paid generation.

`visual_flow` is enabled by default. Set `visual_flow: false` for the legacy direct-clip fallback.
For long scenes, the planner may split oversized timing seeds or merge conservative seed clips into
varied visual shots without crossing a scene boundary or changing total voiceover coverage. The
default only merges scenes with more than six seed clips and targets an eight-second maximum visual shot;
`visual_flow.retime_after_clip_count` and `visual_flow.max_shot_duration_sec` can tune that.
Set `visual_flow.agent_storyboard: true` to let the configured `visual_director` refine a scene
storyboard; invalid or unavailable scene direction falls back to the deterministic storyboard.
The visual stage repairs one repeated-shot plan deterministically and blocks before asset production
if coverage, timing, evidence class, or adjacent-shot variation remains invalid.

### Scene-first documentary boards

Documentary scenes are planned as a complete board before individual provider prompts are written.
Each card has a visual role (`human_action`, `proof_object`, `environment`,
`explanatory_graphic`, `archival_record`, `consequence`, or `bridge`), a source-safe visual
claim, and an evidence focus. This avoids treating every narration sentence as another variation
of the same image.

Obify writes `cache/plans/visuals/storyboards/<scene-id>.json` and `.md`, plus a storyboard
manifest. Each accepted scene board is checkpointed immediately, so an interrupted Visual Direction
run reuses compatible completed scenes and resumes at the first unfinished one. These are review
artifacts only: Obify never generates paid rough storyboard frames.

Configure automatic quality repair per channel:

```yaml
quality:
  visual_storyboard:
    enabled: true
    repair_attempts: 3 # 0-10
    block_on_unresolved: false
```

After the configured repair attempts, subjective flow concerns become a persisted advisory when
`block_on_unresolved` is false. Timing, coverage, evidence safety, and invalid media contracts
remain blocking before asset generation.

Roles describe what each selected shot does; they do not prescribe a sequence. The visual director
chooses them from the scene's story and evidence. Validation only flags repetition, weak
progression, or unsafe evidence treatment.

`cache/plans/visual-plan.json` is the typed source of truth. `cache/plans/visual-plan.md` is its creator-readable companion.

For storyboard and prompt review without entering asset generation, run:

```powershell
obify prepare <episode> --stop-after visual
```

This persists the Visual Direction checkpoint, scene boards, and visual requests, then stops before
character, image, music, or SFX asset production. The default `obify prepare <episode>` continues
through assets as before.

## Contracts

The episode visual bible fixes medium, palette, lighting, camera/framing language, composition rules, edit rhythm, evidence/text treatment, and prohibited styles for the whole episode.

Each scene visual plan defines its objective, mood, location/time, active looks, visual progression, required anchors, and transition intent.

Each shot card preserves the exact clip ID and timing and declares purpose, visible subject/action, framing, angle, composition, character/look/location/prop IDs, transition, optional motion treatment, prompt, negative constraints, evidence IDs, and generation action.

## Blocking validation

Visual production stops before asset generation when clip/shot coverage or timing differs, required IDs or production fields are missing, three consecutive shots repeat the same subject/framing pattern, a scene lacks progression or transition intent, evidence IDs are lost, required references exceed provider capacity, or an enabled visual director is missing or returns an invalid contract.

Generated shots must also pass the asset-level quality gate before they are registered as
continuity frames. It requires the exact configured output dimensions, detects near-duplicates
against the three prior accepted frames, and asks the vision-capable quality reviewer to check
prompt adherence, continuity, anatomy, identity, wardrobe/props, and uniqueness. Repairable
failures receive up to two targeted retries. Reviewer outages or unresolved attempts create a
contact sheet and JSON queue in `cache/reviews/visual-quality/`; render remains blocked until a
creator approves a retained candidate with `obify review visual <episode> --asset <id> --decision
approve --note "..."`.

## Invalidation

Changing the visual bible invalidates every scene plan and downstream visual output. Changing one scene plan invalidates that scene's shot cards and dependent outputs. Deleting a canonical anchor increments its revision, regenerates that anchor, and invalidates only shots that depend on it before clearing downstream render/review state.

## Configuration

`visual_identity` remains the only channel-facing creative input. Its optional
`provider_style_contract` is a short, model-facing rendering instruction; retain
the fuller `art_direction` entries as the human-facing creative brief. Visual
direction receives the configured style as a separate contract, while Fal image
requests contain the clean shot instruction, one `STYLE` contract, and optional
`REFERENCES`. Set
`channel_rules.no_readable_text: false` when the channel accepts model-generated
readable text.

The balanced anchor strategy, strict plan validation, still-first default, and
binding rules are internal defaults and add no mandatory YAML questions.

The optional `generation.image.quality_gate` mapping defaults to enabled with two retries,
`duplicate_similarity_threshold: 0.90`, vision review required, and rejected candidates retained.
Eligible paid shots reserve all three attempts in the asset budget before generation begins.

For creator-locked thumbnails, use `publish.thumbnail.reference_images: null` when no
external image is needed, or provide project-relative paths such as
`assets/thumbnails/references/subject.jpg`. Obify validates `.jpg`, `.jpeg`, `.png`, and
`.webp` references before attaching them to the thumbnail request.
