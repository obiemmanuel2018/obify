# Obify Remotion Renderer

This isolated workspace renders validated documentary presentation plans.
Python remains the source of truth for pattern selection, timing, and asset
paths. Remotion only translates registered patterns into a visual master.
Remotion Bits is used inside Obify's own documentary components, so presentation
plans should keep using semantic patterns such as `kinetic_quote`,
`montage_grid`, and `typewritten_record` instead of naming third-party
libraries.

```powershell
npm install
npm run typecheck
npm run studio
```

Studio now exposes three review compositions:

- `Episode` uses the default production-shaped sample.
- `PatternGallery` is a visual workbench that steps through the
  registered documentary patterns with preview media and overlays.
- `VisualReviewBoard` freezes selected documentary, news, storytelling, map,
  and event frames into one review board.
- `DocumentaryReviewBoard`, `NewsReviewBoard`, `StorytellingReviewBoard`, and `EventReviewBoard`
  provide focused boards for faster category review.

The included sample can be rendered with:

```powershell
npm run still
npm run still:gallery
npm run still:contact
npm run still:review
npm run render
```

For interactive review:

```powershell
npm run studio
```

Open the `Review-Lab` folder in Studio, then switch between the focused review
boards before rendering full videos.

Source layout is intentionally kit-centered:

- `components/` contains renderer infrastructure shared by every visual family.
- `compositions/` contains Remotion entry screens and review boards.
- `kits/<family>/visuals/` contains family scene visuals and visual helpers.
- `kits/<family>/events/` contains the family event manifest and native overlays
  when the family has them.
- `kits/<family>/manifest.ts` contains the pattern contract for the family and
  the manifest for documentary, news, or storytelling.
- `registry/` resolves components, validates contracts, and exports the Python
  contract.
- `previewData/` contains review and preview payloads.

To add new family components, use the authoring kit:

```powershell
npm run registry:scaffold -- --family documentary --pattern archive_focus --component ArchiveContactSheet --label "Archive Contact Sheet"
```

See `docs/component-authoring.md` for the registration and validation loop.

Asset `src` values may be absolute URLs or `public:` references such as
`public:assets/scene-01.png`. Motion and video assets, including DepthFlow
outputs exported by Python, are rendered through the same muted video
component.
