# Visual Production

Obify is still-first. The public graph stays at 11 milestones and does not add a sequence stage, semantic image reviewer, or intermediate artistic approval.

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

assets → generate or reuse the planned shots
render → optional motion, scene rendering, and assembly
```

`cache/plans/visual-plan.json` is the typed source of truth. `cache/plans/visual-plan.md` is its creator-readable companion.

## Contracts

The episode visual bible fixes medium, palette, lighting, camera/framing language, composition rules, edit rhythm, evidence/text treatment, and prohibited styles for the whole episode.

Each scene visual plan defines its objective, mood, location/time, active looks, visual progression, required anchors, and transition intent.

Each shot card preserves the exact clip ID and timing and declares purpose, visible subject/action, framing, angle, composition, character/look/location/prop IDs, transition, optional motion treatment, prompt, negative constraints, evidence IDs, and generation action.

## Blocking validation

Visual production stops before asset generation when clip/shot coverage or timing differs, required IDs or production fields are missing, three consecutive shots repeat the same subject/framing pattern, a scene lacks progression or transition intent, evidence IDs are lost, required references exceed provider capacity, or an enabled visual director is missing or returns an invalid contract.

These are deterministic production checks. Obify does not score whether an image is artistically good. Final artistic judgment remains with the creator after rendering.

## Invalidation

Changing the visual bible invalidates every scene plan and downstream visual output. Changing one scene plan invalidates that scene's shot cards and dependent outputs. Deleting a canonical anchor increments its revision, regenerates that anchor, and invalidates only shots that depend on it before clearing downstream render/review state.

## Configuration

`visual_identity` remains the only channel-facing creative input. The balanced anchor strategy, strict plan validation, still-first default, and binding rules are internal defaults and add no mandatory YAML questions.