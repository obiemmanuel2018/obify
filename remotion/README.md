# Obify Remotion Renderer

This workspace is intentionally minimal. Obify owns research, scripting,
asset generation, and the exported presentation contract; Remotion owns the
final screen treatment, timing, animation, and picture render.

Remotion currently renders one production composition:

- `Episode` sequences generated scene media from exported timeline props.
- `NewsScene`, `DocumentaryScene`, and `StorytellingScene` render the compact
  presentation contract by profile.

It does not contain the old presentation kit registry, pattern galleries,
component labs, review boards, or timed overlay layers. Future presentation
work should extend the compact contract deliberately instead of restoring the
removed kit flow.

```powershell
npm install
npm run typecheck
npm run studio
npm run still
npm run render
```

Asset `src` values may be absolute URLs or `public:` references such as
`public:assets/scene-01.png`. Motion and video assets are rendered through the
same muted video path as stills.

Screen rule: keep the visual primary. Each scene should show one headline, one
short supporting line, and at most one highlight. Avoid dark blanket overlays
and stacked event panels.
