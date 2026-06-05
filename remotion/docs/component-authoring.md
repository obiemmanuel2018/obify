# Component Authoring Kit

Obify's Remotion layer is organized around visual families, pattern components,
and quality contracts. Python chooses semantic patterns such as
`archive_focus`, `headline_card`, or `montage_grid`; Remotion decides how that
pattern becomes a high-quality scene.

## Scaffold a Component

Use the scaffold command to create a component and companion contract stub:

```powershell
npm run registry:scaffold -- --family documentary --pattern archive_focus --component ArchiveContactSheet --label "Archive Contact Sheet"
```

The command writes:

- `src/kits/<family>/visuals/<Component>.tsx`
- `src/kits/<family>/visuals/<Component>.contract.ts`

It then prints the imports and manifest entries to add. The scaffold works with
existing Obify pattern ids. For a brand-new pattern id, first add it to:

- `remotion/src/schema.ts`
- `src/obify/presentation/catalogs/<family>.yaml`

Then regenerate the Remotion contract.

## Register the Component

Open the target family manifest and wire the component into both maps:

```ts
import {ArchiveContactSheet} from "./visuals/ArchiveContactSheet";
import {ArchiveContactSheetContract} from "./visuals/ArchiveContactSheet.contract";

export const documentaryManifest = defineVisualFamilyManifest({
  family: "documentary",
  fallback: FullFrameVisual,
  patterns: {
    archive_focus: ArchiveContactSheet,
  },
  contracts: {
    archive_focus: ArchiveContactSheetContract,
  },
});
```

Every registered pattern must have a contract. The manifest helper fails fast if
a component is missing contract metadata, a contract points to the wrong id, a
variant is duplicated, preview frames are invalid, or required and optional props
overlap.

## Contract Standards

A contract describes how Python, review boards, and quality checks should treat
the component:

- `label`: human-readable display name for review tooling.
- `purpose`: the editorial job of the visual.
- `variants`: visual modes Python may select.
- `requiredProps`: scene props the component cannot work without.
- `optionalProps`: supported enhancement props.
- `supportedAssetKinds`: asset kinds that improve the component.
- `previewFrames`: frame numbers used by review sheets.
- `quality`: safety expectations for text, motion, contrast, and media.

## Validation Loop

After registering a component, run the full authoring loop:

```powershell
npm run registry:contract
npm run registry:contract:check
npm run typecheck
npm run still:review
```

Then run the Python alignment tests:

```powershell
python -m pytest tests\unit\test_remotion_registry_contract.py tests\unit\test_remotion_renderer.py
```

This keeps Remotion, the generated Python contract, and Obify's presentation
catalogs aligned.
