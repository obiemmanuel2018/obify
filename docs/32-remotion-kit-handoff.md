# Remotion Kit Handoff

This is the stopping point for the presentation architecture phase. Obify is now expected to treat Remotion visual kits as a registered stock system, not one-off renderer code.

## Exit State

The architecture work is complete when these checks pass:

1. `npm run registry:contract:check`
2. `npm run typecheck`
3. `python -m pytest tests/unit/test_remotion_registry_contract.py tests/unit/test_remotion_pattern_registry.py tests/unit/test_remotion_renderer.py tests/unit/test_presentation_workflow.py`
4. `obify presentation qa <episode>`

The QA command must produce:

- `cache/render/remotion/props.json`
- `cache/render/remotion/props.json.public-dir.txt`
- `cache/presentation/contact-sheet.html`
- `cache/presentation/qa-bundle.json`
- smart still previews
- a short preview clip unless `--no-clip` is used

## Add A Kit Element

Use this flow for every new Remotion kit component.

1. Add the component to the relevant kit under `remotion/src/kits/<family>/visuals`.
2. Add or update its `VisualComponentContract`.
3. Register the component and contract in `remotion/src/kits/<family>/manifest.ts`.
4. If the component uses a new pattern id, add that id to:
   - `remotion/src/schema.ts`
   - the matching Python presentation catalog
   - any format profile that should be allowed to select it
5. Run `npm run registry:contract`.
6. Run `obify presentation kit sync`.
7. If the command reports declared updates, run `obify presentation kit sync --write`.
8. Run the exit checks above.

`npm run registry:scaffold -- --family news --pattern <pattern> --component <ComponentName> --label "<Label>"` can create a starter component and contract.

## Obify Sync Metadata

New kit contracts can declare Obify-facing sync metadata:

```ts
obify: {
  pattern: {
    variants: ["price_reaction"],
    supportedAssetKinds: ["still", "motion", "video"],
    props: {
      additionalProperties: false,
      fields: {
        ticker: {type: "string", required: true},
        price: {type: "number_or_string"},
      },
    },
    metadata: {
      purpose: "Summarize market reaction.",
      expressiveness: "medium",
    },
  },
  profiles: [
    {
      catalog: "news",
      profile: "market_brief",
      jobTypes: ["market_metric"],
    },
  ],
}
```

`obify presentation kit sync --write` can use this metadata to add missing catalog patterns and declared profile mappings. It does not invent profile behavior by itself.

## The Contract Is The Bridge

The Remotion manifest is the source for renderer availability. The generated contract at `src/obify/renderers/remotion/visual_registry_contract.json` is the Python-facing copy.

Obify validates:

- presentation catalog families against the Remotion registry
- scene patterns in exported plans
- timed event components in exported plans
- planner decisions and layout elements in the operating contract

If a component is missing from the registry contract, export fails before Remotion renders. This is intentional.

## What Should Not Require Python Changes

Adding a new kit element should not require a custom branch in the Remotion exporter or renderer when:

- the pattern id already exists
- the component accepts props already shaped by the layout compiler
- the target format profile can select the pattern through `preferred_patterns`
- the Remotion kit manifest and generated registry contract are current

Python changes are only expected when introducing a new semantic job type, a new prop-shaping rule, a new layout zone rule, or a new content mode.

## Producer QA

Use:

```powershell
obify presentation qa <episode>
```

By default, Obify selects review frames and preview clips from contract timing:

- first frame
- timed overlay centers
- final frame
- strongest timed overlay window for the MP4 preview

Manual override remains available:

```powershell
obify presentation qa <episode> --frames 0,500,930 --clip-frames 900-1120
```

## Stop Rule

Do not continue architecture phases after this point unless one of these is failing:

- registry contract sync
- Remotion typecheck
- focused Python registry/export/QA tests
- real episode `presentation qa`
- visual render correctness in the contact sheet or preview clip

Future work should be scoped as normal feature work: add a component, add a profile, improve a layout rule, or fix a render bug.
