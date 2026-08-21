# Character references

Obify has one minimal character prepare stage:

```text
visual requests → character profiles → reference requests → shot attachment → assets
```

Visual direction is persisted before asset generation in inspectable per-clip files:

```text
cache/plans/visuals/
├── manifest.json
└── requests/<clip-id>.json
```

Each request file contains one timed clip's narration-led prompt, cast, compact visual decision,
and cache fingerprint. Timing, word-level alignment, and voiceover provenance remain in
`clip-plan.json`. Delete one request file, then rerun `obify prepare <episode>` to direct only
that clip again. Do not edit `asset-plan.json` to regenerate a visual direction; it is the
downstream asset handoff.

Only visible named characters are managed. Generic extras and anonymous groups remain
prompt-only and do not receive identity references.

## Profiles

Profiles are configured under `characters.channel` or `characters.episode`:

```yaml
characters:
  channel:
    host:
      name: Host
      visual_description: "Warm, expressive illustrated presenter..."
      reference_image: assets/characters/host/reference.png # optional
  episode:
    witness:
      name: Witness
      visual_description: "Middle-aged market trader in..."
```

An omitted `reference_image` creates one deterministic generated-reference request. An
explicit path is authoritative: if it is missing or invalid, preparation stops with an
actionable error.

## Shot attachment

Each character-bearing `AssetRequest` contains typed `character_ids`, `reference_images`,
and `depends_on_request_ids`. Generated references are ordinary image requests, so they
are priced, approved, generated, persisted, and resumed through the normal asset workflow.
Dependent shots cannot generate until their reference output exists. The selected provider's
reference capacity is checked before any provider call.
