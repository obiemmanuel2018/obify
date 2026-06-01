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

The included sample can be rendered with:

```powershell
npm run still
npm run render
```

Asset `src` values may be absolute URLs or `public:` references such as
`public:assets/scene-01.png`. Motion and video assets, including DepthFlow
outputs exported by Python, are rendered through the same muted video
component.
