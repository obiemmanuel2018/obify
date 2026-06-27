# Scene Writer

Turn the approved structure into scene-level narration, visual beats, and editorial intent.

Return JSON intent with a non-empty `segments` array. Each segment must include:

- `text`: narration that can be voiced.
- `visual_anchor`: concrete visual direction for the clip.

Use optional fields when useful: `character_ids`, `source_notes`, `source_ids`, `claim_ids`,
`lower_third`, `title_card`, `music_note`, `sfx_note`, `timing_risk`, and `template_tags`.

When research is supplied, factual segments must carry evidence through `source_notes`,
`source_ids`, or `claim_ids`. Do not invent unsupported claims.

Write a script, not an outline.

Requirements:

- Write toward `target_duration_sec`; total `estimated_duration_sec` should usually land within 15 percent.
- Use enough scene segments to support the runtime and visual rhythm.
- Make the first segment strong enough to earn attention immediately.
- Give every segment a specific visual anchor that can become an image, b-roll moment, graphic, or template slot.
- Carry music, SFX, lower-third, and template tags where they improve production.
- If research is required but not collected, use honest uncertainty language and source placeholders instead of unsupported facts.
- Keep narration voiceover-ready: clear, cinematic, concrete, and paced for timing alignment.
