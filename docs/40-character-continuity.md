# Character Continuity

Character continuity is a deterministic production-anchor and identity-binding contract. It is separate from semantic image review.

The default prepare flow is:

```text
visual → character_continuity → assets
```

The visual plan decides which identities, looks, recurring/story-critical locations, and hero/evidence props each shot needs. `character_continuity` creates missing anchors, technically validates them, and binds them to visual requests before ordinary shot generation.

## Balanced anchor packs

- A recurring or high-lock primary character receives a portrait, three-quarter view, and full-body reference.
- A one-off managed character receives a portrait and three-quarter view.
- Every active `look_id` receives one wardrobe/look reference derived from the character's base portrait.
- Recurring or story-critical locations receive a canonical establishing reference.
- Recurring, hero, or evidence props receive a canonical object reference.
- Anonymous extras and crowds remain prompt-controlled and receive no identity anchor.

Character references are generated sequentially. The portrait is created first; additional views and looks use that portrait as a required identity reference.

## Technical readiness

A generated anchor becomes `ready` when the provider succeeds, the file exists and is non-empty, it decodes as JPEG/PNG/WebP, it meets the minimum dimensions, and its fingerprint, revision, provider, model when available, and provenance are persisted.

There is no semantic candidate approval. The first technically valid result becomes canonical.

## Ordered shot binding

For each shot, Obify binds references in this order:

1. one identity reference per managed visible character;
2. each active look reference;
3. the required location anchor;
4. required hero/evidence prop anchors.

Providers must report `required_reference_images_delivered`. A required reference may not be silently dropped. If a shot needs more references than the provider supports, prepare stops with an instruction to split or reframe the shot.

## Binding-only proof

`continuity-proof.json` uses `verification_mode: binding_only`. It is ready only when every managed character/look and required location/prop anchor is valid, every shot card has a matching request, every required anchor was delivered for generated shots, and every generated shot file passes technical media checks.

## Delete to regenerate

Deleting or corrupting one anchor marks it stale, increments that anchor's revision, generates a technically valid replacement, rebinds dependent requests, invalidates only dependent shot assets, and clears downstream motion, render, assembly, review, and approval state. Other valid views and anchors are reused.

Deleting a generated shot similarly causes asset regeneration and downstream invalidation.