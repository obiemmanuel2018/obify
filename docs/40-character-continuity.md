# Character Continuity

Obify treats continuity as a reviewed production contract, not as proof that a file exists.

The prepare pipeline is:

```text
Visual Direction
→ Character Development
→ Character Reference Generation
→ Reference QA and Repair
→ Continuity Binding
→ Asset Generation
→ Shot Continuity QA and Repair
→ General Visual Quality
→ Motion and Render
→ Final Continuity Proof
```

## Cast contract

Every newly planned visual uses a typed per-clip `cast`:

```yaml
cast:
  - entity_id: taster
    entity_type: named_identity
    prominence: primary
    face_visibility: hidden
    continuity_mode: off
    look_id: taster-cave-v1
    moment_id: first-root-test
  - entity_id: foraging_group
    entity_type: anonymous_ensemble
    prominence: background
    face_visibility: partial
    continuity_mode: off
```

Legacy `visible_character_ids` are migrated to preferred appearances. New Visual Director output must use `cast`.

Entity types are `named_identity`, `recurring_role`, `anonymous_ensemble`, and
`generic_extra`. Collective concepts such as groups, crowds, audiences, villagers, and
workers become ensembles unless configuration explicitly says otherwise. Repetition never
promotes an ensemble into a named person.

## Identity, looks, and moments

A named identity has immutable face/body facts in `identity_spec`. Mutable wardrobe, hair,
accessories, dirt, injuries, and props live in versioned looks. A `look_id` remains stable
inside its `moment_id`; a change requires an explicit story transition.

Obify currently creates one fingerprinted identity candidate per continuity-managed
character:

- Identity: one readable canonical face portrait.

`look_id` and `moment_id` are still recorded as planning metadata, but Obify does
not generate or bind separate look reference images. This keeps the continuity
system simple and avoids mismatched identity/look assets. Same-moment visual flow
is handled by sequence continuity and previous-frame handoff, not by character
look sheets.

Anonymous ensembles receive population profiles, never a shared identity sheet. Their prompts
require visibly varied facial geometry, ages, hair, and builds, and prohibit named-character
face leakage.

## Reference lifecycle

```text
needs_reference → generated candidate → needs_review → ready
```

The continuity reviewer receives the actual image plus its identity/look specification and
approved comparison identities. It checks identity accuracy, angle consistency, silhouette,
readable face detail, malformed sheets, scene leakage, and cross-character uniqueness.

A failed candidate gets one continuity-specific regeneration by default. Failed candidates
remain under the character's `attempts` directory. Only reviewed candidates become active.

Generated references are fingerprinted from their normalized specification, prompt contract,
visual preset, provider/model arguments, and character version:

```text
cache/assets/characters/<character_id>/reference-<fingerprint>.png
```

Legacy automatically generated references are retained for audit but marked stale and
regenerated. Manual references are retained but must pass visual QA.

## Binding and provider capacity

- Clear required face: bind the identity reference.
- Partial preferred face: bind when capacity permits.
- Hidden face, rear view, silhouette, or hands-only: bind no face reference.
- Same moment: bind identity and the previous approved frame when capacity permits.
- Anonymous ensemble: bind diversity instructions, no identity image.
- Generic extra: bind no identity image.

Prompts contain an ordered reference manifest, and assets persist both intended and delivered
mappings. Required references may never be silently dropped. If required named identities
exceed provider capacity, Obify blocks with a precise reframe/split diagnostic.

## Shot QA and proof

After generation, the reviewer receives the generated image, canonical identity and look
references, previous same-moment frame, cast visibility/prominence, ensemble policy, and the
delivered-reference manifest. It checks presence, identity, look, state, visibility, duplicate
faces, reference leakage, and unexpected identities.

A failed shot gets one repair by default and is reviewed again. Exhausted repair, missing media,
unavailable vision review, missing required delivery, or any unverified required identity blocks
production.

The final `continuity-proof.json` includes classification, identity completeness, fingerprints,
reference QA, selected/delivered/dropped references, shot decisions, ensemble diversity, repairs,
and blocking findings. `ready` means every required reference and generated shot passed actual
image inspection.

## Configuration

```yaml
quality:
  continuity:
    enabled: true
    enforce: true
    provider: openai
    model: <vision-capable-model>
    reference_repair_attempts: 1
    shot_repair_attempts: 1
    generated_reference_migration: invalidate
    ensemble_policy: population_profile
```
