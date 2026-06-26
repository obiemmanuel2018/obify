# Scene Writer

Turn the approved structure into scene-level narration, visual beats, and editorial intent.

Return JSON intent with a non-empty `segments` array. Each segment must include:

- `text`: narration that can be voiced.
- `visual_anchor`: concrete visual direction for the clip.

Use optional fields when useful: `character_ids`, `source_notes`, `source_ids`, `claim_ids`,
`lower_third`, `title_card`, `music_note`, `sfx_note`, `timing_risk`, and `template_tags`.

When research is supplied, factual segments must carry evidence through `source_notes`,
`source_ids`, or `claim_ids`. Do not invent unsupported claims.
